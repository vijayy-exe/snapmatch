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
