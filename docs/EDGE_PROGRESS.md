# Edge rebuild: progress (reread this and PROMPT_ALWAYS_ON_GUEST_LINK.md after any compaction)

Branch `upgrade/edge` (from `upgrade/wedding-ready`). Prompt: ~/Downloads/PROMPT_ALWAYS_ON_GUEST_LINK.md
plus Vijay's corrections (do the stage named; purge needs confirmation; static guest page; thin
path first; test targets). Vijay, 24 Dec: "dont ask me any questions, you should complete and i
should touch the final product" -- so stages run on without stopping; anything that needs him
(card, domain, production deploy, merge) is built up to that point and listed at the end.

## Live facts
- Live copy ~/SnapMatchLive/current, data ~/Library/Application Support/SnapMatch. Left STOPPED
  (Vijay asked to stop it on 24 Dec); start with scripts/live/start.sh.
- Verified backup 20261224-101844 (923 photos, 9 guests) before the Stage 1 start.
- Disk 31 GB free on 24 Dec.

## Stage 1 -- done 24 Dec
1. c673b40 offline-retry fix: deployed earlier (relay versions 8fc259f7, then 14d80193 with the
   Wi-Fi hint). Rollback: `cd relay && npx wrangler rollback <version-id>` (chain: 14d80193 ->
   8fc259f7 -> fe667990 -> 223afc44). Proof on the LIVE relay in a real browser, 10:19:
   app stopped -> QR address shows "Back in a moment" (evidence/edge-stage1/1-laptop-down.jpg);
   start.sh run, page not touched -> it moved by itself to the real guest page
   (2-recovered-no-touch.jpg).
2. Tunnel in its own process (launchd job `tunnels`), app restarts keep the address; a new
   address goes to the relay only after it has answered through public DNS
   (tests/test_tunnels.py::test_nothing_is_sent_to_the_relay_before_an_address_has_worked);
   the old one stays until the switch.
3. Named tunnel: needs the domain (Vijay). Not done.
- Correction 2: automatic event deletion removed entirely (94a121b). purge_expired needs an
  event id and confirmed=True; only `python -m app.tools.purge --delete ID --yes` calls it.
  SNAP_AUTO_PURGE no longer exists. Deployed to the live copy.

## Conflicts noted
- CLAUDE.md rule 3 "never write a selfie to disk": the prompt approves selfies waiting in
  private R2 up to 24 h. On the laptop the rule still holds (frames stay in memory).
- CLAUDE.md "retention purge must keep working": it still works, but only on confirmation.
- Prompt Stage 4 wants the edge link as a separate process; CLAUDE.md rule 6 says only the
  main process writes SQLite. The edge link writes guests and matches, so it runs as a thread
  in the app process.
- Global ~/.claude/CLAUDE.md "Studio only" rule: this work is local on this Mac, as before.

## Cloudflare facts relied on (official docs, read 24 Dec 2026)
- Static assets: "Requests to static assets are free and unlimited"; with
  not_found_handling = "single-page-application" and compatibility date >= 2025-04-01,
  "navigation requests will not invoke the Worker script". run_worker_first may be a list.
- Workers Free: 100,000 requests/day, reset at 00:00 UTC (05:30 IST); 10 ms CPU per request;
  over the limit: error 1027.
- Durable Objects on Free: SQLite only; 100,000 requests/day; 13,000 GB-s/day; 5 M rows read
  and 100,000 rows written per day; 5 GB total. WebSocket: incoming messages billed 20:1;
  setWebSocketAutoResponse replies are not charged.
- R2: 10 GB-month, 1 M Class A, 10 M Class B per month, no egress fee. Prompt: enabling R2
  needs a card (subscription checkout) -- Vijay's step. Until then R2 runs locally (wrangler dev).
- Static assets: 20,000 files, 25 MiB each on Free.

## Stage 2 -- thin path done 24 Dec (commits 679d2f5, a41156f)
- Design: docs/20-edge.md. Worker relay/src/edge (config relay/wrangler.edge.toml), laptop
  app/edge.py, static site scripts/build_edge_site.py -> relay/edge-site (not in git).
- R2 is NOT enabled on the account ("Please enable R2 through the Cloudflare Dashboard",
  code 10042), so files live in Durable Object storage (relay/src/edge/blobs.js, 8 shards,
  1.5 MB chunks). Free, no card. R2 is one uncommented binding away.
- Staging deployed: https://snapmatch-edge-staging.vijay-snapmatch.workers.dev (version
  7ed27661). Secret in ~/SnapMatchLive/edge-staging.secret (0600, not in git).
