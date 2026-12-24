# Wedding-ready progress (live log)

Brief: the "SnapMatch: get it running, then make it dependable" prompt of 24 Dec 2026
(steps 1 to 8). Vijay said: work overnight, always take the recommended option, no
questions. After a compaction or new session: reread the brief and this file first.

## Live facts
- Checkout for development: `~/Documents/snapmatch/snapmatch2`, branch `upgrade/wedding-ready`.
  `~/Documents/snapmatch` (outer folder) is the old v1 repo with 258 staged changes: not ours, untouched.
  Backups in `~` (`snapmatch_*_backup_20261218`): untouched.
- **Live copy** (what launchd runs): `~/SnapMatchLive/current`, a git worktree at a fixed commit,
  updated only by `scripts/live/deploy.sh`. Outside Documents because a launchd job was denied
  reading `~/Documents` (`head: ... Operation not permitted`, 24 Dec 02:30).
- **Live data**: `~/Library/Application Support/SnapMatch` (snapmatch.db, photos/ 3.9 GB).
- Ports: guest 127.0.0.1:8000, admin 127.0.0.1:8001, cloudflared metrics 127.0.0.1:20241 (main) and 20242 (spare).
- Relay: `https://snapmatch-relay.vijay-snapmatch.workers.dev`, KV `29e00dad...`. Redirects
  guests to the tunnel (does not proxy).
- Logs: `~/Library/Logs/SnapMatch/app.log` (rotated 10 MB x 5).
- launchd jobs (since 24 Dec 03:25): `com.snapmatch.app` -> `app.supervise` -> `app.run`, and
  `com.snapmatch.tunnels` -> `app.supervise` -> `app.tunnels` -> two cloudflared (main + spare).
- One command (run from the live copy): `~/SnapMatchLive/current/scripts/live/status.sh` (also start/stop/backup).
- Events: 1 dummy (live), 2 hi (draft), 3 vijay (live), 4 **Vijay** (live, 486 photos) = the event
  to scan, 5 "Check (test only)" (live, sign-up closed) = test event for outside checks; its id
  is in `evidence/step1/test_event_id.txt`.

## Done
| What | Evidence |
|---|---|
| Backup verified (sqlite online backup, integrity ok, counts and photo checksums equal) | `evidence/step1/backup.txt`, copy in `~/SnapMatchBackups/20261224-022157` |
| Expiry check: nothing expired at 24 Dec 02:20; automatic purge would have deleted event 1 on 1 Jan and event 4 on 17 Jan (before the wedding). Automatic purge now off (`SNAP_AUTO_PURGE`), manual `python -m app.tools.purge` | commit 82cc22d, `tests/test_no_auto_purge.py` |
| Relay: c673b40 offline retry + Worker could not start under workerd (plain-value exports). Browser test on Chromium/WebKit/Firefox, fails on old code | commit e4ca4b8, `tests/test_relay_browser.py` |
| Relay deployed: was `223afc44-5fcb-46b9-8e7c-a3da5667213b`, now `fe667990-6661-4611-acc6-869fbfadab97`. Rollback: `cd relay && npx wrangler rollback 223afc44-5fcb-46b9-8e7c-a3da5667213b` | `evidence/step1/relay-before.txt`, `relay-deploy.txt` |
| App under launchd, parent of supervisor is launchd (pid 1) | `evidence/step1/swap.txt` |

## Conflicts found between the brief and the repo docs
1. `CLAUDE.md` rule 3 "Retention purge must keep working" vs brief "never delete events, including
   by the app's own expiry job". Safety wins: purge is manual now, still works when asked.
2. `CLAUDE.md` rule 6 "one app process plus a face process pool" vs brief step 2 "run the tunnel as
   its own process". Followed the brief: tunnels get their own launchd job.
3. `~/.claude/CLAUDE.md` says code work goes through the Studio, never this machine. SnapMatch is a
   local project on this Mac and the brief needs this Mac (launchd, live app), so work is local.
4. `docs/STATUS.md` (23 Dec) says the relay tests were not run: they ran now, 10 passed.
5. `~/Documents/snapmatch/CLAUDE.md` describes the old v1 app; `snapmatch2/CLAUDE.md` is current.

## Open questions (answered with the recommended option, per Vijay)
- Outside route: check-host.net (free, no account; reports are public, so only the test event).

## Fixed along the way
- Stopping the app left its cloudflared running: supervisor and tunnels now kill leftovers.
- cloudflared log filter never matched: fixed, the address is logged.
- Guest pages and gallery API had no Cache-Control: now no-store (099f95e).

## Step 1 result
- Outside, old setup: 20 of 20 rounds passed from India, Singapore and Germany, 02:45-03:04
  (`evidence/step1/outside-20.txt`). From this Mac, real event: 20/20 (`real-event-20.txt`).

## Step 2 result (commits f399977, 41bec8c, 279b7a1)
- Tunnel failure (kill the main cloudflared), 5 runs on the test copy: guests back via the spare in
  10.0, 10.5, 9.3, 9.2, 9.4 s; new spare ready in about 60-70 s. Target 30 s: met.
  `evidence/step2/restart_gap_tunnel.log`
