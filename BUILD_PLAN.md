# Build plan v2 for Claude Code

Wedding: **27 January 2027**. Code freeze **20 Jan**. Milestones and acceptance: [docs/18-roadmap-v2.md](docs/18-roadmap-v2.md). The previous plan (email delivery) is in [docs/archive/BUILD_PLAN_v1.md](docs/archive/BUILD_PLAN_v1.md).

How to use: do tasks in order. Paste the prompt into Claude Code in the repo. Claude Code reads `CLAUDE.md` automatically. Commit after each task when `pytest -q` passes. If a task is too big for one session, ask Claude Code to split it and do the parts in order.

---

## Phase 1: Wedding ready

### T0 Audit (target 1 Dec)
> Read CLAUDE.md, docs/11 to docs/18 and all code. Write docs/STATUS.md: a table of every feature in docs 13 and 14 with status (done, partial, missing) and the file it lives in, plus a list of bugs or risks you see. Do not change code. Then propose any change to the order of tasks T1 to T11 in BUILD_PLAN.md if something is already done.

**Done when**: STATUS.md exists and you agree with it.

### T1 Foundations (target 4 Dec)
> Implement the architecture rules in docs/11 section "Architecture rules" and the data model changes in "Data model changes":
> 1. Data folder per OS user (rule 7), overridable by SNAP_DATA_DIR. One subfolder per event for photos.
> 2. Two listeners in one process: guest app and admin app as separate FastAPI apps on two ports, both on 127.0.0.1 by default (SNAP_GUEST_HOST lets LAN mode bind the guest app to 0.0.0.0). Move every dashboard route to the admin app. Guest app must return 404 for all admin paths.
> 3. Replace photographer signup and login with one local organiser profile and an optional dashboard password.
> 4. SQLite WAL mode. Add Alembic with an initial migration from the current schema, and take a copy of the database before any migration runs.
> 5. Add events.public_id, events.status, branding fields from docs/12 "Branding", guests.email nullable, guests.last_seen_at, guests.email_opt_in, photos.seq, photos.source, photos.sha1, matches.seq, settings table.
> 6. Add `python -m app.run` that starts both servers and the worker, prints both URLs.
> Update tests for the new layout and add tests: admin paths 404 on the guest app; migration from an old database works.

**Done when**: `python -m app.run` serves both apps and `pytest -q` passes.

### T2 Face process pool and selfie checks (target 6 Dec)
> Move face detection and embedding into a ProcessPoolExecutor with max(1, cpu_count - 1) processes, each loading the dlib models once. Selfie jobs get priority over photo indexing (keep at least one process free for selfies, or use two queues). Workers only compute; the main process writes all results to SQLite. Keep the database as the photo queue so restarts lose nothing.
> Selfie checks per docs/14 "Matching rules": exactly one face, face at least SNAP_SELFIE_MIN_FACE px tall (default 120), blur score (variance of Laplacian on the face crop, computed with NumPy) above SNAP_SELFIE_MIN_SHARPNESS (start at 60, final value from T10). Return a reason code for each failure: no_face, many_faces, too_small, blurry.
> Set Pillow's max image pixels to 120 MP and mark bigger or broken files as failed with a reason. Add tests including kill and restart mid queue (no duplicate faces).

**Done when**: indexing uses several cores (check Activity Monitor) and a selfie returns in under 2 s while 200 photos index.

### T3 Design system (target 10 Dec)
> Build the design system in docs/12 exactly: tokens.css, app.css, self hosted fonts (Fraunces, Inter, Noto Sans Tamil as woff2 subsets from the official sources, with their OFL licence files), a Lucide SVG sprite with only the icons we use, Jinja macros for every component in the components table, the accent colour contrast function with unit tests, light and dark mode with a toggle. Add /styleguide on the admin app showing every component in every state. Write scripts/screenshots.py using Playwright that captures the styleguide and every page listed in docs/13 at 360 px and 1280 px, light and dark, into screenshots/ (gitignored). Remove the old style.css once nothing uses it. Vendor htmx into static/vendor with its licence.

**Done when**: the styleguide screenshots look clean and consistent to you. Show them to a friend with good taste.

### T4 Guest entry G1 to G4 (target 13 Dec)
> Build guest screens G1, G2, G3 and G4 from docs/13 and the selfie API from docs/14. Use the design system macros only. All strings from app/i18n/en.json (create ta.json with the same keys, English text for now, marked TODO). Selfie: file input with capture="user", preview, retake, resize in the browser to 1280 px JPEG 0.85, upload with fetch and a progress bar, every error state in G2 with its copy. Returning guest shortcut from localStorage. Save link sheet with WhatsApp, copy, and add to home screen steps for Android and iPhone. Test with Playwright at 360 px including each error code from T2.

**Done when**: on your phone over home Wi-Fi (LAN mode) you go from QR to "Finding you" smoothly, and each error shows the right message.

### T5 In app gallery G5 to G8 (target 20 Dec)
> Build docs/14 fully on the guest app: gallery shell reading the token from the URL fragment or localStorage, feed API with seq cursor and ETag 304, polling rules, signed image URLs (HMAC over photo id, variant, guest id, day), thumb 400 px and web 1600 px variants (generate for existing photos with a one off command), grid with batched lazy loading (24 at a time), "N new photos" pill, tabs by source, viewer G6 with swipe, download, Web Share and Not me with undo, Download all G7 streaming a ZIP_STORED zip with max 2 at once and a waiting message, settings G8 with reset link and delete my data, all empty and offline states from docs/13. If guest uploads (docs/09) exist, restyle them into G9; if not, skip for now. Tests: feed cursor, 304, signature tampering, hidden photos excluded, reset link kills old token, zip contents.