- PROVEN on staging, real Cloudflare, real dlib, test copy (SNAP_TEST_EDGE): static page
  opens and fills in the event (evidence/edge-stage2/1); selfie sent from the page, "Got your
  selfie" (2); matched, 39 photos shown from the edge store (3); test laptop stopped, page
  reloaded, 42 photos, 30/30 visible images loaded (4).
- tests/test_edge_e2e.py (10 tests on wrangler dev): thin path, same submission twice = one
  job and one guest, laptop off then on, no face, tampered signature, second laptop refused
  until takeover with the owner code, Not me / hidden / reset link, Delete my data reaches the
  laptop, old guest links, zip made on the phone (Chromium, WebKit, Firefox).
- Edge consent: CONSENT_VERSION_EDGE = 2026-12-v3-edge; text g1_privacy_1_edge and the
  privacy page's edge paragraphs. Vijay must read it before the production deploy.

## Stage 5 -- measurements (24 Dec, staging, test copy, real dlib, M-series Mac 8 cores)
Load run 1, 300 guests over 5 min plus 100 photos imported at the same time, code before
parallel jobs (evidence/edge-stage5/load-300-run1-before-parallel.txt):
- page/API p95 0.17 s (target < 2 s): PASS.
- lost jobs: 0 of 299 accepted (one send failed on the test client's own network before the
  edge took it; a real page resends it). PASS.
- selfie result: median 257 s, p95 378 s (target < 120 s): FAIL. The laptop did one job at
  a time and rescanned every guest after each job.
- Cloudflare analytics (GraphQL, 05:29-05:41 UTC): Worker 7,781 requests, DO 10,948
  requests, DO rows written 49,090 (free: 100,000/day), rows read 723,284 (5M/day), DO
  active time 150 s total (13,000 GB-s/day is not a concern). Images were NOT loaded in
  run 1. Rows written is the tightest free limit; fixed in 306af2b.

Load run 2, same 300 guests, parallel jobs, no import (load-300-run2-parallel.txt):
page/API p95 0.19 s; 300/300 matched, 0 errors; selfie result median 76 s, p95 121 s
(polled every 15 s, so up to 15 s high): just over the 120 s target. Cloudflare: Worker
3,247, DO 5,023, rows written 14,789.

Load run 3, 300 guests, each opening 40 thumbnails and 5 photos, 100 photos imported at the
same time, all write savings deployed (load-300-run3-images-import.txt):
- page/API p95 0.31 s, images p95 0.35 s: PASS.
- 300/300 matched, 0 errors, 0 lost: PASS.
- selfie result median 121 s, p95 167 s: FAIL against 120 s while photos import (the
  laptop's cores are shared between the import and selfies).
- Cloudflare 05:51-06:06 UTC: Worker 17,256; DO 19,615; rows written 11,168 (was 49,090
  in run 1 with the same import); rows read 1.15M; DO active 95 s.

Load run 4 (06:04 UTC), import slowed to 2 photos at a time while selfies wait (commit
after de85da4): 150 guests over 150 s (same 1 guest/s rate, half the length, to stay under
the day's rows-written allowance: 79,174 of 100,000 already used today), each opening 45
photos, 50 photos importing: page p95 0.30 s, 150/150 matched, 0 errors, selfie result
median 61 s, p95 76 s: PASS at this length. A full 5-minute rush with import at this
setting is NOT proven (run it on a fresh day before 12 Jan, never on an event day).

Requests per event (measured, run 3): about 58 Worker and 65 DO requests per guest visit
with 45 photos opened. 300 guests once each = ~20,000 DO requests (20% of the free day).
If every guest comes back twice more the same day: ~60,000 (60%). 500 guests x 3 visits:
~100,000 = the free limit. Free limit resets 05:30 IST.
Recommendation for January: take Workers Paid for January only if more than ~400 guests are
expected or the wedding runs across 05:30 IST with heavy use; otherwise free is enough with
the dashboard warning at 50% and 80%. Price not checked here: read it at checkout (Vijay).

Wi-Fi drop (wifi-drop-90s.txt): Wi-Fi off 90 s, back on by itself; edge saw the laptop
online 1 s after the network returned, no touch; a new selfie matched 47 s later. PASS.

Not run yet (not proven): 8-hour soak, full-disk test with a small disk image, lid-closed
sleep and wake, real phones on Jio/Airtel/Vi/BSNL, QR decode check before printing,
production deploy.

## Next
- Done 24 Dec: busy page keeps and resends the selfie; crash between match and send; 10
  copies at once; parallel jobs; 3 load runs; laptop WebSocket doorbell; dashboard edge
  status and usage; Check my event; runbook; camera 8 s fallback; in-app browser hint; QR
  quiet zone and edge links.
- Left: selfie p95 under 120 s during an import (give selfies more cores while a queue
  waits); 8 h soak; full-disk test; sleep test; real phones; production deploy (Vijay).