- App restart (kill -9 the app), 5 runs, same address each time: 10.8, 6.7, 9.0, 8.9, 6.3 s
  (before the backoff fix: 13.6 ... 89.2 s). Target 60 s: met. `evidence/step2/restart_gap_app_after_fix.jsonl`
- Relay v2 deployed 24 Dec 03:21: version `8fc259f7-1145-4436-844a-15acb8887f53`. Rollback:
  `cd relay && npx wrangler rollback fe667990-6661-4611-acc6-869fbfadab97`. 3/3 outside rounds after.
- Live switched to app + tunnels jobs at 03:25 (the first `launchctl bootstrap` failed with I/O
  error 5 because the old job was still stopping; the app was reloaded by hand about a minute
  later; the install script now waits and retries). Status: READY TO SCAN, all checks passed,
  disk 19 GB is a warning (`evidence/step2/status-after-switch.txt`).
- Free limits and tunnel options: `docs/20-tunnel-options.md` (keep quick tunnels + spare).

## Step 4 so far (commits 5685bf2, 2c65003)
- Oldest supported: iOS 15.4, Chrome 111 (Android 8+). Older browsers get a readable message.
- color-mix fallbacks (fields lost their borders on older phones) with a test for every rule.
- iPhone HEIC photos could not be read at all: now converted with macOS sips. Sideways and huge photos tested.
- gallery.js left unread error replies open (no-store); fixed, matters for the 200-request tunnel limit.

## Found, to fix later
- Disk: 19 GB free. 3,000 wedding photos need about 26 GB with backups. Vijay must free space.
## Step 3 result (commit ba23b1d), test copy, evidence/step3/crash_matrix.jsonl
- Kill -9 app at 30 of 120 photos imported: back in 9.1 s; import pressed again: 90 saved,
  30 duplicates, 120 rows once each, all processed, integrity ok, 0 missing files, 0 temp files.
  One photo folder without a row (written just before the kill): harmless, not deleted.
- Kill a face worker 3 times during 80 photos: all 200 done, 0 failed, integrity ok.
- Kill both cloudflared: guests back in 62.2 s (new addresses, relay updated).
- Disk image 120 MB, guard 40 MB: import stopped with disk_full after 150, integrity ok, no
  half-written files.
- Found live: tunnels process leaked a database file per relay check and stopped after
  7 minutes ("Too many open files", launchd limit 256). Fixed (2409dfd), test fails on old
  code; open files then flat at 64 for 20 minutes (evidence/step2/tunnels-fd-watch.txt).
  Supervisor now raises the limit to 8192 (8197fb8). Supervisor state renamed so it no longer
  overwrites tunnels.json (31132ea).
- Dashboard checklist: keep-until warning added (battery, internet and disk were there).

## Step 5-7 results
- IPv4: relay and tunnel 200. IPv6: both publish AAAA records, but this Mac has no IPv6, so
  NOT proven (evidence/step5/ipv4-ipv6.txt).
- Wi-Fi blocking tunnels: relay page and gallery say to try mobile data (relay 14d80193).
  LAN fallback QR: existing "This Wi-Fi only" mode (old runbook section).
- Load through a real tunnel, one source address (evidence/step6): 30 guests 0 errors;
  100 guests 0 errors, p95 305 ms; 200 guests 0 errors, p95 206 ms, selfie p95 1.9 s. Needed
  the per-address selfie limit 120 -> 600 per 10 min (49bbc8b).
- Privacy: nothing listens on the Wi-Fi address; 47 organiser routes x2 methods x2 public
  addresses = 188 requests, all 404/405; FastAPI /docs and /openapi.json were public on the
  guest app, now off (1a12c2c); 9 secrets searched in 2.8 MB of logs: none found.
- Accuracy harness runs end to end (smoke test); real numbers need Vijay's family photos (T10).

## Step 8 result
- 3-hour soak, 04:37-07:37 (evidence/step8/soak.jsonl, soak-summary.txt). Live: public check
  of the test event every minute, 167 of 168 passed; the one failure was 04:46, the planned
  Wi-Fi-off test. Open files flat (app 18-19, tunnels 33-35), memory flat (app peak 104 MB,
  tunnels peak 116 MB), 0 restarts, 0 tunnel switches, disk 18.2 -> 17.9 GB.
- Test copy beside it: 16 rounds of 30 guests + 20 photos. 11 rounds under 1% errors (p95
  350-860 ms); round 1 4.3%, 16 2.6%, and rounds 10-11 (06:28, 06:40) 17-22%: requests
  given up by the load client after 15 s, every answer the app did give was 200, and the
  live app's own checks passed every minute through those rounds. Cause NOT proven (likely
  the test tunnel or the home uplink under one-address load); the test tunnel never switched.
- Outside checker back after the 502s: 20 of 20, 04:55-05:16, Germany/India/Singapore
  (evidence/step2/outside-20-final.txt).
- Final status.sh 07:40: READY TO SCAN, only WARN is 18 GB free (evidence/step8/final-status.txt).
- Test copy brought down at 07:41.

## Current step / next action
Done. Left for Vijay: see "Only Vijay can do" in docs/RUNBOOK.md and the final report.
