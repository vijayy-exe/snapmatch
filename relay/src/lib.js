// Helpers shared by the Worker and its tests. They live here, not in worker.js, because the
// Workers runtime treats every named export of the main module as an entrypoint and refuses
// to start when one is a plain value (found 24 Dec 2026: `wrangler dev` failed with
// "Incorrect type for map entry 'MAX_TS_AGE_SECONDS'").

export const TARGET_RE = /^https:\/\/[a-z0-9-]+\.trycloudflare\.com$/;
export const MAX_TS_AGE_SECONDS = 5 * 60;
export const INSTALL_RATE_LIMIT = 10; // per IP per hour -- installs are rare, this just stops abuse
export const INSTALL_RATE_WINDOW_SECONDS = 60 * 60;

export async function hmacHex(secret, bodyText) {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(bodyText));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

