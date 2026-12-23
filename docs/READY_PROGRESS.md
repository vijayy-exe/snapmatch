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
- Ports: guest 127.0.0.1:8000, admin 127.0.0.1:8001, cloudflared metrics 127.0.0.1:20241.
- Relay: `https://snapmatch-relay.vijay-snapmatch.workers.dev`, KV `29e00dad...`. Redirects
  guests to the tunnel (does not proxy).
- Logs: `~/Library/Logs/SnapMatch/app.log` (rotated 10 MB x 5).
- launchd job: `com.snapmatch.app` -> `app.supervise` -> `app.run` -> cloudflared.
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

## Found, to fix later
- Stopping the app left its cloudflared running (orphan pid 65592 on 24 Dec). Step 3.
- cloudflared's own lines are filtered with `"INF |"`, which never matches, so they flood the log
  as WARNING and the tunnel URL line is hidden. Step 2.
- Guest page `/e/<id>` has no Cache-Control header. Step 7.

## Step 2 so far (commits f399977, 41bec8c)
- `app/tunnels.py` (own launchd job "tunnels"): two quick tunnels, spare kept warm, relay knows both.
- Relay v2 (spare, /api/where, no-store, old-iOS fix): committed, **not deployed yet** (waiting for
  the step 1 outside run, whose checker reads the old page).
- Test copy: `bench/testcopy.py up|down` (~/SnapMatchTest, ports 8100/8101, local relay 8787).
- App restart with the OLD supervisor backoff: 13.6, 19.2, 27.5, 45.7, 89.2 s (backoff bug, fixed in
  41bec8c). Re-measure with the fix. Tunnel kill runs: in progress.
- One command: `scripts/live/start.sh|status.sh|stop.sh|backup.sh` (written, not yet run live).

## Current step / next action
1. Finish step 1 outside run (13/20 passing at 02:57). 2. Deploy relay v2 (rollback: `npx wrangler
rollback fe667990-6661-4611-acc6-869fbfadab97`). 3. Re-measure app restarts. 4. Switch live to app +
tunnels jobs, run 20 outside rounds again, then "Ready to scan".
