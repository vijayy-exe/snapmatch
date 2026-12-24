import { describe, expect, it, beforeEach } from "vitest";
import { env, SELF } from "cloudflare:test";
import { hmacHex } from "../src/lib.js";

// Storage is shared between tests since vitest 4, so each install comes from its own
// address, so the per-address install limit does not trip.
let installCount = 0;
async function install() {
  installCount += 1;
  const res = await SELF.fetch("https://relay.test/api/install", {
    method: "POST", headers: { "CF-Connecting-IP": `192.0.2.${installCount % 250}` },
  });
  return res.json();
}

async function signedBody(secret, body) {
  const text = JSON.stringify(body);
  const sig = await hmacHex(secret, text);
  return { text, sig };
}

describe("POST /api/install", () => {
  it("issues an install_id and secret", async () => {
    const body = await install();
    expect(body.install_id).toBeTruthy();
    expect(body.secret).toBeTruthy();
  });
});

describe("POST /api/register", () => {
  it("accepts a correctly signed, fresh registration", async () => {
    const { install_id, secret } = await install();
    const target = "https://random-words.trycloudflare.com";
    const { text, sig } = await signedBody(secret, {
      install_id, public_id: "abc123", target, title: "Test Wedding", ts: Math.floor(Date.now() / 1000),
    });
    const res = await SELF.fetch("https://relay.test/api/register", {
      method: "POST", body: text, headers: { "X-Sig": sig },
    });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.ok).toBe(true);
  });

  it("rejects a bad signature", async () => {
    const { install_id } = await install();
    const target = "https://random-words.trycloudflare.com";
    const body = JSON.stringify({
      install_id, public_id: "badsig1", target, title: "Test", ts: Math.floor(Date.now() / 1000),
    });
    const res = await SELF.fetch("https://relay.test/api/register", {
      method: "POST", body, headers: { "X-Sig": "0000000000000000000000000000000000000000000000000000000000000000" },
    });
    expect(res.status).toBe(401);
    expect((await res.json()).error).toBe("bad_signature");
  });

  it("rejects a target that isn't a trycloudflare.com host", async () => {
    const { install_id, secret } = await install();
    const { text, sig } = await signedBody(secret, {
      install_id, public_id: "badhost1", target: "https://evil.example.com", title: "Test",
      ts: Math.floor(Date.now() / 1000),
    });
    const res = await SELF.fetch("https://relay.test/api/register", {
      method: "POST", body: text, headers: { "X-Sig": sig },
    });
    expect(res.status).toBe(400);
    expect((await res.json()).error).toBe("bad_target");
  });

  it("rejects an old timestamp", async () => {
    const { install_id, secret } = await install();
    const tenMinutesAgo = Math.floor(Date.now() / 1000) - 10 * 60;
    const { text, sig } = await signedBody(secret, {
      install_id, public_id: "oldts1", target: "https://random-words.trycloudflare.com",
      title: "Test", ts: tenMinutesAgo,
    });
    const res = await SELF.fetch("https://relay.test/api/register", {
      method: "POST", body: text, headers: { "X-Sig": sig },
    });
    expect(res.status).toBe(400);
    expect((await res.json()).error).toBe("stale_timestamp");
  });

  it("rejects a public_id already owned by a different install", async () => {
    const a = await install();
    const b = await install();
    const target = "https://random-words.trycloudflare.com";
    const first = await signedBody(a.secret, {
      install_id: a.install_id, public_id: "shared1", target, title: "A", ts: Math.floor(Date.now() / 1000),
    });
    await SELF.fetch("https://relay.test/api/register", { method: "POST", body: first.text, headers: { "X-Sig": first.sig } });

    const second = await signedBody(b.secret, {
      install_id: b.install_id, public_id: "shared1", target, title: "B", ts: Math.floor(Date.now() / 1000),
    });
    const res = await SELF.fetch("https://relay.test/api/register", { method: "POST", body: second.text, headers: { "X-Sig": second.sig } });
    expect(res.status).toBe(403);
    expect((await res.json()).error).toBe("owned_by_another_install");
  });

  it("does not rewrite KV when the target hasn't changed", async () => {
    const { install_id, secret } = await install();
    const target = "https://same-target.trycloudflare.com";
    const payload = { install_id, public_id: "nochange1", target, title: "Test" };
    const first = await signedBody(secret, { ...payload, ts: Math.floor(Date.now() / 1000) });
    await SELF.fetch("https://relay.test/api/register", { method: "POST", body: first.text, headers: { "X-Sig": first.sig } });
    const before = await env.RELAY_KV.get("event:nochange1");

    const second = await signedBody(secret, { ...payload, ts: Math.floor(Date.now() / 1000) + 1 });
    const res = await SELF.fetch("https://relay.test/api/register", { method: "POST", body: second.text, headers: { "X-Sig": second.sig } });
    const body = await res.json();
    expect(body.changed).toBe(false);
    const after = await env.RELAY_KV.get("event:nochange1");
    expect(after).toBe(before); // unchanged string, proves no re-write happened
  });
});

