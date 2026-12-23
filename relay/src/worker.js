/**
 * SnapMatch relay (docs/15 "Relay spec"). A tiny Cloudflare Worker that maps a
 * stable event public_id to whichever quick-tunnel address the organiser's
 * laptop currently has, so the printed QR never has to change.
 *
 * Stores no personal data: event id, title, tunnel target address, install id.
 * Turn off Worker request logs in the Cloudflare dashboard after deploying
 * (this is a dashboard setting, not something the code can do).
 *
 * KV layout (binding: RELAY_KV):
 *   install:<install_id>        -> { secret }
 *   event:<public_id>           -> { install_id, target, spare, title, updated_at }
 *
 * target is the laptop's main tunnel address, spare a second, already working tunnel to the
 * same laptop (empty if none). The page tries both, so a dead main tunnel costs a guest
 * seconds, not the minute a KV change can take to reach every Cloudflare location.
 *   ratelimit:install:<ip>      -> count (expiring)
 */

import { hmacHex, TARGET_RE, MAX_TS_AGE_SECONDS, INSTALL_RATE_LIMIT, INSTALL_RATE_WINDOW_SECONDS } from "./lib.js";

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
}

// no-store: a phone must never reuse an old copy that names a tunnel address that is gone.
function html(body, status = 200) {
  return new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8",
                                                   "cache-control": "no-store", "referrer-policy": "no-referrer" } });
}

