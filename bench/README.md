# Benchmarks (docs/16)

Every script below takes `--help`, prints a summary table to stdout, and writes
a CSV (plus, for B7, an HTML report per threshold) into
`bench/results/<machine>-<date>/`. `bench/data/` and `bench/results/` are both
gitignored -- never commit real photos, selfies, or label files.

Run them from the repo root with the project's venv active:

```
source .venv/bin/activate
python bench/bench_engine.py --help
```

## Test data you need to provide first (docs/16 "Test data")

| Set | Where | What |
|-----|-------|------|
| D1 Faces | `bench/data/faces/` | `labels.csv` (photo,person[,tags]), `selfies/<person>*.jpg`, `photos/<file>.jpg` -- 15-25 consenting people, 2 selfies each, 200-400 event-style photos |
| D2 Volume | `bench/data/volume/` | 5,000+ JPEGs, any content, faces not required to be labelled |
| D3 Synthetic vectors | nothing to provide | `bench_search.py` generates its own 100k random unit vectors |
| D4 Hard cases | tagged rows inside D1's `labels.csv` | bridal makeup, side angles, dim light, small faces, glasses, children |
| D5 Rules set | `bench/data/small/` | `labels.csv` (**photo,people** -- several people per photo, separated by `;`), `selfies/<person>/1.jpg 2.jpg 3.jpg`, `photos/*.jpg` -- 8-10 consenting people, 3 selfies each, photos they are in **plus lookalikes: siblings and cousins especially** |

D5 is a different shape from D1 on purpose. The phase 1 rules ("one face, one
guest", the margin against the runner-up, the `maybe` band) can only be measured
when a photo's *full* cast is known and when people who genuinely look alike are
present -- a dataset of easily distinguishable strangers scores near-perfectly
and tells you nothing. `bench/rules_eval.py` reads D5; `bench/accuracy_eval.py`
reads D1.

**Never commit D1 or D4 photos.** Every script falls back to the small, already-committed
`tests/fixtures/*.jpg` when its real data folder is empty, so you can smoke-test
that a script still runs -- the printed numbers in that case are explicitly
flagged as not representative and must be re-run once real data is in place.

## Scripts

| Script | Measures | Needs |
|--------|----------|-------|
| `bench_engine.py` (B1) | Face engine speed: decode/resize/detect/landmarks+embed per photo, photos/minute by process count | D2 |
| `bench_search.py` (B2) | Pure NumPy vector search speed at 1k-100k faces | nothing (generates D3 itself) |
| `bench_selfie.py` (B3) | Real selfie latency (the actual face pool + matching code) idle vs while 1,000 photos index, against 3k/30k preloaded faces | D1 selfies (faces preloaded are synthetic -- matching speed itself is B2's job) |
| `load_guests.py` (B4) | Guest load profiles (S/M/L/Burst) against a real running guest app, error rates, p50/p95 per request type | A running `app.run` (or just the guest app) with one event created first |
| `bench_e2e.py` (B5) | Upload-to-guest latency: drops photos into a watched folder, times each guest's own photo landing in their feed | D1 selfies (falls back to fixtures otherwise) |
| `soak.py` (B6) | 2-hour soak: RSS/CPU of the whole app process tree, `/healthz` responsiveness | D1 selfies optional; not part of the first T7 run (docs/16: "before each release") |
| `accuracy_eval.py` (B7) | Precision/recall/F1 by threshold, recall by face-height bucket and D4 tag, blur/face-size distribution | D1 with `labels.csv` |

### Examples

```
# B1: sweep resize/upsample settings and process counts over D2
python bench/bench_engine.py --input bench/data/volume --limit 300

# B2: no data needed
python bench/bench_search.py

# B3: selfie latency idle vs busy
python bench/bench_selfie.py --selfies bench/data/faces/selfies

# B4: start the app first in another terminal, create one event, then:
python -m app.run &
python bench/load_guests.py --base-url http://127.0.0.1:8000 --public-id <event public_id> --profile S
# and again through a real quick tunnel once one exists (T8):
python bench/load_guests.py --base-url https://your-tunnel.trycloudflare.com --public-id <id> --profile M

# B5: upload-to-guest latency at a few rate/backlog combinations
python bench/bench_e2e.py --rate 60 --backlog 0
python bench/bench_e2e.py --rate 60 --backlog 500
python bench/bench_e2e.py --rate 200 --backlog 2000

# B6: a real 2-hour soak before a release
python bench/soak.py --duration 7200 --photos 5000

# B7: needs bench/data/faces/labels.csv -- see the layout above
python bench/accuracy_eval.py

# Phase 1 part 5: pick the new matching values. Needs bench/data/small/ (D5).
# Runs the real app.matching rules, not a copy of them.
python bench/rules_eval.py --data bench/data/small
python bench/rules_eval.py --data bench/data/small --pick --min-precision 0.98 --html
```

### A note on B4's rate limiter

`SNAP_SELFIE_RATE_LIMIT` defaults to 6 selfies per 10 minutes per IP (docs/14).
A load test from one machine looks like one IP to the app, so raise it before
running B4/B5/B6 for real, e.g. `SNAP_SELFIE_RATE_LIMIT=100000 python -m app.run`
-- otherwise you are only measuring the rate limiter, which is correct behavior,
just not what B4 is trying to measure.

## tests/test_recovery.py (B9) and tests/test_privacy.py (B10)

These are ordinary pytest files (`pytest -q tests/test_recovery.py
tests/test_privacy.py`), not scripts here, since most of the B9/B10 table is
naturally expressed as an assertion against the real app rather than a
standalone tool. A few rows are `pytest.mark.skip`'d with a reason instead of
faked: anything needing a tunnel/relay (T8) or backup/restore (T16, Phase 2)
isn't built yet, and "laptop actually sleeps for 10 minutes" needs a human.

## Filling in docs/16's capacity table

After running B1-B5 (and B9/B10, which don't produce capacity numbers but do
need to pass), copy the relevant printed numbers into docs/16's "Capacity
table", one column per reference machine (R1 = the wedding laptop, R2/R3 =
borrowed machines). Mark any pass line that fails and open a fix task rather
than quietly lowering the target.
