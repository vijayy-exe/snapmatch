// SnapMatch edge Worker (docs/20-edge.md). Guest pages are static assets and never reach
// this code; only /api/* and /i/* do (run_worker_first in wrangler.edge.toml).
import { EventDO } from "./event_do.js";
import { Directory } from "./directory.js";
import { BlobStore, blobs } from "./blobs.js";
import { hmac, sameText, sha256hex } from "./crypto.js";

export { EventDO, Directory, BlobStore };

const PUBLIC_ID = /^[A-Za-z0-9_-]{6,32}$/;
const TOKEN = /^[A-Za-z0-9._-]{16,128}$/;
// Headers only this Worker may set on its way to a Durable Object.
const INTERNAL = ["x-token-hash", "x-orig-path", "x-client-ip"];

export function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store", ...extra },
  });
}

function eventStub(env, publicId) {
  return env.EVENTS.get(env.EVENTS.idFromName(publicId));
}

function forward(request, url, path, extra = {}) {
  const headers = new Headers(request.headers);
  for (const h of INTERNAL) headers.delete(h);
  headers.set("x-orig-path", url.pathname + url.search);
  headers.set("x-client-ip", request.headers.get("cf-connecting-ip") || "");
  for (const [k, v] of Object.entries(extra)) headers.set(k, v);
  const init = { method: request.method, headers };
  if (request.method !== "GET" && request.method !== "HEAD") init.body = request.body;
  return new Request("https://event.do" + path + url.search, init);
}

async function eventForToken(env, token) {
  if (!TOKEN.test(token)) return null;
  if (token.startsWith("e1.")) {
    const parts = token.split(".");
    return parts.length === 3 && PUBLIC_ID.test(parts[1]) ? parts[1] : null;
  }
  // A link made before the edge: the laptop copied its hash up (docs/20-edge.md).
  const dir = env.DIRECTORY.get(env.DIRECTORY.idFromName("directory"));
  const res = await dir.fetch("https://directory.do/lookup?h=" + (await sha256hex(token)));
  if (!res.ok) return null;
  const body = await res.json();
  return body.public_id || null;
}

export async function imageSignature(env, publicId, photoId, variant, exp) {
  return hmac(env.EDGE_SECRET, `img/${publicId}/${photoId}/${variant}/${exp}`);
}

async function image(env, url, publicId, photoId, variant) {
  const exp = Number(url.searchParams.get("exp") || 0);
  const sig = url.searchParams.get("sig") || "";
  if (!exp || exp < Date.now() / 1000) return json({ error: "expired" }, 403);
  if (!sameText(sig, await imageSignature(env, publicId, photoId, variant, exp))) return json({ error: "bad_signature" }, 403);
  const files = blobs(env);
  let body = await files.get(`p/${publicId}/${photoId}/${variant}.jpg`);
  if (!body && variant === "web") body = await files.get(`p/${publicId}/${photoId}/thumb.jpg`); // 1600 px still uploading
  if (!body) return json({ error: "not_found" }, 404);
  return new Response(body, {
    headers: {
      "content-type": "image/jpeg",
      "cache-control": "private, max-age=3600",
      "x-content-type-options": "nosniff",
      "cross-origin-resource-policy": "same-origin",
    },
  });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const p = url.pathname;
    try {
      if (p === "/api/health") return json({ ok: true });

      let m = p.match(/^\/api\/e\/([^/]+)(?:\/(selfie|job))?$/);
      if (m) {
        if (!PUBLIC_ID.test(m[1])) return json({ error: "unknown" }, 404);
        return eventStub(env, m[1]).fetch(forward(request, url, "/" + (m[2] || "info")));
      }

      if (p.startsWith("/api/g/")) {
        const token = request.headers.get("x-guest-token") || "";
        const publicId = await eventForToken(env, token);
        if (!publicId) return json({ error: "gone" }, 404);
        return eventStub(env, publicId).fetch(
          forward(request, url, "/g/" + p.slice("/api/g/".length), { "x-token-hash": await sha256hex(token) }));
      }

      m = p.match(/^\/api\/laptop\/([^/]+)\/([a-z_]+)$/);
      if (m) {
        if (!PUBLIC_ID.test(m[1])) return json({ error: "unknown" }, 404);
        return eventStub(env, m[1]).fetch(forward(request, url, "/laptop/" + m[2]));
      }

      m = p.match(/^\/i\/([A-Za-z0-9_-]{6,32})\/(\d{1,12})\/(thumb|web)$/);
      if (m && request.method === "GET") return image(env, url, m[1], m[2], m[3]);

      return json({ error: "not_found" }, 404);
    } catch (e) {
      console.log("edge error", e && e.message); // never request bodies, tokens or headers
      return json({ error: "server" }, 500);
    }
  },
};