**Done when**: a photo you add on the laptop appears in your open phone gallery within 60 s without reloading, and the zip saves on Android and iPhone.

### T6 Organiser dashboard (target 24 Dec)
> Build organiser screens O2, O3 (with live guest preview), O4, O5, O6 and O8 from docs/13 using the design system and htmx for live parts (stats and progress refresh every 3 s). Photos: browser upload in batches with progress and folder selection, server side "Import from folder" (recursive, skip by sha1), and "Watch a folder" that imports new files every 10 s. Processing panel with rate and ETA using the formula in docs/16 B5. Share kit: A4 poster and A6 table cards with QR, title, subtitle, accent and logo, print ready, plus a WhatsApp message to copy. Guests list never shows emails. Tests for import dedupe and watch folder.

**Done when**: you create an event, brand it, import 500 photos from a folder and watch progress and ETA update.

### T7 Benchmarks (target 27 Dec)
> Write the bench/ scripts in docs/16: bench_engine.py (B1), bench_search.py (B2), bench_selfie.py (B3), load_guests.py (B4), bench_e2e.py (B5), soak.py (B6) and accuracy_eval.py (B7), plus tests/test_recovery.py (B9) and tests/test_privacy.py (B10). Each script has --help, prints a summary, writes CSV to bench/results/<machine>-<date>/, and records machine info (CPU, cores, RAM, OS). Add bench/README.md with how to run each one. Run B1 to B5, B9 and B10 on this machine against local data in bench/data/ (gitignored) and fill the R1 column of the capacity table in docs/16. Mark any pass line that fails and propose fixes.

**You**: put 2,000 or more photos in `bench/data/volume/` first.
**Done when**: the R1 column is filled with real numbers, and any failures have a fix task.

### T8 Internet access: tunnel, relay, LAN mode (target 3 Jan)
> Implement docs/15 "One click start" steps 2 to 8 and "How guests reach the laptop" modes A and B. Tunnel manager: start cloudflared for the guest port, parse the trycloudflare URL, health check through it, restart on failure, register with the relay. scripts/fetch_cloudflared.py downloads the right cloudflared release for this OS into bin/ (gitignored). Write the relay as a Cloudflare Worker in relay/ (plain JS or TypeScript, wrangler.toml, README with deploy steps for a free account) exactly per the relay spec table, including the localStorage token logic and the offline page styled with the same tokens. Keep the laptop awake while running (macOS caffeinate, Windows SetThreadExecutionState). LAN mode: setting in O9, shows a Wi-Fi QR and a LAN link. Dashboard header shows the link health dot. Tests for the relay with wrangler's local mode: bad signature, wrong target host, old timestamp, token never sent to the server.

**You**: create a free Cloudflare account and deploy the relay with `npx wrangler deploy` (follow relay/README.md).
**Done when**: from your phone on mobile data the QR opens the event; killing cloudflared brings it back within 60 s with the same QR; your saved gallery still opens after a restart.

### T9 Optional email (target 5 Jan, nice to have)
> Implement docs/14 "Email as an optional extra": SMTP settings in O9 with a Send test button and Gmail app password help text, per event toggle, guest opt in on G4 and G8, the three email types with plain text and HTML parts using the event branding, one click stop link, daily cap with a queue. No email is ever required.

**Done when**: a test email arrives in your inbox (not spam) with a working gallery link.

### T10 Family test and threshold (target 10 Jan)
> Run bench/accuracy_eval.py on bench/data/family (labels.csv as documented). Recommend the threshold, the minimum selfie face size and the sharpness cutoff, and set them as defaults. Write the results into the docs/16 capacity table (precision and recall row) with notes on the hard cases that failed.

**You**: collect 15+ relatives' selfies and 200+ labelled photos with their consent.
**Done when**: threshold chosen and written down with the numbers behind it.

### T11 Rehearsal and freeze (target 17 Jan)
> Run load_guests.py profiles M and Burst through the real tunnel against this laptop with the wedding event set up, and fix anything that fails the docs/16 pass lines. Generate the final poster and table cards. Write docs/RUNBOOK.md for the wedding day: start, checks, and what to do if the tunnel fails, the laptop restarts, the disk fills, or the venue has no internet (LAN mode steps). Tag v0.9-wedding.

**You**: B8 phone tests at a hall like the venue, print materials, brief the cousin at the help table.
**Done when**: pass lines met, runbook printed, code frozen on 20 Jan.

---

## Phase 2: Product beta (Feb to Mar 2027)
Prompts are short on purpose; refine them after the wedding.
- **T12 Packaging**: PyInstaller one folder builds for macOS arm64 and Windows x64 on GitHub Actions, bundling models, cloudflared and fonts, plus THIRD_PARTY_NOTICES.txt and an install guide with the unsigned app steps (docs/15).
- **T13 First run wizard**: O1 from docs/13.
- **T14 Updates**: docs/15 "Updates".
- **T15 System health and diagnostics**: O10 with redacted copy.
- **T16 Backup, export, import**: docs/15 "Backup and export".
- **T17 Tamil**: fill ta.json, native speaker check.
- **T18 Rerun T7** on R2 and R3, publish the minimum spec, add the in app capacity warning.
- **T19 Event PIN and liveness study**: docs/17 "Open risk".

## Phase 3: Launch (Apr to Jun 2027)
- **T20 Licence files and tiers** (docs/15 "Licensing").
- Landing page, signing decision, lawyer review (docs/17), optional cloud viewing design.