function timingSafeEqual(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function randomId(bytes = 16) {
  const arr = new Uint8Array(bytes);
  crypto.getRandomValues(arr);
  return Array.from(arr).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function handleInstall(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "unknown";
  const rlKey = `ratelimit:install:${ip}`;
  const current = parseInt((await env.RELAY_KV.get(rlKey)) || "0", 10);
  if (current >= INSTALL_RATE_LIMIT) {
    return json({ error: "rate_limit", message: "Too many installs created from this address. Try again later." }, 429);
  }
  await env.RELAY_KV.put(rlKey, String(current + 1), { expirationTtl: INSTALL_RATE_WINDOW_SECONDS });

  const installId = randomId(12);
  const secret = randomId(32);
  await env.RELAY_KV.put(`install:${installId}`, JSON.stringify({ secret, created_at: Date.now() }));
  return json({ install_id: installId, secret });
}

async function verifySignedRequest(request, env) {
  /** Returns { ok, install_id, body, error, status } -- never throws. */
  const bodyText = await request.text();
  let body;
  try {
    body = JSON.parse(bodyText);
  } catch (e) {
    return { ok: false, error: "bad_json", status: 400 };
  }
  const sig = request.headers.get("X-Sig") || "";
  const { install_id, ts } = body;
  if (!install_id || !ts) return { ok: false, error: "missing_fields", status: 400 };

  const now = Math.floor(Date.now() / 1000);
  if (Math.abs(now - ts) > MAX_TS_AGE_SECONDS) {
    return { ok: false, error: "stale_timestamp", status: 400 };
  }

  const installRaw = await env.RELAY_KV.get(`install:${install_id}`);
  if (!installRaw) return { ok: false, error: "unknown_install", status: 401 };
  const { secret } = JSON.parse(installRaw);

  const expected = await hmacHex(secret, bodyText);
  if (!sig || !timingSafeEqual(sig, expected)) {
    return { ok: false, error: "bad_signature", status: 401 };
  }
  return { ok: true, install_id, body };
}

async function handleRegister(request, env) {
  const verified = await verifySignedRequest(request, env);
  if (!verified.ok) return json({ error: verified.error }, verified.status);
  const { install_id, body } = verified;
  const { public_id, target, title, ts } = body;
  const spare = body.spare || "";

  if (!public_id || !target || !title) return json({ error: "missing_fields" }, 400);
  if (!TARGET_RE.test(target)) return json({ error: "bad_target" }, 400);
  if (spare && (!TARGET_RE.test(spare) || spare === target)) return json({ error: "bad_spare" }, 400);

  const existingRaw = await env.RELAY_KV.get(`event:${public_id}`);
  if (existingRaw) {
    const existing = JSON.parse(existingRaw);
    if (existing.install_id !== install_id) {
      return json({ error: "owned_by_another_install" }, 403);
    }
    if (existing.target === target && (existing.spare || "") === spare && existing.title === title) {
      return json({ ok: true, changed: false }); // no KV write: the free plan allows 1,000 a day
    }
  }

  await env.RELAY_KV.put(`event:${public_id}`, JSON.stringify({ install_id, target, spare, title, updated_at: ts }));
  return json({ ok: true, changed: true });
}

async function handleUnregister(request, env) {
  const verified = await verifySignedRequest(request, env);
  if (!verified.ok) return json({ error: verified.error }, verified.status);
  const { install_id, body } = verified;
  const { public_id } = body;
  if (!public_id) return json({ error: "missing_fields" }, 400);

  const existingRaw = await env.RELAY_KV.get(`event:${public_id}`);
  if (existingRaw) {
    const existing = JSON.parse(existingRaw);
    if (existing.install_id !== install_id) return json({ error: "owned_by_another_install" }, 403);
  }
  await env.RELAY_KV.delete(`event:${public_id}`);
  return json({ ok: true });
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// The relay cannot load the app's stylesheet (that lives on the laptop it is trying to reach),
// so the few colours it needs are repeated here.
const PAGE_STYLE = `<style>
  body { display: grid; place-items: center; min-height: 100vh; min-height: 100svh; margin: 0; padding: 24px; box-sizing: border-box;
         background: #FAF8F4; color: #1E1B18; font: 16px/1.55 -apple-system, system-ui, Roboto, sans-serif; text-align: center; }
  main { max-width: 340px; }
  h1 { margin: 0 0 10px; font: italic 500 32px/1.15 Georgia, "Times New Roman", serif; letter-spacing: -0.01em; }
  p { margin: 0; color: #6B635A; }
  .line { width: 120px; height: 2px; margin: 28px auto 0; border-radius: 2px; background: rgb(122 78 45 / 0.18); overflow: hidden; }
  .line::after { content: ""; display: block; width: 40%; height: 100%; border-radius: 2px; background: #7A4E2D; animation: go 1.4s ease-in-out infinite; }
  @keyframes go { from { transform: translateX(-100%); } to { transform: translateX(250%); } }
  @media (prefers-color-scheme: dark) { body { background: #12110F; color: #F4F0EA; } p { color: #B0A89E; } .line::after { background: #D9B08C; } }
  @media (prefers-reduced-motion: reduce) { .line::after { animation: none; width: 100%; } }
</style>`;

function page(title, body, script) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>${escapeHtml(title || "SnapMatch")}</title>
${PAGE_STYLE}</head>
<body>${body}
${script}
</body></html>`;
}

const OFFLINE_BODY = `<main>
  <h1>Back in a moment</h1>
  <p>The laptop with the photos is offline right now. Your photos are safe, and this page keeps trying.</p>
  <p id="wifiHint" hidden>On Wi-Fi? Some Wi-Fi networks block this page. Turn Wi-Fi off and try again with mobile data.</p>
  <div class="line"></div>
</main>`;

// Tries again after 10 s, then 20, then every 30 s. The count lives in sessionStorage, not
// the address: the address fragment carries the guest's #g= token and must stay exactly as is.
const RETRY_SCRIPT = `function snapRetry(wifiHint) {
    var n = 2;
    try { n = parseInt(sessionStorage.getItem("snap-retry") || "0", 10) || 0; sessionStorage.setItem("snap-retry", String(n + 1)); } catch (e) {}
    // The relay knows the laptop's address but this phone could not reach it, more than once:
    // often a venue Wi-Fi that blocks tunnels. Mobile data then works.
    var hint = wifiHint && n >= 1 && document.getElementById("wifiHint");
    if (hint) hint.hidden = false;
    setTimeout(function () { location.reload(); }, Math.min(30000, 10000 * (n + 1)));
  }`;

function offlinePage(title) {
  return page(title, OFFLINE_BODY, `<script>${RETRY_SCRIPT}; snapRetry();</script>`);
}

function checkingPage(title, publicId, target, spare) {
  return page(title, `<main>
  <h1>${escapeHtml(title)}</h1>
  <p>Opening your photos</p>
  <div class="line"></div>
</main>`, `<script>
  (function () {
    // docs/14: save the #g= token against *this* (the relay's) origin if present,
    // so "scan the QR again on the same phone" finds it even after the laptop's
    // tunnel address has changed -- otherwise read back a previously saved one.
    // The relay itself never sends this token anywhere; it only ever touches
    // this browser's own localStorage and the final redirect's URL fragment,
    // which browsers never transmit to a server (docs/14 "why the token lives
    // in the URL fragment").
    var m = /[#&]g=([^&]+)/.exec(location.hash);
    var key = "snapmatch-relay-token-${publicId}";
    var token = null;
    if (m) {
      token = m[1];
      try { localStorage.setItem(key, token); } catch (e) {}
    } else {
      try { token = localStorage.getItem(key); } catch (e) {}
    }
    var hash = token ? "#g=" + token : "";
    var addresses = ${JSON.stringify([target, spare].filter(Boolean))};
    ${RETRY_SCRIPT}
    function offline() {
      document.body.innerHTML = ${JSON.stringify(OFFLINE_BODY)};
      // A script inside innerHTML never runs, so the retry has to be started from here.
      snapRetry(true);
    }
    // Not AbortSignal.timeout: iPhones before iOS 16 do not have it, and the page then
    // stopped on "Opening your photos" for good.
    function healthy(base, ms) {
      return new Promise(function (resolve) {
        var done = false, ctl = null;
        try { ctl = new AbortController(); } catch (e) {}
        var timer = setTimeout(function () { if (!done) { done = true; if (ctl) ctl.abort(); resolve(false); } }, ms);
        fetch(base + "/healthz", ctl ? { signal: ctl.signal, cache: "no-store" } : { cache: "no-store" })
          .then(function (r) { if (!done) { done = true; clearTimeout(timer); resolve(r.ok); } })
          .catch(function () { if (!done) { done = true; clearTimeout(timer); resolve(false); } });
      });
    }
    function go(base) {
      try { sessionStorage.removeItem("snap-retry"); } catch (e) {}
      location.replace(base + "/e/${publicId}" + hash);
    }
    // Ask both addresses at once. The main one wins if it answers; the spare is used only
    // when the main one does not.
    var checks = addresses.map(function (a) { return healthy(a, 5000); });
    checks[0].then(function (ok) {
      if (ok) return go(addresses[0]);
      if (checks.length < 2) return offline();
      checks[1].then(function (ok2) { if (ok2) go(addresses[1]); else offline(); });
    });
  })();
</script>`);
}

async function handleEventPage(publicId, env) {
  const raw = await env.RELAY_KV.get(`event:${publicId}`);
  if (!raw) return html(offlinePage("SnapMatch"), 404);
  const { target, spare, title } = JSON.parse(raw);
  return html(checkingPage(title, publicId, target, spare || ""));
}

// For a guest page that is already open on a tunnel address that stopped answering: where
// is the laptop now? Only addresses, no personal data, so any page may ask.
async function handleWhere(publicId, env) {
  const raw = await env.RELAY_KV.get(`event:${publicId}`);
  const headers = { "content-type": "application/json", "cache-control": "no-store",
                    "access-control-allow-origin": "*" };
  if (!raw) return new Response(JSON.stringify({ error: "not_found" }), { status: 404, headers });
  const { target, spare } = JSON.parse(raw);
  return new Response(JSON.stringify({ addresses: [target, spare].filter(Boolean) }), { headers });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const { pathname } = url;

    if (request.method === "POST" && pathname === "/api/install") return handleInstall(request, env);
    if (request.method === "POST" && pathname === "/api/register") return handleRegister(request, env);
    if (request.method === "POST" && pathname === "/api/unregister") return handleUnregister(request, env);

    const eventMatch = pathname.match(/^\/e\/([A-Za-z0-9_-]+)$/);
    if (request.method === "GET" && eventMatch) return handleEventPage(eventMatch[1], env);
    const whereMatch = pathname.match(/^\/api\/where\/([A-Za-z0-9_-]+)$/);
    if (request.method === "GET" && whereMatch) return handleWhere(whereMatch[1], env);

    return json({ error: "not_found" }, 404);
  },
};

