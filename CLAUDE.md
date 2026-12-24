# CLAUDE.md

## What this is
SnapMatch: a desktop app an organiser runs on their own laptop for an event. Guests scan a QR, take a selfie, and **see every photo they appear in right there in the web app**, with new photos arriving live. Email is an optional extra. Guests can also add their own photos, which reach the people in them.

**Current goal**: wedding ready for Vijay's sister's wedding on 27 January 2027 (code freeze 20 Jan), running from source on Vijay's Mac. Then a packaged product for other organisers.

Read first: `docs/11-product-v2.md` (architecture), `docs/13-screens.md`, `docs/14-guest-delivery.md`, `docs/16-performance-test-plan.md`. Task list: `BUILD_PLAN.md`. Docs 11 to 19 win over docs 01 to 10 where they conflict.

## Hard rules
1. **Zero cost.** No paid services, APIs or tiers. Allowed free: dlib, SQLite, local disk, Cloudflare quick tunnel, Cloudflare Workers free plan (relay and the edge: Worker, Durable Objects, static assets), GitHub and GitHub Actions free, the organiser's own SMTP. Ask Vijay before adding any external service.
2. **Face models**: dlib only, `shape_predictor_5_face_landmarks.dat` and `dlib_face_recognition_resnet_model_v1.dat`. No InsightFace pretrained models (non commercial licence), no 68 point dlib model.
3. **Privacy**: never write a selfie image to disk, temp files, logs or crash reports on the laptop. On the edge (docs/20-edge.md) a selfie waits in private storage until the laptop confirms it, always deleted within 24 h; matched photos are kept there as thumb and 1600 px copies only, never originals. No Cloudflare token or shared secret ever goes in the app; the laptop signs with its own Ed25519 key. Store only the face vector. Never log emails, tokens or vectors. Guest tokens travel in the URL fragment or the `X-Guest-Token` header, never in a path or query string seen by the relay. "Delete my data" and "Reset my link" always work. Deleting an event's data needs the organiser's confirmation (`python -m app.tools.purge`); nothing deletes on its own. Strip GPS and EXIF from guest uploads and from generated variants.
4. Guests only see photos they matched, uploaded, or (shared album mode) approved guest photos. Image URLs are signed and checked on every request.
5. **Two listeners**: guest app and admin app on separate ports. Admin is bound to 127.0.0.1 and is never tunnelled. No admin route may exist on the guest app.
6. One app process plus a face process pool. SQLite in WAL mode; only the main process writes. The database is the job queue. No Redis, Celery, or Docker requirement.
7. **No Node build step and no JS framework.** Jinja templates, the CSS tokens and component macros from docs/12, small vanilla JS modules, vendored htmx. Every asset (fonts, icons, JS) is vendored so LAN mode works offline. (The relay in `relay/` is the only JS project, deployed with wrangler.)
8. **UI quality**: use only design system components. Every screen has its loading, empty and error states from docs/13. Check at 360 px and 1280 px, light and dark, with `scripts/screenshots.py`.
9. Copy is plain, short English from `app/i18n/*.json`. Mobile first: guests use cheap phones on weak 4G.

## Stack
Python 3.11+, FastAPI (two apps), Jinja2, SQLAlchemy 2 on SQLite (WAL) with Alembic, Pillow, NumPy, `dlib-bin`, `qrcode`, htmx (vendored), cloudflared binary (fetched by script), Cloudflare Worker for the relay (`relay/`). Tests: pytest, Playwright for screenshots.

## Layout (target; see docs/STATUS.md for what exists)
```
app/run.py         starts guest app, admin app, face pool, tunnel manager
app/guest/         guest routes and API (docs/14)
app/admin/         organiser routes (docs/13 O screens)
app/faces.py       FaceEngine (dlib), vector helpers
app/pool.py        face process pool, selfie priority
app/matching.py    matching, queue loop, purge
app/tunnel.py      cloudflared manager, relay registration
app/lanserver.py   second guest listener on the Wi-Fi address, only in LAN mode
app/storage.py     photo files per event: original, web (1600), thumb (400)
app/i18n/          en.json, ta.json
app/templates/     pages and components/ macros
app/static/        css/tokens.css, css/app.css, fonts/, icons.svg, js/, vendor/
relay/             Cloudflare Worker
bench/             benchmarks from docs/16 (data/ and results/ gitignored)
scripts/           fetch_models.py, fetch_cloudflared.py, screenshots.py (every screen, made-up data)
tests/
docs/
```

## Commands
```
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/fetch_models.py
python scripts/fetch_cloudflared.py
python -m app.run                                      # prints guest and admin URLs
pytest -q
```

## Matching facts (measured 27 Nov 2026 with dlib 20.0.1, Linux container, small sample)
- About 0.1 to 1 s per photo on one CPU core at 2,000 px max side, upsample 1.
- Same person distance about 0.06 to 0.38; different people 0.71 to 1.01. Default threshold 0.55, per event range 0.35 to 0.70. Final values come from docs/16 B7.

## Known platform limits (Cloudflare docs, checked 30 Nov 2026)
Quick tunnels: hostname changes each start, 200 in flight requests then 429, no Server Sent Events, no uptime guarantee. So: polling for live updates, batched image loading, relay for a stable QR.

## Working style
- Small commits; run `pytest -q` before each commit.
- Measure, do not guess: performance claims go in docs/16 with the machine and date.
- Mark guesses as assumptions in docs. Do not invent facts or prices.

## Guest path on the edge (docs/20-edge.md, progress in docs/EDGE_PROGRESS.md)
`SNAP_GUEST_PATH=edge` plus `SNAP_EDGE_URL`: guests use an always-on Cloudflare edge (static
page + Worker in `relay/src/edge`, config `relay/wrangler.edge.toml`); the laptop connects out
(`app/edge.py`, HTTPS polling plus a WebSocket doorbell). Promise, in these words only:
"The page always opens while the guest has internet and Cloudflare is up. Photos already
matched always open until the event expires. NEW matches need the laptop awake and online.
If it is not, the selfie waits safely and is matched when it returns." Free plan limits
(checked 24 Dec 2026): Workers 100k requests/day, DO 100k requests/day, reset 00:00 UTC.
Check the event: `python -m app.tools.check_event`. Load tests only on staging, never on an
event day: `bench/load_edge.py`.
