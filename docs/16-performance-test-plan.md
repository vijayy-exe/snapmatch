# 16. Performance and validation test plan

Purpose: know, with measurements, how much one laptop can handle and how fast guests see their photos, before telling any organiser "it works for a 500 guest wedding".

**What we know today**: one measurement from 27 Nov 2026 in a Linux container with dlib 20.0.1: about 0.1 to 1 s per photo on one CPU core at 2,000 px max side. Same person distances about 0.06 to 0.38, different people 0.71 to 1.01, on a handful of test photos. **Everything else below is a target or an estimate until measured.** Targets are provisional; after the first full run, adjust them once, write down why, and then hold them.

## Reference machines
| Id | Machine | Why |
|----|---------|-----|
| R1 | Vijay's MacBook (Apple silicon, note exact chip and RAM) | Wedding laptop |
| R2 | Windows laptop, 4 core Intel i5 or Ryzen 5, 8 GB | Typical organiser |
| R3 | Windows laptop, Intel i3 or older, 8 GB, HDD if possible | Low end floor; defines minimum spec |

Borrow R2 and R3 from friends or college labs. Record OS, CPU, cores, RAM, disk type, power mode (plugged in, best performance).

## Test data
| Set | Contents | Source |
|-----|----------|--------|
| D1 Faces | 15 to 25 people with consent: 2 selfies each plus 200 to 400 event style photos with labels of who is in each | Family photos, collected for task W6 |
| D2 Volume | 5,000 JPEGs, mix of 12 MP phone and 24 MP camera, 2 to 12 MB | Any large personal or club photo folder (faces not needed to be labelled) |
| D3 Synthetic vectors | 100,000 random unit vectors of 128 floats | Generated, for search speed only |
| D4 Hard cases | Bridal makeup, side angles, dim stage light, small faces in group shots, glasses, children | Subset of D1, tagged |

Never commit D1 or D4 photos. Keep them out of the repo (`bench/data/` is gitignored).

## Benchmarks (scripts live in `bench/`)
Each script prints a summary table and writes a CSV into `bench/results/<machine>-<date>/`. All take `--help`.

### B1 Engine speed: `bench/bench_engine.py`
- Input: D2. Options: `--max-side 1280,1600,2000,2400`, `--upsample 0,1`, `--procs 1..N`.
- Measures per photo: decode, resize, detect, landmarks plus embed, total ms; faces found; megapixels.
- Reports: p50, p95, max per photo; photos per minute for each process count; faces found per setting (so we see what lower resolution costs in missed faces).
- **Pass**: p95 per photo at the chosen default under 1.5 s on one R2 core; with N minus 1 processes on R2, at least 60 photos per minute **[provisional]**.

### B2 Search speed: `bench/bench_search.py`
- Input: D3. Times one guest vector against 1k, 10k, 50k, 100k face vectors (NumPy), and one photo with 10 faces against 1k guests.
- **Pass**: under 50 ms at 50k faces on R3. Expected to pass easily (50k × 128 floats is about 25 MB of maths).

### B3 Selfie latency: `bench/bench_selfie.py`
- Calls the real selfie endpoint in process with D1 selfies, event preloaded with 3k and 30k faces.
- Server side timing breakdown logged per request: receive, decode, face check, embed, match, database write.
- Run twice: idle, and while 1,000 photos are indexing.
- **Pass**: p95 under 2 s idle, under 4 s while indexing (selfie priority must work).

### B4 Guest load: `bench/load_guests.py`
- Async `httpx` script (or Locust, MIT licence). Each simulated guest: open welcome, post selfie, load feed, load 24 thumbs, open 5 web images, poll feed every 10 s for the rest of the run; 20% also download a phone size zip.
- Profiles: S = 50 guests arriving over 2 min; M = 150 over 5 min; L = 300 over 10 min; Burst = 60 guests in 60 s (MC announcement).
- Run against `127.0.0.1` and again **through a real quick tunnel** (the tunnel is the likely bottleneck).
- Measures: error rate by status code (count `429` separately), p50 and p95 per request type, laptop CPU and memory.
- **Pass (M through tunnel)**: errors under 0.5%, no `429`, selfie p95 under 8 s, feed p95 under 1.5 s, thumb p95 under 1 s.

### B5 Upload to guest latency: `bench/bench_e2e.py`
- Creates guests from D1 selfies, then drops D1 photos into a watched folder at a set rate (10, 60, 200 per minute) on top of a D2 backlog of 0, 500, 2,000.
- For each photo that contains a known guest, records time from file landing to the photo appearing in that guest's feed.
- **Pass**: p95 under 60 s when the backlog is under 100. With a backlog, actual delay should match the dashboard ETA within 25%.
- Also gives the formula used for the ETA: `delay ≈ backlog × seconds per photo / processes + poll interval`.

