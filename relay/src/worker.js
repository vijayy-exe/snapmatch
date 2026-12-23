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
 *   event:<public_id>           -> { install_id, target, title, updated_at }
 *   ratelimit:install:<ip>      -> count (expiring)
 */

const TARGET_RE = /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/;
const MAX_TS_AGE_SECONDS = 5 * 60;
const INSTALL_RATE_LIMIT = 10; // per IP per hour -- installs are rare, this just stops abuse
const INSTALL_RATE_WINDOW_SECONDS = 60 * 60;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
}

function html(body, status = 200) {
  return new Response(body, { status, headers: { "content-type": "text/html; charset=utf-8" } });
}

async function hmacHex(secret, bodyText) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(bodyText));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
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

  if (!public_id || !target || !title) return json({ error: "missing_fields" }, 400);
  if (!TARGET_RE.test(target)) return json({ error: "bad_target" }, 400);

  const existingRaw = await env.RELAY_KV.get(`event:${public_id}`);
  if (existingRaw) {
    const existing = JSON.parse(existingRaw);
    if (existing.install_id !== install_id) {
      return json({ error: "owned_by_another_install" }, 403);
    }
    if (existing.target === target) {
      return json({ ok: true, changed: false }); // no KV write needed
    }
  }

  await env.RELAY_KV.put(`event:${public_id}`, JSON.stringify({ install_id, target, title, updated_at: ts }));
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
  <div class="line"></div>
</main>`;

function offlinePage(title) {
  return page(title, OFFLINE_BODY, `<script>setTimeout(() => location.reload(), 30000);</script>`);
}

function checkingPage(title, publicId, target) {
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
    var target = ${JSON.stringify(target)};
    fetch(target + "/healthz", { signal: AbortSignal.timeout(4000) })
      .then(function (r) { if (!r.ok) throw new Error("unhealthy"); return r.json(); })
      .then(function () {
        location.replace(target + "/e/${publicId}" + hash);
      })
      .catch(function () {
        document.body.innerHTML = ${JSON.stringify(OFFLINE_BODY)};
        // A script inside innerHTML never runs, so the retry has to be started from here.
        setTimeout(function () { location.reload(); }, 30000);
      });
  })();
</script>`);
}

async function handleEventPage(publicId, env) {
  const raw = await env.RELAY_KV.get(`event:${publicId}`);
  if (!raw) return html(offlinePage("SnapMatch"), 404);
  const { target, title } = JSON.parse(raw);
  return html(checkingPage(title, publicId, target));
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

    return json({ error: "not_found" }, 404);
  },
};

export { hmacHex, TARGET_RE, MAX_TS_AGE_SECONDS }; // exported for tests only
