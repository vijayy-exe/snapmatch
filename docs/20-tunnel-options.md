# How phones reach the laptop: options and free limits (24 Dec 2026)

Facts are from the official pages read on 24 Dec 2026 (links below). Anything not on those
pages is marked **not stated** or **assumption**.

## The three options

| | Current: quick tunnels + relay + warm spare | Named Cloudflare Tunnel | Tailscale Funnel |
|---|---|---|---|
| Cost | Free | Free tunnel, but it needs a domain on Cloudflare: **assumption**, a domain costs money every year (the page read did not state it) | Free Personal plan ("Free forever"), but "only suitable for non-commercial use" |
| New accounts | None (Cloudflare account already exists for the relay) | None (same Cloudflare account) plus a domain | A new Tailscale account |
| Stable address | Printed QR goes to the relay, which is stable; the tunnel address behind it changes | Yes, own hostname | Yes, `<machine>.<tailnet>.ts.net` |
| Limits | 200 requests in flight per tunnel, then 429; no SSE; "no uptime guarantee"; "for testing and development" | Not read in detail | "non-configurable bandwidth limits" (no numbers given); ports 443, 8443, 10000 only; Funnel "currently in beta" |
| Who sees guest photos in transit | Cloudflare (HTTPS ends at Cloudflare's edge) | Cloudflare (same) | Nobody but the Mac: the Funnel relay "does not decrypt the traffic" |
| Setup time | Done | About an hour plus buying a domain | About 30 min; DNS can take "up to 10 minutes" once |
| When it fails | A tunnel can die; the spare takes over in seconds (measured below), a new spare is made | One tunnel, no spare unless built | Single path; beta; unknown behaviour under a crowd (**not proven**) |

**Recommendation: keep the current setup for the wedding.** It costs nothing, needs no new
account and no domain, is built and measured, and now survives an app restart (same
address) and a dead tunnel (spare). Tailscale Funnel is the better privacy story (photos
are never readable in transit) and worth a test after the wedding, not before: it is in
beta, its bandwidth limit has no published number, and it needs a new account. Vijay said
to take the recommended option, so nothing changes unless he decides otherwise.

## Free limits for one event day

Numbers per day; daily limits reset at 00:00 UTC (05:30 in India, so mid-morning on the
wedding day, not mid-event). Guest numbers are an **assumption**: 300 guests, each opening
the QR or saved link 5 times.

| Limit (Free plan) | Use on the day | Margin |
|---|---|---|
| Workers: 100,000 requests a day; above it, Error 1027 | Guest page opens 1,500; open pages asking where the laptop moved (only after a failure) under 1,000; register calls: 1 per live event every 10 min = 144 per event (4 live events now = 576); status checks every 60 s = 1,440. About **4,500** | 20x |
| KV reads: 100,000 a day | One per page open and per register call: about **3,500** | 30x |
| KV writes: 1,000 a day (and 1 per second per key) | Only when the main or spare address changes: about 2 per tunnel replacement per live event. 20 replacements x 4 events x 2 = **160** | 6x |
| Quick tunnel: 200 requests in flight, then 429 | The gallery must load images a few at a time (step 6). Health checks: 2 tunnels every 5 s, one at a time | see step 6 |

The tunnels process never writes KV on a check: only when an address changes. Health
checks go to the tunnels directly, not through the Worker.

**Advice:** set the old test events ("dummy", "vijay") to closed before the wedding. Each
live event costs register calls and KV writes, and they are not needed.

## Sources
- Quick Tunnels: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/
- Workers limits: https://developers.cloudflare.com/workers/platform/limits/
- KV limits: https://developers.cloudflare.com/kv/platform/limits/ and pricing: https://developers.cloudflare.com/kv/platform/pricing/
- Tailscale Funnel: https://tailscale.com/kb/1223/funnel ; pricing: https://tailscale.com/pricing
- Not stated in those pages: whether a `~/.cloudflared/config.yaml` stops a quick tunnel (the
  brief says so; `app/tunnels.py` warns if the file exists; there is none on this Mac); how
  long a KV write takes to reach every location (only "cacheTtl minimum 30 seconds"). The
  spare address is in the same KV record ahead of time, so a switch does not wait for that.
