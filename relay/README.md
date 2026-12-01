# SnapMatch relay

A tiny Cloudflare Worker (about 150 lines, `src/worker.js`) that gives the
guest QR a stable address even though the free quick tunnel's own address
changes every time the laptop restarts (docs/15 "Relay spec"). It stores no
personal data -- only an event id, its title, the current tunnel address, and
an install id. Free to run: Cloudflare Workers' free plan and Workers KV's free
plan both comfortably cover one organiser's events (checked 30 Nov 2026 --
100,000 KV reads/day, 1,000 KV writes/day, 1GB storage; one KV write per tunnel
restart per event, one read per guest visit).

## Deploy (one-time, needs a free Cloudflare account)

1. **Install dependencies** (needs Node.js; this only has to happen once):
   ```
   cd relay
   npm install
   ```
2. **Log in to Cloudflare** (opens a browser once):
   ```
   npx wrangler login
   ```
3. **Create the KV namespace** this Worker stores its data in:
   ```
   npx wrangler kv namespace create RELAY_KV
   ```
   Copy the `id` it prints into `wrangler.toml`'s `[[kv_namespaces]]` block,
   replacing `REPLACE_WITH_YOUR_KV_NAMESPACE_ID`.
4. **Deploy**:
   ```
   npm run deploy
   ```
   This prints your Worker's URL, something like
   `https://snapmatch-relay.<your-account>.workers.dev`.
5. **Turn off request logging** (no code can do this for you): in the
   Cloudflare dashboard, go to Workers & Pages -> snapmatch-relay -> Settings,
   and make sure "Logpush"/observability logging is off. The relay's own code
   never logs a guest token, but turning off platform-level request logs is an
   extra layer, and costs nothing.
6. **Point the app at it**: set `SNAP_RELAY_URL` to the URL from step 4 before
   starting `python -m app.run`, e.g.
   ```
   export SNAP_RELAY_URL=https://snapmatch-relay.<your-account>.workers.dev
   ```
   Or add it to `.env` (see `.env.example`). With no relay configured, the app
   still works -- the dashboard's QR just points straight at the tunnel's
   current address, which changes on every restart, so you'd reprint the QR
   each time. That's the entire reason this exists.

## Local development and tests (no Cloudflare account needed)

```
cd relay
npm install
npm test        # runs test/worker.test.js locally via @cloudflare/vitest-pool-workers
npm run dev     # wrangler dev, local KV simulation, for manual poking with curl
```

The test suite covers exactly what docs/16 B10 asks for on the relay side: a
bad HMAC signature is rejected, a `target` that isn't a `*.trycloudflare.com`
host is rejected, a stale `ts` (over 5 minutes old) is rejected, a `public_id`
already owned by a different install can't be overwritten, a no-op
registration (same target) doesn't rewrite KV, the event page never receives
or stores anything token-shaped, and unregister removes the mapping.

## Routes

| Route | What it does |
|-------|--------------|
| `POST /api/install` | Creates an `install_id` and a random secret, returns both once. Rate limited per IP (10/hour). |
| `POST /api/register` | Body `{install_id, public_id, target, title, ts}`, header `X-Sig: HMAC-SHA256(secret, raw body)`. Rejects a stale `ts` (over 5 min old), a `target` not matching `^https://[a-z0-9-]+\.trycloudflare\.com$`, and a `public_id` owned by a different install. Writes KV only if the target actually changed. |
| `GET /e/<public_id>` | A small HTML page (event title only) whose script reads `#g=` from the URL if present (saving it to this origin's own localStorage) or restores a previously saved one, checks `<target>/healthz` with a 4s timeout, then redirects to `<target>/e/<public_id>#g=<token>`. Shows an offline page with a 30s auto-retry if the target is unhealthy or unknown. |
| `POST /api/unregister` | Signed like register; removes an event's mapping (called when an event is deleted). |

## Why the organiser's own Cloudflare account, not a shared one

Each organiser running SnapMatch deploys their own copy of this Worker to
their own free Cloudflare account. There's no shared/hosted relay -- that would
mean one party's KV namespace holding every organiser's event data, which this
design deliberately avoids.
