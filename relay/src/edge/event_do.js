// One Durable Object per event (name = public id), SQLite storage. docs/20-edge.md.
//
// Holds the event's public info, guests (token hashes only), the selfie job queue, match
// lists, photo flags and the laptop's state. Files: see blobs.js (R2, or DO storage).
import { DurableObject } from "cloudflare:workers";
import { hmac, installIdFor, sameText, sha256hex, verifyEd25519 } from "./crypto.js";
import { blobs } from "./blobs.js";

const LEASE_MS = 60_000;
const MAX_TRIES = 5;
const JOB_TTL_MS = 24 * 3600_000;    // a selfie never waits longer than this
const ONLINE_MS = 45_000;            // laptop counts as offline after this much silence
const CLOCK_WINDOW_MS = 5 * 60_000;
const MAX_FRAMES = 5;
const MAX_FRAME_BYTES = 8 * 1024 * 1024;
const MAX_PHOTO_BYTES = 6 * 1024 * 1024;
const SUBMISSION = /^[A-Za-z0-9_-]{16,64}$/;
const DONE = new Set(["matched", "no_match", "no_face", "failed", "expired"]);
const DEFAULT_LIMITS = { selfies_per_minute: 120, selfies_per_day: 3000, feed_per_day: 60000 };

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), {
    status, headers: { "content-type": "application/json", "cache-control": "no-store", ...extra },
  });
}

// JPEG, PNG, WebP or HEIC/HEIF, from the bytes, not the name or the declared type.
export function imageKind(bytes) {
  if (bytes.length < 12) return null;
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) return "jpeg";
  if (bytes[0] === 0x89 && bytes[1] === 0x50 && bytes[2] === 0x4e && bytes[3] === 0x47) return "png";
  const ascii = (a, b) => String.fromCharCode(...bytes.slice(a, b));
  if (ascii(0, 4) === "RIFF" && ascii(8, 12) === "WEBP") return "webp";
  if (ascii(4, 8) === "ftyp" && /^(heic|heix|hevc|hevx|mif1|msf1|heim|heis)$/.test(ascii(8, 12))) return "heic";
  return null;
}

function day(now) { return new Date(now).toISOString().slice(0, 10); }      // UTC, as Cloudflare resets
function minute(now) { return new Date(now).toISOString().slice(0, 16); }

