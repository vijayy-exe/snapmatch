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
app/db.py         models: Photographer, Event, Photo, Face, Guest, Match
app/faces.py      FaceEngine (dlib), vector helpers
app/storage.py    photo files: data/photos/<event>/<key>/{original,web,thumb}.jpg
app/mailer.py     SMTP, or .eml files in data/outbox when SNAP_SMTP_HOST is empty
app/matching.py   match guest<->photos, worker loop, notifications, purge
app/main.py       routes: /signup /login /dashboard/... /e/<code> (guest form) /g/<token> (gallery)
app/templates/    Jinja pages
app/static/       style.css, upload.js
scripts/          fetch_models.py and helper scripts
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
Tasks 1-4 from BUILD_PLAN are done and `pytest -q` passes (16 tests): the app runs
end to end (signup → event → upload → match → guest selfie → email → gallery),
`scripts/fetch_models.py`, `app/static/style.css`, `app/static/upload.js` exist,
`SNAP_ALLOW_SIGNUP` and `.env` autoloading work, there's a CLI (`python -m app.cli
import-folder|process|stats|test-email|backup`), and Gmail sending has retries plus
a `SNAP_MAIL_DAILY_CAP` counter. Part of task 9 is done too: selfie detection runs in
a thread pool capped to the CPU count so one selfie no longer blocks every other
request, and `scripts/load_test.py` exists — a run of 50 guests in 2 minutes passed
except for the **existing per-IP rate limit** (`rate_limit(request, "guest", 8,
3600)` in `app/main.py`), which also blocks real guests sharing one venue WiFi IP;
worth revisiting before the wedding. Not started: tasks 5, 6, 7, 10, and the rest of 9.

## Matching facts (measured 27 Nov 2026 with dlib 20.0.1)
- About 0.1 to 1 s per photo on one CPU core at 2000px max side, upsample 1.
- Same person distance about 0.06 to 0.38 on test photos; different people 0.71 to 1.01. Default threshold 0.55, per event range 0.35 to 0.70.

## Working style
- Small commits, run `pytest -q` before each commit.
- Mark guesses as assumptions in docs. Do not invent facts or prices.
