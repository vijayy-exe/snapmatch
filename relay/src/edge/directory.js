// One Durable Object: token hash -> event, only for guest links made before the edge
// existed (docs/20-edge.md). New tokens carry their event and never come here.
import { DurableObject } from "cloudflare:workers";

export class Directory extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec("create table if not exists links (h text primary key, public_id text not null)");
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/lookup") {
      const row = this.sql.exec("select public_id from links where h = ?", url.searchParams.get("h") || "").toArray()[0];
      return Response.json(row ? { public_id: row.public_id } : {}, { status: row ? 200 : 404 });
    }
    if (url.pathname === "/put" && request.method === "POST") {
      const body = await request.json();
      for (const e of (body.entries || []).slice(0, 500)) {
        if (/^[0-9a-f]{64}$/.test(e.h) && /^[A-Za-z0-9_-]{6,32}$/.test(e.public_id)) {
          this.sql.exec("insert or replace into links (h, public_id) values (?, ?)", e.h, e.public_id);
        }
      }
      return Response.json({ ok: true });
    }
    if (url.pathname === "/drop" && request.method === "POST") {
      const body = await request.json();
      for (const h of (body.hashes || []).slice(0, 500)) this.sql.exec("delete from links where h = ?", h);
      return Response.json({ ok: true });
    }
    return Response.json({ error: "not_found" }, { status: 404 });
  }
}