### B6 Soak: `bench/soak.py`
- 2 hours on R2: profile S load plus importing 5,000 photos. Sample RSS and CPU every 10 s (psutil, BSD licence).
- **Pass**: no crash, no stuck queue, memory after warm up grows under 10%, peak app memory under 2 GB total for all processes **[provisional]**, dashboard stays responsive (p95 under 500 ms).

### B7 Accuracy: `bench/accuracy_eval.py`
- Input: D1 with `labels.csv` (photo, person names). Runs selfie of each person against all photos for thresholds 0.40 to 0.65 in 0.01 steps.
- Reports per threshold: precision, recall, F1, false matches per 100 guests; recall by face height bucket (under 60, 60 to 120, over 120 px) and by D4 tag. HTML page per threshold showing false matches and misses as thumbnails.
- **Pass (to ship a default)**: precision at least 98% overall and no false match in the D4 makeup or children tags; recall at least 85% for faces over 120 px **[targets from doc 01, not yet measured]**. Report honestly if dlib cannot reach these; that triggers the engine decision in doc 18.
- Also measures the blur score and minimum face size to use for the selfie check in doc 14.

### B8 Network on real phones (manual, scripted checklist)
- 3 phones: cheap Android, mid Android, iPhone. Networks: Jio 4G, Airtel 4G, venue style Wi-Fi.
- Measure with a stopwatch and the app's own timing log: scan to welcome visible, selfie sent to first photos, gallery scroll smoothness, zip of 40 photos.
- Measure laptop upload speed at the venue and at home (any speed test site). This decides how many guests can download at once.
- **Pass**: scan to welcome under 4 s, selfie to photos under 8 s on 4G.

### B9 Failure and recovery: `tests/test_recovery.py` plus manual
| Case | How | Pass |
|------|-----|------|
| App killed while indexing | `kill -9` mid run, restart | Queue resumes, no duplicate faces or matches |
| Power loss during write | Kill during a database write loop | SQLite opens cleanly (WAL), integrity check ok |
| Tunnel dies | Kill `cloudflared` | New tunnel and relay updated within 60 s; guest page recovers by itself |
| Network switch | Wi-Fi to hotspot | Same as above |
| Laptop sleep and wake | Sleep 10 min | Recovers within 60 s, organiser told |
| Disk full | Fill a small test volume | Uploads refused with friendly message, nothing corrupted, app keeps serving galleries |
| Corrupt or huge file | Truncated JPEG, 80 MB TIFF, PNG bomb | Marked failed with a reason, worker continues (set Pillow max pixels) |
| Backup and restore | Back up, wipe, restore on another machine | Same galleries and tokens work |
| Migration | Old database version to new | Backup taken, migration succeeds, rollback tested |

### B10 Security and privacy checks: `tests/test_privacy.py`
- After a selfie run, search the whole data folder and logs for the selfie's bytes and for any JPEG with the selfie's size: none found.
- Logs contain no tokens, emails, or vectors (regex scan of log files).
- Admin routes return 404 on the guest port and through the tunnel.
- A guest token cannot load another guest's photo, even with a valid signature for a different guest id.
- Signed image URL with a changed photo id fails.
- Relay request logs (in a local `wrangler dev` run) never contain `#g=` tokens.
- GPS and EXIF stripped from guest uploads and from all thumb and web variants.
- Delete my data and retention purge remove rows and files.

## Storage estimate (check with B1 data)
| Item | Estimate per photo | Per 3,000 photos |
|------|-------------------|------------------|
| Original | 3 to 12 MB **[varies by camera]** | 9 to 36 GB |
| Web 1600 px | 0.3 to 0.5 MB **[estimate]** | 0.9 to 1.5 GB |
| Thumb 400 px | 30 to 50 KB **[estimate]** | 90 to 150 MB |
| Face vectors | 512 bytes per face | about 10 MB |

The dashboard should warn at 90% disk and before import when the folder size exceeds free space.

## Bandwidth from the laptop (why phone size is the default)
**[Estimate]** 300 guests, 40 photos each, all viewed once at web size (0.4 MB): about 4.8 GB out of the laptop. At 20 Mbps upload that is about 30 minutes of total transfer, spread over days, which is fine. The same guests taking original zips (10 MB per photo) would be about 120 GB, around 13 hours at 20 Mbps. Measure real upload speed in B8 before allowing originals.