export class EventDO extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.env = env;
    this.files = blobs(env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`
      create table if not exists meta (k text primary key, v text);
      create table if not exists guests (th text primary key, gid integer, sub text, created integer);
      create table if not exists jobs (id text primary key, th text, state text, frames integer,
        created integer, lease_until integer, tries integer default 0, gid integer, reason text, done_at integer);
      create index if not exists jobs_state on jobs (state, created);
      create table if not exists photos (id integer primary key, w integer, h integer, thumb integer default 0, web integer default 0);
      create table if not exists matches (gid integer, photo integer, seq integer, primary key (gid, photo));
      create table if not exists nonces (n text primary key, ts integer);
      create table if not exists usage (d text, k text, n integer, primary key (d, k));
      create table if not exists hidden (gid integer, photo integer, primary key (gid, photo));
    `);
  }

  // ---------- small state helpers ----------
  meta(key) {
    const row = this.sql.exec("select v from meta where k = ?", key).toArray()[0];
    return row ? row.v : null;
  }
  setMeta(key, value) {
    this.sql.exec("insert or replace into meta (k, v) values (?, ?)", key, value == null ? null : String(value));
  }
  info() {
    const raw = this.meta("info");
    return raw ? JSON.parse(raw) : null;
  }
  publicId() { return this.meta("public_id"); }
  laptopOnline(now) {
    if (now - this.lastSeen() < ONLINE_MS) return true;
    // The laptop's WebSocket pings are answered without waking this object (not billed);
    // the time of the last one says the laptop is still there.
    for (const ws of this.ctx.getWebSockets("laptop")) {
      const t = this.ctx.getWebSocketAutoResponseTimestamp(ws);
      if (t && now - t.getTime() < ONLINE_MS) return true;
    }
    return false;
  }
  ringLaptop() {
    for (const ws of this.ctx.getWebSockets("laptop")) {
      try { ws.send("job"); } catch (e) { /* closed: the laptop also polls */ }
    }
  }
  webSocketMessage() { /* the laptop only listens; its pings are auto-answered */ }
  webSocketClose(ws, code) { try { ws.close(code, "bye"); } catch (e) { /* already closed */ } }
  limits() { return { ...DEFAULT_LIMITS, ...(this.info()?.limits || {}) }; }
  // Counters live in memory and are saved at most every 2 minutes: the free plan allows 100,000
  // rows written a day per account, and one write per feed request would use most of it.
  // Per-minute counters stay in memory only.
  bump(key, now, n = 1) {
    const d = key.startsWith("m:") ? minute(now) : day(now);
    this.pending ||= new Map();
    const k = d + "|" + key;
    this.pending.set(k, (this.pending.get(k) || 0) + n);
    if (now - (this.flushedAt || 0) > 120_000) this.flushUsage(now);
  }
  flushUsage(now) {
    if (!this.pending) return;
    const thisMinute = minute(now) + "|";
    for (const [k, n] of [...this.pending]) {
      const cut = k.indexOf("|");
      const d = k.slice(0, cut);
      const key = k.slice(cut + 1);
      if (key.startsWith("m:")) {
        if (!k.startsWith(thisMinute)) this.pending.delete(k);
        continue;
      }
      this.sql.exec(`insert into usage (d, k, n) values (?, ?, ?)
                     on conflict (d, k) do update set n = n + excluded.n`, d, key, n);
      this.pending.delete(k);
    }
    this.flushedAt = now;
  }
  used(key, now) {
    const d = key.startsWith("m:") ? minute(now) : day(now);
    const row = key.startsWith("m:") ? null : this.sql.exec("select n from usage where d = ? and k = ?", d, key).toArray()[0];
    return (row ? row.n : 0) + ((this.pending && this.pending.get(d + "|" + key)) || 0);
  }
  // The laptop's last request: saved at most every 10 s (rows written, see bump).
  seenLaptop(now) {
    this.seen = now;
    if (now - Number(this.savedSeen || 0) > 10_000) {
      this.setMeta("laptop_seen", now);
      this.savedSeen = now;
    }
  }
  lastSeen() { return Math.max(this.seen || 0, Number(this.meta("laptop_seen") || 0)); }

  async tokenFor(submissionId) {
    const pid = this.publicId();
    return `e1.${pid}.${(await hmac(this.env.EDGE_SECRET, `guest/${pid}/${submissionId}`)).slice(0, 32)}`;
  }

  async fetch(request) {
    const url = new URL(request.url);
    const now = Date.now();
    const path = url.pathname;
    this.bump("d:req", now); // every request this event handles; photos are counted by the laptop
    try {
      if (path === "/info" && request.method === "GET") return this.getInfo(now);
      if (path === "/selfie" && request.method === "POST") return await this.selfie(request, now);
      if (path.startsWith("/g/")) return await this.guest(request, url, path.slice(3), now);
      if (path.startsWith("/laptop/")) return await this.laptop(request, url, path.slice(8), now);
      return json({ error: "not_found" }, 404);
    } catch (e) {
      console.log("event do error", e && e.message);
      return json({ error: "server" }, 500);
    }
  }

  // ---------- guests ----------
  getInfo(now) {
    const info = this.info();
    if (!info) return json({ error: "unknown" }, 404);
    const { name, subtitle, welcome_line, tamil, guests_open, accent, on_accent, status, photo_count, footer } = info;
    return json({
      public_id: this.publicId(), name, subtitle, welcome_line, tamil, guests_open, accent, on_accent, status,
      photo_count, footer, pin_enabled: !!info.pin_hash, laptop_online: this.laptopOnline(now),
    });
  }

  async selfie(request, now) {
    const info = this.info();
    if (!info) return json({ error: "unknown", message: "This event is not open yet." }, 404);
    if (!info.guests_open || info.status !== "live") {
      return json({ error: "event_closed", message: "The photographer has closed photo requests for this event." }, 403);
    }
    let form;
    try { form = await request.formData(); } catch (e) { return json({ error: "unreadable", message: "We could not read that photo. Please take a new selfie." }, 400); }
    const sid = String(form.get("submission_id") || "");
    if (!SUBMISSION.test(sid)) return json({ error: "bad_request", message: "Please reload the page and try again." }, 400);

    const existing = this.sql.exec("select id from jobs where id = ?", sid).toArray()[0];
    if (existing) return this.received(sid, true);

    if (form.get("consent") !== "on" || form.get("adult") !== "on") return json({ error: "consent", message: "Please tick both boxes." }, 400);
    const limits = this.limits();
    if (info.pin_hash) {
      if (this.used("m:pin_wrong", now) >= 30) return json({ error: "rate_limit", message: "Please wait a few minutes and try again." }, 429);
      const pin = String(form.get("pin") || "").trim();
      if (!sameText(await sha256hex(`pin/${this.publicId()}/${pin}`), info.pin_hash)) {
        this.bump("m:pin_wrong", now);
        return json({ error: "wrong_pin", message: "That PIN is not right. Ask the couple or the photographer." }, 403);
      }
    }
    if (this.used("m:selfie", now) >= limits.selfies_per_minute) {
      return json({ error: "rate_limit", message: "Lots of guests right now. Please try again in a minute." }, 429, { "retry-after": "30" });
    }
    if (this.used("d:selfie", now) >= limits.selfies_per_day) {
      return json({ error: "busy", message: "This event has had a lot of selfies today. Please try again tomorrow." }, 429);
    }

    const frames = form.getAll("selfie").filter((f) => f && typeof f.arrayBuffer === "function").slice(0, MAX_FRAMES);
    if (!frames.length) return json({ error: "unreadable", message: "We could not read that photo. Please take a new selfie." }, 400);
    const datas = [];
    for (const f of frames) {
      if (f.size > MAX_FRAME_BYTES) return json({ error: "too_large", message: "That photo is too large. Please try again." }, 413);
      const bytes = new Uint8Array(await f.arrayBuffer());
      if (!imageKind(bytes)) return json({ error: "unreadable", message: "We could not read that photo. Please take a new selfie." }, 400);
      datas.push(bytes);
    }
    const pid = this.publicId();
    // Files first, then the job row: "received" is only said once both are saved.
    for (let i = 0; i < datas.length; i++) {
      await this.files.put(`sel/${pid}/${sid}/${i}`, datas[i], "application/octet-stream");
    }
    const token = await this.tokenFor(sid);
    const th = await sha256hex(token);
    this.ctx.storage.transactionSync(() => {
      this.sql.exec("insert or ignore into jobs (id, th, state, frames, created, tries) values (?, ?, 'received', ?, ?, 0)", sid, th, datas.length, now);
      this.sql.exec("insert or ignore into guests (th, gid, sub, created) values (?, null, ?, ?)", th, sid, now);
      this.bump("m:selfie", now);
      this.bump("d:selfie", now);
    });
    await this.ensureAlarm(now);
    this.ringLaptop();
    return this.received(sid, false);
  }

  async received(sid, again) {
    const token = await this.tokenFor(sid);
    const job = this.sql.exec("select state from jobs where id = ?", sid).toArray()[0];
    const body = { state: job ? job.state : "received", token, submission_id: sid,
      next_url: "/g#g=" + token, gallery_url: "/g#g=" + token, matches_count: 0, candidates_count: 0 };
    if (again) body.again = true;
    return json(body);
  }

  guestRow(request) {
    const th = request.headers.get("x-token-hash") || "";
    return this.sql.exec("select th, gid, sub from guests where th = ?", th).toArray()[0] || null;
  }

  async guest(request, url, op, now) {
    const g = this.guestRow(request);
    if (!g) return json({ error: "gone" }, 404);
    if (op === "feed" && request.method === "GET") return this.feed(request, url, g, now);
    if (op === "job" && request.method === "GET") return json(this.jobState(g, now));
    if (op === "delete" && request.method === "POST") return this.deleteGuest(g);
    if (op === "reset-link" && request.method === "POST") return this.resetLink(g);
    if (op === "hidden" && request.method === "GET") return this.hiddenList(g, now);
    const hide = op.match(/^(hide|unhide)\/(\d{1,12})$/);
    if (hide && request.method === "POST") {
      if (g.gid == null) return json({ error: "not_found" }, 404);
      if (hide[1] === "hide") this.sql.exec("insert or ignore into hidden (gid, photo) values (?, ?)", g.gid, Number(hide[2]));
      else this.sql.exec("delete from hidden where gid = ? and photo = ?", g.gid, Number(hide[2]));
      return json({ ok: true });
    }
    return json({ error: "not_on_edge", message: "This is not available yet." }, 501);
  }

  jobState(g, now) {
    const job = g.sub ? this.sql.exec("select state, reason from jobs where id = ?", g.sub).toArray()[0] : null;
    let state = g.gid != null ? "matched" : job ? job.state : "expired";
    if (state === "leased") state = "checking";
    return { state, reason: job && job.reason ? job.reason : null, laptop_online: this.laptopOnline(now) };
  }

  async feed(request, url, g, now) {
    const info = this.info() || {};
    if (this.used("d:feed", now) >= this.limits().feed_per_day) {
      return json({ error: "busy", message: "Too busy right now. Your photos are safe; try again later." }, 429, { "retry-after": "300" });
    }
    this.bump("d:feed", now);
    const since = Number(url.searchParams.get("since") || 0);
    const pid = this.publicId();
    const edge = this.jobState(g, now);
    let rows = [];
    if (g.gid != null) {
      rows = this.sql.exec(`select m.photo as id, m.seq as seq, p.w as w, p.h as h from matches m
                            join photos p on p.id = m.photo where m.gid = ? and p.thumb = 1
                            and m.photo not in (select photo from hidden where gid = m.gid) order by m.seq`, g.gid).toArray();
    }
    const cursor = rows.reduce((a, r) => Math.max(a, r.seq), 0);
    const tag = `"${await sha256hex(`${cursor}/${rows.length}/${edge.state}/${edge.laptop_online}/${info.v || 0}/${Math.floor(now / 3600_000 / 3)}`)}"`.slice(0, 26) + '"';
    if (request.headers.get("if-none-match") === tag) return new Response(null, { status: 304, headers: { etag: tag, "cache-control": "no-store" } });
    // Signed image addresses good for 3 to 6 hours, rounded so the ETag above stays stable.
    const exp = (Math.floor(now / 1000 / 10800) + 2) * 10800;
    const items = [];
    for (const r of rows) {
      if (r.seq <= since) continue;
      const sign = async (v) => `/i/${pid}/${r.id}/${v}?exp=${exp}&sig=${await hmac(this.env.EDGE_SECRET, `img/${pid}/${r.id}/${v}/${exp}`)}`;
      items.push({ id: r.id, seq: r.seq, w: r.w, h: r.h, source: "photographer", thumb: await sign("thumb"), web: await sign("web"), original: null });
    }
    return json({
      cursor, total: rows.length, ids: rows.map((r) => r.id), items,
      processing: { pending: edge.state === "received" || edge.state === "checking" ? 1 : 0 },
      candidates: 0, link: "", edge,
      event: { status: info.status, guest_view_until: info.guest_view_until || "", name: info.name, public_id: pid,
        delivery_email: false, tamil: !!info.tamil, accent: info.accent, on_accent: info.on_accent, footer: !!info.footer,
        guest_uploads: false, edge: true },
    }, 200, { etag: tag });
  }

  async signed(id, variant, now) {
    const pid = this.publicId();
    const exp = (Math.floor(now / 1000 / 10800) + 2) * 10800;
    return `/i/${pid}/${id}/${variant}?exp=${exp}&sig=${await hmac(this.env.EDGE_SECRET, `img/${pid}/${id}/${variant}/${exp}`)}`;
  }

  async hiddenList(g, now) {
    if (g.gid == null) return json({ items: [] });
    const rows = this.sql.exec("select photo from hidden where gid = ? order by photo", g.gid).toArray();
    const items = [];
    for (const r of rows) items.push({ id: r.photo, thumb: await this.signed(r.photo, "thumb", now) });
    return json({ items });
  }

  async resetLink(g) {
    // A new random link for the same person; the old one stops working at once.
    const bytes = new Uint8Array(24);
    crypto.getRandomValues(bytes);
    const token = `e1.${this.publicId()}.${[...bytes].map((b) => b.toString(36).padStart(2, "0")).join("").slice(0, 32)}`;
    const th = await sha256hex(token);
    this.ctx.storage.transactionSync(() => {
      this.sql.exec("insert into guests (th, gid, sub, created) values (?, ?, ?, ?)", th, g.gid, g.sub, Date.now());
      this.sql.exec("delete from guests where th = ?", g.th);
    });
    return json({ token, gallery_url: "/g#g=" + token });
  }

  deleteGuest(g) {
    // "Delete my data" always works (CLAUDE.md rule 3): gone here at once, and the laptop is
    // told to delete its copy the next time it asks.
    this.ctx.storage.transactionSync(() => {
      if (g.gid != null) {
        this.sql.exec("delete from matches where gid = ?", g.gid);
        this.sql.exec("delete from hidden where gid = ?", g.gid);
        this.sql.exec("delete from guests where gid = ?", g.gid);
        const pending = JSON.parse(this.meta("deleted_gids") || "[]");
        pending.push(g.gid);
        this.setMeta("deleted_gids", JSON.stringify(pending.slice(-1000)));
      }
      this.sql.exec("delete from guests where th = ?", g.th);
      if (g.sub) this.sql.exec("update jobs set state = 'expired', done_at = ? where id = ? and state in ('received', 'leased')", Date.now(), g.sub);
    });
    return json({ ok: true });
  }

  // ---------- laptop ----------
  async verify(request, bodyBytes, now, publicKey) {
    const install = request.headers.get("x-snap-install") || "";
    const ts = Number(request.headers.get("x-snap-ts") || 0);
    const nonce = request.headers.get("x-snap-nonce") || "";
    const sig = request.headers.get("x-snap-sig") || "";
    if (!install || !nonce || !sig || !/^[A-Za-z0-9_-]{8,64}$/.test(nonce)) return "unsigned";
    if (Math.abs(now - ts) > CLOCK_WINDOW_MS) return "clock";
    const key = publicKey || this.meta("holder_pub");
    if (!key) return "unclaimed";
    if (install !== (await installIdFor(key))) return "not_holder";
    const message = [request.method, request.headers.get("x-orig-path") || "", String(ts), nonce, await sha256hex(bodyBytes)].join("\n");
    if (!(await verifyEd25519(key, sig, message))) return "bad_signature";
    const seen = this.sql.exec("select 1 from nonces where n = ?", nonce).toArray()[0];
    if (seen) return "replay";
    this.sql.exec("insert into nonces (n, ts) values (?, ?)", nonce, now);
    if (Math.random() < 0.02) this.sql.exec("delete from nonces where ts < ?", now - 2 * CLOCK_WINDOW_MS);
    return null;
  }

  async laptop(request, url, op, now) {
    const bodyBytes = new Uint8Array(await request.arrayBuffer());
    let body = {};
    if (op !== "photo" && bodyBytes.length) {
      try { body = JSON.parse(new TextDecoder().decode(bodyBytes)); } catch (e) { return json({ error: "bad_json" }, 400); }
    }
    if (op === "claim") return this.claim(request, bodyBytes, body, url, now);
    const problem = await this.verify(request, bodyBytes, now);
    if (problem) return json({ error: problem }, problem === "not_holder" ? 409 : 401);
    this.seenLaptop(now);
    if (op === "ws") {
      // A doorbell: the edge says "job" the moment a selfie arrives (docs/20-edge.md).
      if ((request.headers.get("upgrade") || "").toLowerCase() !== "websocket") return json({ error: "upgrade" }, 426);
      const pair = new WebSocketPair();
      this.ctx.acceptWebSocket(pair[1], ["laptop"]);
      this.ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
      return new Response(null, { status: 101, webSocket: pair[0] });
    }
    switch (op) {
      case "sync": return this.sync(body);
      case "next": return this.next(now, body);
      case "frame": return this.frame(url);
      case "renew": return this.renew(body, now);
      case "result": return this.result(body, now);
      case "photo": return this.photo(url, bodyBytes);
      case "matches": return this.setMatches(body);
      case "remove": return this.remove(body);
      case "status": return this.status(now);
      default: return json({ error: "not_found" }, 404);
    }
  }

  async claim(request, bodyBytes, body, url, now) {
    const pub = String(body.public_key || "");
    const problem = await this.verify(request, bodyBytes, now, pub);
    if (problem) return json({ error: problem }, 401);
    const pid = (request.headers.get("x-orig-path") || "").split("?")[0].split("/")[3] || "";
    if (!/^[A-Za-z0-9_-]{6,32}$/.test(pid)) return json({ error: "bad_request" }, 400);
    const holder = this.meta("holder_pub");
    const ownerHash = await sha256hex(`owner/${String(body.owner_code || "")}`);
    if (String(body.owner_code || "").length < 16) return json({ error: "owner_code" }, 400);
    if (holder && holder !== pub) {
      if (!body.takeover) return json({ error: "held", message: "Another laptop is running this event.", holder_seen: this.lastSeen() }, 409);
      if (!sameText(ownerHash, this.meta("owner_hash"))) return json({ error: "owner_code" }, 403);
    }
    if (!holder && this.meta("owner_hash") && !sameText(ownerHash, this.meta("owner_hash"))) return json({ error: "owner_code" }, 403);
    this.ctx.storage.transactionSync(() => {
      this.setMeta("public_id", pid);
      this.setMeta("holder_pub", pub);
      this.setMeta("owner_hash", ownerHash);
      this.setMeta("laptop_seen", now);
    });
    if (body.info) this.sync({ info: body.info });
    return json({ ok: true, holder: true, taken_over: !!(holder && holder !== pub) });
  }

  sync(body) {
    if (body.info && typeof body.info === "object") {
      const old = this.info() || {};
      const info = { ...body.info, v: (old.v || 0) + 1 };
      this.setMeta("info", JSON.stringify(info));
    }
    const tokens = Array.isArray(body.tokens) ? body.tokens.slice(0, 500) : [];
    const entries = [];
    for (const t of tokens) {
      if (!/^[0-9a-f]{64}$/.test(t.h) || !Number.isInteger(t.gid)) continue;
      this.sql.exec("insert into guests (th, gid, sub, created) values (?, ?, null, ?) on conflict (th) do update set gid = excluded.gid", t.h, t.gid, Date.now());
      entries.push({ h: t.h, public_id: this.publicId() });
    }
    const deleted = JSON.parse(this.meta("deleted_gids") || "[]");
    const work = entries.length
      ? this.env.DIRECTORY.get(this.env.DIRECTORY.idFromName("directory")).fetch("https://directory.do/put", { method: "POST", body: JSON.stringify({ entries }) })
      : Promise.resolve();
    return work.then(() => json({ ok: true, deleted_gids: deleted }));
  }

  next(now, body = {}) {
    // Leases that ran out go back in the queue; a job tried too often is marked failed.
    this.sql.exec("update jobs set state = 'failed', reason = 'tries', done_at = ? where state = 'leased' and lease_until < ? and tries >= ?", now, now, MAX_TRIES);
    const want = Math.max(1, Math.min(8, Number(body.max) || 1));
    const rows = this.sql.exec(`select id, frames, tries from jobs
      where (state = 'received' or (state = 'leased' and lease_until < ?)) and created > ?
      order by created limit ?`, now, now - JOB_TTL_MS, want).toArray();
    for (const job of rows) this.sql.exec("update jobs set state = 'leased', lease_until = ?, tries = tries + 1 where id = ?", now + LEASE_MS, job.id);
    const jobs = rows.map((j) => ({ id: j.id, frames: j.frames, attempt: j.tries + 1 }));
    const queue = this.sql.exec("select count(*) as n from jobs where state in ('received', 'leased')").toArray()[0].n;
    const deleted = JSON.parse(this.meta("deleted_gids") || "[]");
    return json({ job: jobs[0] || null, jobs, deleted_gids: deleted, queue });
  }

  async frame(url) {
    const id = url.searchParams.get("job") || "";
    const n = Number(url.searchParams.get("n") || 0);
    const job = this.sql.exec("select frames, state from jobs where id = ?", id).toArray()[0];
    if (!job || job.state !== "leased" || n < 0 || n >= job.frames) return json({ error: "not_found" }, 404);
    const body = await this.files.get(`sel/${this.publicId()}/${id}/${n}`);
    if (!body) return json({ error: "not_found" }, 404);
    return new Response(body, { headers: { "content-type": "application/octet-stream", "cache-control": "no-store" } });
  }

  renew(body, now) {
    this.sql.exec("update jobs set lease_until = ? where id = ? and state = 'leased'", now + LEASE_MS, String(body.job || ""));
    return json({ ok: true });
  }

  async result(body, now) {
    const id = String(body.job || "");
    const job = this.sql.exec("select id, th, state, frames, tries from jobs where id = ?", id).toArray()[0];
    if (!job) return json({ error: "not_found" }, 404);
    if (DONE.has(job.state)) return json({ ok: true, state: job.state, again: true });
    const state = String(body.state || "");
    if (state === "retry") {
      const next = job.tries >= MAX_TRIES ? "failed" : "received";
      this.sql.exec("update jobs set state = ?, reason = ?, done_at = ? where id = ?", next, String(body.reason || "laptop").slice(0, 40), next === "failed" ? now : null, id);
      return json({ ok: true, state: next });
    }
    if (!["matched", "no_match", "no_face"].includes(state)) return json({ error: "bad_state" }, 400);
    const gid = state === "no_face" ? null : Number(body.gid);
    if (state !== "no_face" && !Number.isInteger(gid)) return json({ error: "bad_gid" }, 400);
    this.ctx.storage.transactionSync(() => {
      this.sql.exec("update jobs set state = ?, gid = ?, reason = ?, done_at = ? where id = ?", state, gid, body.reason ? String(body.reason).slice(0, 40) : null, now, id);
      if (gid != null) this.sql.exec("update guests set gid = ? where th = ?", gid, job.th);
    });
    await this.dropFrames(id, job.frames);
    return json({ ok: true, state });
  }

  async dropFrames(id, frames) {
    const keys = [];
    for (let i = 0; i < frames; i++) keys.push(`sel/${this.publicId()}/${id}/${i}`);
    if (keys.length) await this.files.delete(keys);
  }

  async photo(url, bytes) {
    const id = Number(url.searchParams.get("id"));
    const v = url.searchParams.get("v");
    const w = Number(url.searchParams.get("w") || 0);
    const h = Number(url.searchParams.get("h") || 0);
    if (!Number.isInteger(id) || id <= 0 || !["thumb", "web"].includes(v)) return json({ error: "bad_request" }, 400);
    if (bytes.length > MAX_PHOTO_BYTES || imageKind(bytes) !== "jpeg") return json({ error: "not_jpeg" }, 400);
    await this.files.put(`p/${this.publicId()}/${id}/${v}.jpg`, bytes, "image/jpeg");
    this.sql.exec(`insert into photos (id, w, h, ${v}) values (?, ?, ?, 1)
                   on conflict (id) do update set ${v} = 1, w = excluded.w, h = excluded.h`, id, w, h);
    return json({ ok: true });
  }

  setMatches(body) {
    const lists = Array.isArray(body.lists) ? body.lists.slice(0, 200) : [];
    this.ctx.storage.transactionSync(() => {
      for (const list of lists) {
        const gid = Number(list.gid);
        if (!Number.isInteger(gid)) continue;
        // Write only what changed (reads are cheap, writes are the scarce free allowance).
        const have = new Map(this.sql.exec("select photo, seq from matches where gid = ?", gid).toArray().map((r) => [r.photo, r.seq]));
        const want = new Map();
        for (const p of (list.photos || []).slice(0, 5000)) {
          if (Number.isInteger(p.id) && Number.isInteger(p.seq)) want.set(p.id, p.seq);
        }
        for (const [photo] of have) if (!want.has(photo)) this.sql.exec("delete from matches where gid = ? and photo = ?", gid, photo);
        for (const [photo, seq] of want) {
          if (have.get(photo) !== seq) this.sql.exec("insert or replace into matches (gid, photo, seq) values (?, ?, ?)", gid, photo, seq);
        }
      }
    });
    return json({ ok: true });
  }

  async remove(body) {
    const photos = (body.photos || []).filter(Number.isInteger).slice(0, 500);
    const gids = (body.guests || []).filter(Number.isInteger).slice(0, 500);
    const pid = this.publicId();
    const keys = photos.flatMap((id) => [`p/${pid}/${id}/thumb.jpg`, `p/${pid}/${id}/web.jpg`]);
    if (keys.length) await this.files.delete(keys);
    this.ctx.storage.transactionSync(() => {
      for (const id of photos) { this.sql.exec("delete from photos where id = ?", id); this.sql.exec("delete from matches where photo = ?", id); }
      for (const gid of gids) { this.sql.exec("delete from matches where gid = ?", gid); this.sql.exec("delete from guests where gid = ?", gid); }
      if (body.ack_deleted) {
        const done = new Set(body.ack_deleted);
        this.setMeta("deleted_gids", JSON.stringify(JSON.parse(this.meta("deleted_gids") || "[]").filter((g) => !done.has(g))));
      }
    });
    return json({ ok: true, removed_photos: photos.length, removed_guests: gids.length });
  }

  status(now) {
    const counts = {};
    for (const r of this.sql.exec("select state, count(*) as n from jobs group by state").toArray()) counts[r.state] = r.n;
    const failed = this.sql.exec("select id, reason, tries from jobs where state = 'failed' order by created desc limit 20").toArray()
      .map((r) => ({ id: r.id.slice(0, 6), reason: r.reason, tries: r.tries }));
    const photos = this.sql.exec("select count(*) as n, sum(thumb) as t, sum(web) as w from photos").toArray()[0];
    return json({ jobs: counts, failed, photos, usage: { selfies_today: this.used("d:selfie", now), feed_today: this.used("d:feed", now), requests_today: this.used("d:req", now) } });
  }

  // ---------- clean-up: a selfie never waits more than 24 hours ----------
  async ensureAlarm(now) {
    if ((await this.ctx.storage.getAlarm()) == null) await this.ctx.storage.setAlarm(now + 3600_000);
  }

  async alarm() {
    const now = Date.now();
    const old = this.sql.exec("select id, frames from jobs where state in ('received', 'leased') and created <= ?", now - JOB_TTL_MS).toArray();
    for (const j of old) {
      await this.dropFrames(j.id, j.frames);
      this.sql.exec("update jobs set state = 'expired', done_at = ? where id = ?", now, j.id);
    }
    // Frames of finished jobs whose delete did not go through.
    const stale = this.sql.exec("select id, frames from jobs where state in ('failed', 'expired') and done_at > ?", now - 2 * JOB_TTL_MS).toArray();
    for (const j of stale) await this.dropFrames(j.id, j.frames);
    this.sql.exec("delete from usage where d < ?", day(now - 3 * 86400_000));
    const waiting = this.sql.exec("select count(*) as n from jobs where state in ('received', 'leased')").toArray()[0].n;
    if (waiting) await this.ctx.storage.setAlarm(now + 3600_000);
  }
}
