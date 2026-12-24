// Where the edge keeps files: matched photos and selfies waiting for the laptop.
//
// R2 when the PHOTOS binding exists (needs a card on the Cloudflare account). Otherwise a
// free store inside Durable Objects: SQLite rows, split into 1.5 MB chunks (a row holds at
// most 2 MB) and spread over SHARDS objects so no one object nears the Free plan's 1 GB.
// Durable Objects on Free: 5 GB in all (docs read 24 Dec 2026, docs/EDGE_PROGRESS.md).
import { DurableObject } from "cloudflare:workers";

const SHARDS = 8;
const CHUNK = 1_500_000;

function shardFor(key) {
  // The same photo or selfie always lands on the same shard.
  let h = 0;
  const base = key.split("/").slice(0, 3).join("/");
  for (let i = 0; i < base.length; i++) h = (h * 31 + base.charCodeAt(i)) >>> 0;
  return h % SHARDS;
}

export function blobs(env) {
  if (env.PHOTOS) {
    return {
      kind: "r2",
      put: (key, bytes, type) => env.PHOTOS.put(key, bytes, { httpMetadata: { contentType: type } }),
      get: async (key) => {
        const obj = await env.PHOTOS.get(key);
        return obj ? obj.body : null;
      },
      delete: (keys) => (keys.length ? env.PHOTOS.delete(keys) : Promise.resolve()),
    };
  }
  const stub = (key) => env.BLOBS.get(env.BLOBS.idFromName("blobs-" + shardFor(key)));
  return {
    kind: "do",
    put: async (key, bytes) => {
      const res = await stub(key).fetch("https://blobs.do/put?k=" + encodeURIComponent(key), { method: "POST", body: bytes });
      if (!res.ok) throw new Error("blob put " + res.status);
    },
    get: async (key) => {
      const res = await stub(key).fetch("https://blobs.do/get?k=" + encodeURIComponent(key));
      return res.ok ? res.body : null;
    },
    delete: async (keys) => {
      const byShard = new Map();
      for (const k of keys) {
        const s = shardFor(k);
        if (!byShard.has(s)) byShard.set(s, []);
        byShard.get(s).push(k);
      }
      await Promise.all([...byShard.entries()].map(([s, ks]) =>
        env.BLOBS.get(env.BLOBS.idFromName("blobs-" + s)).fetch("https://blobs.do/delete", { method: "POST", body: JSON.stringify(ks) })));
    },
  };
}

export class BlobStore extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec("create table if not exists chunks (k text, n integer, v blob, primary key (k, n))");
  }

  async fetch(request) {
    const url = new URL(request.url);
    const key = url.searchParams.get("k") || "";
    if (url.pathname === "/put" && request.method === "POST") {
      const bytes = new Uint8Array(await request.arrayBuffer());
      this.ctx.storage.transactionSync(() => {
        this.sql.exec("delete from chunks where k = ?", key);
        for (let i = 0, n = 0; i < Math.max(bytes.length, 1); i += CHUNK, n++) {
          this.sql.exec("insert into chunks (k, n, v) values (?, ?, ?)", key, n, bytes.subarray(i, i + CHUNK));
        }
      });
      return new Response("ok");
    }
    if (url.pathname === "/get") {
      const rows = this.sql.exec("select v from chunks where k = ? order by n", key).toArray();
      if (!rows.length) return new Response("not found", { status: 404 });
      const parts = rows.map((r) => new Uint8Array(r.v));
      const out = new Uint8Array(parts.reduce((a, p) => a + p.length, 0));
      let at = 0;
      for (const p of parts) { out.set(p, at); at += p.length; }
      return new Response(out);
    }
    if (url.pathname === "/delete" && request.method === "POST") {
      const keys = await request.json();
      for (const k of keys.slice(0, 2000)) this.sql.exec("delete from chunks where k = ?", k);
      return new Response("ok");
    }
    return new Response("not found", { status: 404 });
  }
}
