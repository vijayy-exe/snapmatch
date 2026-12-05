# legacy-v1 — the original SnapMatch MVP (frozen)

This is the v1 codebase, merged in from what used to be the separate
`vijayy-exe/snapmatch` repository. **It is kept for reference and is not run,
tested or maintained.** The live application is everything at the repository
root.

Its full commit history came with it, so `git log -- legacy-v1/` and
`git log --follow legacy-v1/<file>` both work as normal.

## Why it is still here rather than deleted

v1 is not simply an older version of v2 — v2 is a rewrite, and a few things only
ever existed here:

- **`deploy/`** — the Oracle Always Free deployment (`oracle.md`, `Caddyfile`,
  `snapmatch.service`, `backup.sh`, `duckdns-update.sh`) and the laptop + tunnel
  route (`laptop.md`, `gh-pages-redirect/`). v2 took a different path (its own
  cloudflared manager plus the Cloudflare Worker relay in `relay/`), so none of
  this was carried over, but it is the documented fallback if the laptop plan
  ever has to be abandoned for a hosted one.
- **`CHANGES_PHASE1_UPGRADE.md`** — the phase 1 upgrade spec. It describes work
  that was implemented in **v2**, not here; see the root `docs/STATUS.md` for
  what was actually built and what was deliberately left undone.
- **`scripts/tune_threshold.py`, `scripts/load_test.py`** — superseded by the
  root `bench/` suite, which measures the real matching rules rather than a copy
  of them.

## What not to do with it

- Don't run its tests. `pytest.ini` at the root deliberately excludes this
  directory: these tests import a different app layout (one `app/main.py`, no
  guest/admin split) and would clash with the live `tests/conftest.py`.
- Don't copy code from here into the root expecting it to work. The data model
  changed substantially in v2 (`guest_vectors`, match bands, per-face quality
  columns, two listeners instead of one).
- `legacy-v1/CLAUDE.md` describes **v1's** rules and is out of date for this
  repository. The root `CLAUDE.md` is the one that applies.