describe("GET /e/<public_id>", () => {
  it("never receives or stores a guest token, even if one is sent where a server could see it", async () => {
    const { install_id, secret } = await install();
    const target = "https://no-token-check.trycloudflare.com";
    const { text, sig } = await signedBody(secret, {
      install_id, public_id: "notoken1", target, title: "Test", ts: Math.floor(Date.now() / 1000),
    });
    await SELF.fetch("https://relay.test/api/register", { method: "POST", body: text, headers: { "X-Sig": sig } });

    // A real browser never sends the URL fragment to any server at all. Attack
    // a stronger claim than "we didn't send one": even a client that (by bug or
    // malice) puts a token-shaped value somewhere a server *can* see -- a query
    // string here -- the relay must not persist or echo it back anywhere.
    const planted = "PLANTED-GUEST-TOKEN-VALUE";
    const res = await SELF.fetch(`https://relay.test/e/notoken1?g=${planted}`);
    expect(res.status).toBe(200);
    const page = await res.text();
    expect(page).not.toContain(planted);

    const stored = await env.RELAY_KV.get("event:notoken1");
    expect(stored).not.toContain(planted);
  });

  it("shows the offline page for an unknown public_id", async () => {
    const res = await SELF.fetch("https://relay.test/e/does-not-exist");
    expect(res.status).toBe(404);
    const page = await res.text();
    expect(page).toMatch(/offline/i);
  });
});

describe("POST /api/unregister", () => {
  it("removes the mapping when signed by its owning install", async () => {
    const { install_id, secret } = await install();
    const target = "https://unreg-test.trycloudflare.com";
    const reg = await signedBody(secret, {
      install_id, public_id: "unreg1", target, title: "Test", ts: Math.floor(Date.now() / 1000),
    });
    await SELF.fetch("https://relay.test/api/register", { method: "POST", body: reg.text, headers: { "X-Sig": reg.sig } });

    const unreg = await signedBody(secret, { install_id, public_id: "unreg1", ts: Math.floor(Date.now() / 1000) });
    const res = await SELF.fetch("https://relay.test/api/unregister", { method: "POST", body: unreg.text, headers: { "X-Sig": unreg.sig } });
    expect(res.status).toBe(200);
    expect(await env.RELAY_KV.get("event:unreg1")).toBeNull();
  });
});

async function register(secret, body) {
  const { text, sig } = await signedBody(secret, { ...body, ts: Math.floor(Date.now() / 1000) });
  return SELF.fetch("https://relay.test/api/register", { method: "POST", body: text, headers: { "X-Sig": sig } });
}

describe("spare address (24 Dec 2026)", () => {
  it("stores a spare and offers both addresses, main first", async () => {
    const { install_id, secret } = await install();
    const target = "https://main-one.trycloudflare.com";
    const spare = "https://spare-one.trycloudflare.com";
    expect((await register(secret, { install_id, public_id: "spare1", target, spare, title: "T" })).status).toBe(200);
    const page = await (await SELF.fetch("https://relay.test/e/spare1")).text();
    expect(page.indexOf(target)).toBeGreaterThan(0);
    expect(page.indexOf(spare)).toBeGreaterThan(page.indexOf(target));
    const where = await SELF.fetch("https://relay.test/api/where/spare1");
    expect(where.headers.get("access-control-allow-origin")).toBe("*");
    expect(where.headers.get("cache-control")).toBe("no-store");
    expect((await where.json()).addresses).toEqual([target, spare]);
  });

  it("rejects a spare that is not a quick tunnel address, or equals the main one", async () => {
    const { install_id, secret } = await install();
    const target = "https://main-two.trycloudflare.com";
    for (const spare of ["https://evil.example.com", target]) {
      const res = await register(secret, { install_id, public_id: "spare2", target, spare, title: "T" });
      expect(res.status).toBe(400);
      expect((await res.json()).error).toBe("bad_spare");
    }
  });

  it("writes KV again only when main or spare changes", async () => {
    const { install_id, secret } = await install();
    const base = { install_id, public_id: "spare3", target: "https://m3.trycloudflare.com", title: "T" };
    await register(secret, { ...base, spare: "https://s3.trycloudflare.com" });
    const same = await (await register(secret, { ...base, spare: "https://s3.trycloudflare.com" })).json();
    expect(same.changed).toBe(false);
    const moved = await (await register(secret, { ...base, spare: "https://s4.trycloudflare.com" })).json();
    expect(moved.changed).toBe(true);
  });

  it("pages are never cached and the offline page keeps trying", async () => {
    const res = await SELF.fetch("https://relay.test/e/never-registered");
    expect(res.headers.get("cache-control")).toBe("no-store");
    const page = await res.text();
    expect(page).toContain("location.reload");
    expect(page).not.toContain("AbortSignal.timeout");
  });

  it("where answers 404 for an unknown event", async () => {
    expect((await SELF.fetch("https://relay.test/api/where/nobody")).status).toBe(404);
  });
});
