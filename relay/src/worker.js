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

function offlinePage(title) {
  // Styled with the same tokens as the main app (docs/15) -- inlined here since
  // the relay has no access to app/static/css/*.css at deploy time; kept tiny
  // and just reuses the same colour values rather than importing the files.
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title || "SnapMatch")}</title>
<style>
  body { font-family: -apple-system, system-ui, sans-serif; background: #FAF7F2; color: #1E1B18; margin: 0;
        display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 24px; text-align: center; }
  .card { max-width: 360px; }
  h1 { font-size: 1.25rem; margin-bottom: 8px; }
  p { color: #6B6560; font-size: 0.9rem; }
  .spinner { width: 28px; height: 28px; border: 3px solid #E4DFD8; border-top-color: #7A4E2D; border-radius: 50%;
            margin: 0 auto 16px; animation: spin 0.8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style></head>
<body><div class="card">
  <div class="spinner"></div>
  <h1>The photo host is offline right now</h1>
  <p>Your photos are safe. Trying again every 30 seconds...</p>
</div>
<script>setTimeout(() => location.reload(), 30000);</script>
</body></html>`;
}

function checkingPage(title, publicId, target, fragment) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>
  body { font-family: -apple-system, system-ui, sans-serif; background: #FAF7F2; color: #1E1B18; margin: 0;
        display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 24px; text-align: center; }
  .spinner { width: 28px; height: 28px; border: 3px solid #E4DFD8; border-top-color: #7A4E2D; border-radius: 50%;
            margin: 0 auto 16px; animation: spin 0.8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
</style></head>
<body><div>
  <div class="spinner"></div>
  <p>Connecting to the photo host...</p>
</div>
<script>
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
        document.body.innerHTML = ${JSON.stringify(offlinePage(title).match(/<body>([\s\S]*)<\/body>/)[1]).replace(/<\/script/gi, "<\\/script")};
      });
  })();
</script>
</body></html>`;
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
