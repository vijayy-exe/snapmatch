# SnapMatch runbook (one page)

Updated 24 Dec 2026. The older, longer version is `docs/archive/RUNBOOK-before-2026-12-24.md`
(LAN mode details, after-event steps).

**The one command.** In Terminal: `~/SnapMatchLive/current/scripts/live/status.sh`
It ends with `READY TO SCAN` or `NOT READY` and a `->` line under each problem saying what to do.
Also: `start.sh` (starts it, never a second copy), `stop.sh`, `backup.sh`, same folder.

## The day before
1. Run `status.sh`. Fix every `FAIL`. Read the `WARN`s (disk space, keep-until dates).
2. Organiser page http://127.0.0.1:8001 : event is **Live**, "New guests can join" is on,
   the go-live checklist on the event page is all ticked.
3. Scan the printed QR with your phone on **mobile data**. It must open the event page.
4. Backups run by themselves every 6 hours (03:30, 09:30, 15:30, 21:30) and are checked;
   `backup.sh` makes one now. Copy `~/SnapMatchBackups` to a USB drive the night before.
5. The week before: System Settings, General, Software Update, Automatic updates: turn off
   "Install macOS updates", so the Mac does not restart itself on the day.

## At the venue
1. Charger in, **lid open** all day (closing the lid sleeps any Mac).
2. Mac on the internet (venue Wi-Fi, or your phone's hotspot).
3. `status.sh` until `READY TO SCAN`. Dashboard shows **Ready to scan** too.
4. Scan the QR yourself once more.

## If something goes wrong
| You see | Do this |
|---|---|
| Guests: "Back in a moment" | Wait 1 minute: SnapMatch restarts itself and the page retries by itself. Then `status.sh`. |
| `status.sh`: internet FAIL | Fix the Mac's internet (hotspot). Guests come back by themselves. |
| A guest on venue Wi-Fi cannot open it, others can | Their page says it: turn Wi-Fi off, use mobile data. |
| No internet at the venue at all | Organiser page, Settings, **This Wi-Fi only** (LAN mode, old runbook section). Show its two QRs. |
| `status.sh`: disk FAIL | Delete things that are not SnapMatch. Never delete `~/Library/Application Support/SnapMatch` or `~/SnapMatchBackups`. |
| Mac restarted | Log in. SnapMatch starts by itself (launchd). Run `status.sh`. |
| Anything else stuck | `stop.sh`, then `start.sh`, then `status.sh`. Printed QR keeps working (the relay). |

## Rules
- Nothing is deleted by itself any more. To delete an old event: `python -m app.tools.purge`
  lists them; `--delete ID --yes` deletes one, only if it is past its keep-until date.
- Organiser pages only ever open on this Mac (127.0.0.1). Never share that address.
- Logs: `~/Library/Logs/SnapMatch/`. Backups: `~/SnapMatchBackups/`.

## Edge: going live (one page; Vijay does steps 1-3 once)
1. Deploy production (first time only, needs Vijay's yes):
   `cd relay && python ../scripts/build_edge_site.py && npx wrangler deploy -c wrangler.edge.toml`
   then `openssl rand -hex 32 > ~/SnapMatchLive/edge.secret && chmod 600 ~/SnapMatchLive/edge.secret`
   and `npx wrangler secret put EDGE_SECRET -c wrangler.edge.toml < ~/SnapMatchLive/edge.secret`.
   Undo: `npx wrangler rollback -c wrangler.edge.toml`, or set SNAP_GUEST_PATH back to tunnel.
2. Live config (~/SnapMatchLive/env): `SNAP_GUEST_PATH=edge` and
   `SNAP_EDGE_URL=https://snapmatch-edge.vijay-snapmatch.workers.dev`. Restart with scripts/live/start.sh.
3. Print the QR from the dashboard (it then points at the edge address). Old printed QRs on
   the relay keep working while the relay runs.
Every event day:
- Morning: `python -m app.tools.check_event` must end READY TO SCAN (needs a live event
  named "Check (test only)" for the full-path line).
- Dashboard dot says "Ready to scan". "Not ready" = this laptop cannot reach the edge;
  guests can still open the page and send selfies, which wait (up to 24 h).
- Laptop lid: keep it open and on power. If it sleeps, matching pauses and resumes by itself.
- No load tests or staging tests on the event day (same daily allowance).
If guests see "Lots of guests right now": the daily free request limit is near. Matched
photos are served by the Worker. The page itself (static) still opens and the selfie waits on
the phone; photos open again when the limit resets at 05:30 IST. See docs/EDGE_PROGRESS.md
for the measured requests per event and the paid plan decision.