## Capacity table (fill after measuring)
| Measure | R1 | R2 | R3 |
|---------|----|----|----|
| Photos indexed per minute (default settings, N minus 1 processes) | TBD | TBD | TBD |
| Time to index 3,000 photos | TBD | TBD | TBD |
| Selfie p95, idle / while indexing | TBD | TBD | TBD |
| Max guests (B4 profile) with errors under 0.5%, local | M and Burst pass (not yet tried past L, see T11 note above) | TBD | TBD |
| Max guests with errors under 0.5%, through tunnel | TBD -- needs the real network, see T11 note above | TBD | TBD |
| Upload to guest p95, backlog under 100 | TBD | TBD | TBD |
| Peak memory, all processes | TBD | TBD | TBD |
| Disk used per 1,000 photos | TBD | TBD | TBD |
| Laptop upload speed (venue / home) | TBD | n/a | n/a |
| Precision / recall at chosen threshold (D1) | TBD | same | same |
| **Supported event size** (guests, photos) | TBD | TBD | TBD |

"Supported event size" is the largest event where every pass line above holds, with a 30% margin. This becomes the published minimum spec and the in app warning ("This laptop is rated for about N photos per event").

**Status (T7, 1 Dec 2026, R1 = this Mac, Apple silicon arm64, 8 logical cores, 8GB RAM)**:
every row above still needs real D1 (2 selfies x 15-25 people, 200-400 labelled
event photos) and D2 (5,000+ JPEGs) to mean anything -- neither exists in this
repo yet (`bench/data/` is gitignored and currently empty), so none are filled
with a real number here; doing so with the tiny committed test fixtures instead
would be a fabricated capacity claim, not a measurement. What's genuinely done:
- **B2 (search speed)** needs no external data and is real: 50k faces in 7.2ms
  min / 8.2ms avg on R1 (see `bench/results/R1-real-2026-12-01/`), comfortably
  under the 50ms pass line.
- **B9 and B10** (failure/recovery, privacy) are real, automated, and passing --
  15 tests across `tests/test_recovery.py`/`tests/test_privacy.py`, 4 rows
  honestly skipped (tunnel/relay needs T8, backup/restore needs T16, laptop
  sleep is a manual check) rather than faked.
- **B1, B3, B4, B5** all ran successfully end-to-end against the small committed
  `tests/fixtures/` as a smoke test of the scripts themselves (see
  `bench/results/R1-smoke-not-representative-2026-12-01/`) -- every pass line
  happened to come back PASS, but with 4-5 photos/selfies instead of thousands,
  these numbers say nothing about real capacity and must not be read as R1's
  actual rating.
- **B6, B7, B8** are written and (B6, B7) smoke-tested the same way, but are not
  due yet per the "When to run" table below (B6: before each release; B7 needs
  D1; B8 needs real phones at a venue).

**Status (T11, 1 Dec 2026)**: real B4 numbers, local only -- profile M (150
guests over 5 min) and Burst (60 guests in 60s) both ran against this Mac
directly (127.0.0.1, no tunnel): 0% errors, 0 `429`s, selfie p95 638ms (M) /
1,119ms (Burst), feed p95 under 3ms, both comfortably inside the pass lines
(`bench/results/rehearsal-local-*-2026-12-01/`). **"Through the tunnel" could
not be measured in this environment**: this sandbox's network cannot reliably
resolve a freshly-created `*.trycloudflare.com` subdomain (confirmed with
plain `curl`/`dig`, not just this app's code -- sometimes resolves, usually
doesn't, independent of the SSL fix in T8), so the tunnel-specific part of B4
(and the rest of T11's "through the tunnel" requirement) needs to be run for
real on the actual wedding laptop's actual network, not here.

**Next step**: drop 2,000+ JPEGs into `bench/data/volume/` (D2) and set up D1
(selfies + labelled photos) per `bench/README.md`, then re-run B1, B3, B4, B5 for
real numbers to fill this table. R2/R3 need a second and third physical machine,
borrowed per the Reference machines table above.

## Privacy and DPDP impact of the new flow
Covered in doc 17. The tests that prove it are in B10.

## When to run
| Run | When |
|-----|------|
| B1, B2, B3, B7 | First time in week W4 (doc 18), again after any engine or resize change |
| B4, B5, B9, B10 | Week W4, and again in the W7 rehearsal on R1 through the tunnel |
| B6 | Before each release |
| B8 | At the venue or a similar hall before the wedding, then once per new venue type |
