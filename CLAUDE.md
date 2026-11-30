# CLAUDE.md

## What this is
SnapMatch: guests at a wedding scan a QR, take a selfie, enter an email, and get a private gallery link with every photo they appear in. The photographer (or Vijay) uploads the photos to a dashboard. Guests can also upload their own photos, which are reshared to the people in them.

**Current goal**: working for Vijay's sister's wedding on 27 January 2027 (code freeze 20 Jan), one event, **zero cost**. Product docs are in `docs/`; the wedding setup is `docs/10-wedding-plan.md`; the task list is `BUILD_PLAN.md`.

## Hard rules
1. **Zero cost.** No paid services, paid APIs, or paid tiers. Free: dlib, SQLite, local disk, Gmail SMTP, Cloudflare quick tunnel, Oracle Always Free, DuckDNS, GitHub Pages. Ask Vijay before adding any external service.
2. **Face models**: use dlib only, with `shape_predictor_5_face_landmarks.dat` and `dlib_face_recognition_resnet_model_v1.dat`. Do **not** use InsightFace pretrained models (non commercial research licence) or the 68 point dlib model (trained on non commercial data).
3. **Privacy**: never write a guest selfie image to disk or logs. Store only the face vector. Never log emails, tokens or vectors. Every guest has a working "Delete my data". Retention purge must keep working. Strip GPS/EXIF from guest uploaded photos.
4. Guests only ever see photos that matched them (or that they uploaded). Photographer routes always check ownership.
5. Keep it one Python process. No Redis, Celery, Docker requirement, or JS framework for the wedding version.
6. UI and email text: plain, short English. No jargon. Mobile first: guests use phones on mobile data.

## Stack
Python 3.11+, FastAPI, Jinja2 templates, SQLAlchemy 2 on SQLite, Pillow, NumPy, `dlib-bin` (prebuilt wheels, no compiling), `qrcode`. Background work runs in a thread inside the app (`app/matching.py`), using photos with status `pending` as the queue.

## Layout
```
app/config.py     settings from SNAP_* env vars
app/db.py         models: Photographer, Event, Photo, Face, Guest, Match, Report, MailCounter
app/faces.py      FaceEngine (dlib), vector helpers
app/storage.py    photo files: data/photos/<event>/<key>/{original,web,thumb}.jpg; dhash for dedupe
app/mailer.py     SMTP (with retries + daily cap), or .eml files in data/outbox when SNAP_SMTP_HOST is empty
app/matching.py   match guest<->photos, worker loop, notifications, purge, event_stats
app/cli.py        import-folder, process, stats, test-email, backup
app/main.py       routes: /signup /login /dashboard/... /e/<code> (guest form) /g/<token> (gallery, uploads, report)
app/templates/    Jinja pages
app/static/       style.css, upload.js, gallery.js
scripts/          fetch_models.py, load_test.py, tune_threshold.py
deploy/           Oracle Always Free deploy guide + systemd/Caddy/backup/DuckDNS files
tests/            pytest
docs/             product docs (read 10-wedding-plan.md first)
```

## Commands
```
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/fetch_models.py                         # puts the two .dat files in models/
uvicorn app.main:app --reload                          # http://localhost:8000
pytest -q
```

## Status of the code
Tasks 1, 2, 3, 4, 5, 6, 8 (Oracle), 9 and 10 from BUILD_PLAN are done and `pytest -q`
passes (39 tests). The app runs end to end (signup → event → upload → match → guest
selfie → email → gallery), including HEIC uploads, mobile selfie resize, a full
screen gallery viewer with Share, a Tamil guest-form toggle, and guest uploads
(approval queue, shared album, duplicate detection, report/hide/block, "My uploads").
There's a CLI (`python -m app.cli import-folder|process|stats|test-email|backup`),
Gmail sending with retries and a `SNAP_MAIL_DAILY_CAP` counter, selfie detection in a
CPU-capped thread pool, `scripts/load_test.py`, `scripts/tune_threshold.py`, and the
Oracle Always Free deploy guide in `deploy/`.
Task 7's script is written and tested with fixture photos, but still needs Vijay's
own family photos and threshold choice (`docs/10-wedding-plan.md` task 7). Task 8
Choice B (laptop + tunnel) is also done now, as a fallback to Choice A/Oracle if ARM
capacity is not available: `deploy/laptop.md`, `scripts/run_laptop_tunnel.py`,
`deploy/gh-pages-redirect/index.html`, and `SNAP_LINK_STYLE=redirect`. Not done: 10's
physical printing/placement (needs a real printer and venue).
**Live-testing fixes (30 Nov, found via real use, not just pytest)**: fixed a real
"database is locked" 500 on guest signup once Gmail SMTP is actually enabled (two
sessions racing to write `mail_counters` mid-transaction — see `mailer._check_and_record_send`,
now shares the caller's session). Added: a preview of chosen photos before the
photographer clicks Upload (`upload.js`/`uploadPreview`); a same-event guest-signup
guard so one face cannot register under two different emails (`app/main.py`
`guest_submit`, checked against `event.match_threshold`); a 0-100 confidence badge
on each gallery photo (`match_confidence` in `app/main.py`, `distance` scaled against
the event's threshold — 100% at distance 0, 0% right at the cutoff).

**Guest rate limit**: `SNAP_GUEST_RATE_LIMIT` (default 40/hour per IP) replaces an
earlier hardcoded 8 — tune it based on whether guests are expected on their own
mobile data or on shared venue WiFi (one shared IP). In the Oracle deploy, uvicorn
runs with `--proxy-headers` so this is actually per-guest-IP behind Caddy, not one
shared bucket for the whole event (Caddy's reverse-proxy IP would otherwise look
like a single guest to the app).

## Matching facts (measured 27 Nov 2026 with dlib 20.0.1)
- About 0.1 to 1 s per photo on one CPU core at 2000px max side, upsample 1.
- Same person distance about 0.06 to 0.38 on test photos; different people 0.71 to 1.01. Default threshold 0.55, per event range 0.35 to 0.70.

## Working style
- Small commits, run `pytest -q` before each commit.
- Mark guesses as assumptions in docs. Do not invent facts or prices.
