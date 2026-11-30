# Status (T0 audit, 30 Nov 2026; updated after T1, T2, T3, T4)

## T4 (Guest entry G1-G4) -- done, 30 Nov 2026
All four screens live on one page (`app/templates/guest_form.html`), built from the
design system macros only, with a new JSON selfie API (`app/guest/app.py`):
`POST /api/e/<public_id>/selfie` takes the selfie file plus `consent`/`adult` form
fields -- no email field at all, per docs/11/14 ("email is an optional extra,
never required to get a gallery"). This replaced T1's old synchronous,
email-required, HTML-form-rendering endpoint entirely; a fresh `Guest` row (and
token) is created on every submission rather than looking one up by email, since
the per-event email-uniqueness rule is gone by design.

Copy is fully data-driven: `app/i18n/en.json` and `ta.json` (identical keys, `ta`
marked with a `_todo` placeholder for a native-speaker pass later, docs/17/T17) are
loaded server-side (`app/i18n_loader.py`) and embedded as `window.SNAPMATCH_I18N`
so the language toggle is instant client-side, no reload.

`app/static/js/guest-entry.js` (vanilla JS, no framework) handles: consent
checkbox gating of the CTA, the returning-guest shortcut (localStorage key
`snapmatch-guest-<public_id>`, skips straight to G1's "Welcome back" card with the
saved gallery link), file capture with `capture="user"`, preview/retake, in-browser
resize to 1280px JPEG quality 0.85 (`createImageBitmap` + canvas, falls back to the
original file on unsupported browsers), a fetch-based upload with the G3 "finding
you" state (10-second "still looking" escalation per docs/13), mapping every one of
T2's error reason codes (`no_face`, `many_faces`, `too_small`, `blurry`,
`rate_limit`, plus a generic fallback and a network-failure case) to its exact
i18n copy, and the G4 save-link bottom sheet (WhatsApp share link, copy-to-clipboard,
UA-sniffed add-to-home-screen steps for iOS vs Android, an optional "email me the
link" POST to the new `POST /api/g/<token>/email` endpoint when the event has
`delivery_email` on, and "Done" navigating to the real gallery).

**Verified live** two ways:
- `pytest -q`: `tests/test_guest_selfie_flow.py` rewritten for the new JSON
  contract (success path with no email collected, each rejection reason code, plus
  new tests for `event_closed` and missing consent) -- 43 tests pass total, no
  regressions elsewhere (admin dashboard's guest list, which now always sees
  `Guest.email is None` at creation time, is unaffected since it was already
  nullable since T1).
- `tests/test_guest_entry_playwright.py` (real `uvicorn` server, not `TestClient`,
  since this needs actual browser JS): drives the full G1->G2->G3->G4 flow and
  each G2 error state at 360px in headless Chromium, asserting the exact doc 13
  copy appears in `#selfieErrorBanner` for the no-face, many-faces, and too-small
  cases, that the consent checkboxes correctly gate the CTA, that a closed event
  shows its banner, and that a successful selfie reaches the G4 "Keep your gallery"
  sheet with a working WhatsApp link.

**Deliberately not done in T4** (T5's job): the gallery itself (G5-G9) is
unchanged from T1/v1 -- G4's "Done" and the returning-guest link both point at the
existing path-based `/g/<token>` route, not the fragment-token scheme from docs/14
(still an open item, tracked since T1). The speculative `/g-asset/{{
event.cover_photo }}` CSS path in `guest_form.html` has no backing route yet, but
is unreachable in practice today since no UI sets `cover_photo` (O3 branding is
T6's job) -- left as a forward-reference rather than built early, same pattern as
the rest of T4's deliberate scoping.

## T3 (Design system) -- done, 30 Nov 2026
Everything in docs/12 is built: `app/static/css/tokens.css` (colour, light/dark, type
scale, spacing/radius/shadow/motion, breakpoints) and `app/static/css/app.css` (every
component in the table). Fonts are self-hosted, Latin/Tamil-subset woff2 pulled from
Google Fonts' own per-script `@font-face` blocks (so no manual subsetting tool was
needed -- Google already serves each script as a separate file), each with its OFL.txt
next to it: Fraunces 500, Inter 400/500/600, Noto Sans Tamil 400/600. A 35-icon Lucide
sprite (`app/static/icons.svg`, ISC licence alongside) is **inlined into every page**
via `app/web.py::render()` rather than loaded as an external file -- Safari has a
known bug where cross-document `<use href="file.svg#id">` silently fails to render,
even same-origin, so every page gets the sprite's `<symbol>`s in its own DOM and
`<use href="#icon-name">` resolves locally everywhere. htmx 2.0.4 is vendored into
`app/static/vendor/` with its licence (not used by any route yet -- that starts with
O4's live stats in T6).

The accent colour contrast rule from docs/12 is `app/color.py::accent_tokens()`:
WCAG relative luminance and contrast ratio, on_accent is white or the theme's --text
(whichever contrasts more), and if neither clears 4.5:1 the accent's HSL lightness is
nudged in steps (darker in light mode, lighter in dark) until one does. 9 unit tests
(`tests/test_color.py`) include all 8 of docs/12's preset accents and a mid-grey case
that genuinely needs adjusting (not just ones that already pass).

Every component in the table has a Jinja macro (`app/templates/components/ui.html`:
button, text_field, checkbox, toggle, card, stat, progress, stepper, photo grid tile,
photo viewer shell, bottom sheet, toast, banner, empty state, skeleton, badge, tabs,
dropzone, qr card, table, status dot), plus small vanilla JS for the interactive ones
(`app/static/js/ui.js`: sheets, tabs, toasts) and the dark mode toggle
(`app/static/js/theme.js`: manual choice in localStorage overrides the OS preference
either way). `/styleguide` on the admin app (no auth required, so it is checkable
before even running setup) shows all of it.

**Verified live with Playwright** (`scripts/screenshots.py`, seeds its own temp
database and spins up both apps on random ports): 32 screenshots across the
styleguide and every route that currently exists for a docs/13 screen id, at 360px
and 1280px, light and dark, in `screenshots/` (gitignored) -- no horizontal overflow
anywhere, the styleguide itself looks clean and consistent in both themes, and fonts/
colours/spacing already apply everywhere via the global stylesheet swap even on pages
that still use v1's plain markup (expected -- those screens' own Jinja-macro rebuild
is T4/T5/T6's job, not T3's; the *.btn* class name happens to already match between
old markup and the new CSS, so buttons already look right, while text fields/tables/
checkboxes on unrebuilt pages still render as native browser widgets until their
screen's task restyles them with the macros).

No old `style.css` to remove -- this folder's v1 draft never had one (confirmed in
the T0 audit); `base.html` now links `tokens.css`/`app.css` directly.

## T2 (Face process pool and selfie checks) -- done, 30 Nov 2026
Face detection runs in two `ProcessPoolExecutor` pools (`app/pool.py`): one process
always reserved for selfies, the rest (`max(1, cpu_count - 1) - 1`, minimum 1) for
indexing -- on this 8-core Mac that's 1 + 6 = 7 worker processes. `app/matching.py`'s
`process_pending` submits every pending photo to the pool *before* reading any result,
so a backlog actually spreads across every indexing worker; the original code
(inherited from T1) submitted and blocked on photos one at a time, which would have
used only one core no matter how large the pool was -- fixed as part of this task,
not after.

Verified live: uploaded 200 photos, confirmed 7 `multiprocessing-fork` processes
running (`ps aux`) while indexing, and a selfie submitted mid-backlog (74 of 200 still
pending) returned in 0.32 s -- comfortably inside the "under 2 s while 200 photos
index" target. All 200 indexed with 0 failures.

Selfie checks per docs/14: exactly one face (reject otherwise, not "take the
largest" as T1/v1 did), minimum face height (`SNAP_SELFIE_MIN_FACE`, default 120px),
and a blur check (variance of Laplacian on the face crop only, pure NumPy, no
OpenCV/scipy -- `app/faces.py::blur_score`) against `SNAP_SELFIE_MIN_SHARPNESS`
(default 60). Each failure mode is distinguishable (`no_face`, `many_faces`,
`too_small`, `blurry`) and shows the exact doc 13 G2 copy. `Image.MAX_IMAGE_PIXELS`
is capped at 120 MP (`app/__init__.py`), with Pillow's warn-only behavior under 2x the
cap turned into a hard error too, so an oversized or corrupt file is always caught and
marked `failed` with a reason rather than risking a memory blowup.

**Real bug found and fixed by the required crash-recovery test**
(`tests/test_indexing_recovery.py`): the inherited `process_photo` always called
`db.commit()` at the end regardless of whether the `try` block raised, so if an error
happened *after* the Face rows were flushed (but the code path then threw later, e.g.
in matching), those already-flushed Face inserts still got committed alongside the
"failed" status -- a later retry of that "failed" photo would detect faces again and
add a *second*, duplicate set on top. Fixed by rolling back the failed attempt's own
flush before recording the failure, so a retry always starts from zero Face rows for
that photo. Caught before this ever shipped, exactly because T2 asked for a test like
this rather than trusting the design by inspection.

## T1 (Foundations) -- done, 30 Nov 2026
Two FastAPI apps (`app/guest/app.py`, `app/admin/app.py`), each with its own lifespan
and static mount; `python -m app.run` starts both plus the matching worker and prints
both URLs. Verified live: guest app on one port, admin on another, each 404s on the
other's routes (also covered by `tests/test_two_listeners.py`).

Photographer signup/login replaced by one `Organiser` row (`app/auth.py`,
`app/db.py`), with setup/login templates. SQLite WAL mode is on
(`app/db.py::_set_sqlite_wal`). Data dir defaults to the OS-specific location
(`app/config.py::_default_data_dir`), overridable by `SNAP_DATA_DIR`.

Data model changes from docs/11 are in, via two Alembic migrations
(`migrations/versions/`): a baseline matching the old v1 draft schema, then the actual
v2 changes (organiser table, `events.code` -> `events.public_id`, event status and
branding/delivery fields, nullable `guests.email` with the per-event unique rule
dropped, `last_seen_at`/`email_opt_in`, `photos.seq`/`source`/`sha1`, `matches.seq`,
a `settings` table). Tested against a database seeded with real old-schema rows
(`tests/test_migrations.py`): the organiser is created from the first photographer,
`code` becomes `public_id` with its value intact, and the `photographers` table is
gone afterward.

Both privacy issues flagged in the T0 audit are fixed now rather than carried
forward: the dashboard's guest table shows "email given: yes/no" instead of the
address (`app/templates/event.html`), and `Guest.email` is schema-nullable (the
guest form itself still asks for it today -- the full optional-email flow on
G4/G8 is T4/T9's job, not T1's).

**Deliberately not done in T1** (later tasks, not regressions -- T2 has since done
the selfie-checks/process-pool ones and T3 the design system): guest token still
lives in the URL path, not the fragment (T4/T5); i18n (en.json/ta.json) is still
inline Tamil in templates, not wired to the design system's `--font-tamil`/language
toggle pattern yet (T4); image sizes are still 2048/480 not 1600/400 (T5); no relay,
tunnel manager, or packaging (T8/T12+); no benchmarks (T7); htmx is vendored but not
used by any route yet (starts in T6).

---

# Status (T0 audit, 30 Nov 2026)

`app/` here is the **original v1 draft** copied in before any build work — the same
untested scaffold described in `docs/archive/BUILD_PLAN_v1.md`, not the built and
tested MVP that now lives one directory up (`../app/`, 26+ passing tests, deployed
behind a Cloudflare tunnel with a GitHub Pages stable link). None of this v2
architecture (two listeners, process pool, relay, polling gallery, design system,
i18n, packaging) exists yet. Below is every feature in docs 13 and 14, with status
against what's actually in this folder today.

Legend: **missing** = nothing here; **partial** = the idea exists in v1 form but not
built to the v2 spec; **done** = matches the v2 spec as written.

## Guest flow (doc 13)

| Screen | Status | Notes / file |
|--------|--------|--------------|
| G1 Welcome | partial | `app/templates/guest_form.html` exists but is v1's plain form: no cover photo/accent/branding, no language toggle component (v1's `guest_form.html` had an inline Tamil toggle in the MVP, not here), no "returning guest" skip, no event-closed/not-found/offline states as specced |
| G2 Selfie | partial | v1 takes the **largest** face and silently accepts it; v2 requires **reject on multiple faces**, min face height, blur check, and the four specific error copy strings — none of that logic exists |
| G3 Finding you | missing | No progress UI; v1 just redirects to a "check your email" page after a synchronous match |
| G4 Save your link | missing | No bottom sheet, no WhatsApp/copy/add-to-home-screen, no fragment-token scheme |
| G5 Gallery | partial | `app/templates/gallery.html` (v1) shows matched photos, but: no tabs by source, no live polling/feed cursor, no "N new photos" pill, no processing-backlog banner, no offline banner, token is a path param not a URL fragment |
| G6 Photo viewer | missing | v1 has no full-screen viewer at all (plain `<img>` links) |
| G7 Download all | partial | v1 has a simple zip download route, no size-choice sheet, no streaming-with-progress, no iPhone Files-app note |
| G8 Settings and privacy | partial | v1 has "Delete my data"; no "Reset my link", no Not-me restore list, no email opt-in toggle |
| G9 Add your photos | missing | doc 09 guest uploads were never built here (they exist in the MVP one directory up, not in this copy) |
| Relay pages | missing | No relay exists yet in this repo |

## Organiser flow (doc 13)

| Screen | Status | Notes / file |
|--------|--------|--------------|
| O1 First run | missing | v1 uses email+password signup (`app/main.py` `/signup`), not a local organiser profile |
| O2 Events home | partial | `app/templates/dashboard.html` lists events with basic counts; no status badges, no link health dot, no CPU/queue meter |
| O3 Create/edit event | missing | v1's create-event form is name + date only; no branding, no accent picker, no live preview, no matching-strictness slider UI (the column exists on Event, no UI) |
| O4 Event dashboard | partial | `app/templates/event.html` has a QR, stats, and an upload form; no processing rate/ETA, no activity feed, no draft/live/closed states |
| O5 Photos | partial | Browser upload exists (batched, with progress — this detail actually matches v1's build, see note below); no folder import, no watch-folder, no filters/bulk actions |
| O6 Guests | partial | A guest table exists but **shows raw emails** — v2 requires never showing the address, only "email given: yes/no" |
| O7 Guest photos | missing | Depends on G9/doc 09, not built here |
| O8 Share kit | partial | `app/templates/poster.html` has an A4 poster only; no A6 table cards, no WhatsApp message text |
| O9 Settings | missing | No SMTP settings UI, no network mode toggle, no storage/backup UI |
| O10 System health | missing | Nothing |

## Guest delivery (doc 14)

| Feature | Status | Notes |
|---------|--------|-------|
| Selfie API returns `{token, matches_count}` | partial | v1's `/e/<code>` POST does the match synchronously and sends an **email** instead of returning JSON for an in-app gallery |
| Token in URL fragment | missing | v1 puts the token in the path (`/g/<token>`), visible to any relay/proxy — the opposite of the v2 privacy rule |
| Feed API with `seq` cursor + ETag 304 | missing | No `seq` column on Photo/Match, no feed endpoint |
| Signed image URLs (HMAC, per guest, per day) | missing | v1's photo routes check Match ownership in the database per request — functionally similar access control, but no signed-URL scheme, no `Cache-Control`/`Referrer-Policy` headers |
| Live polling | missing | No JS polling; v1 is pure page reloads |
| Image sizes (thumb 400 / web 1600 / original) | partial | v1 has `thumb`/`web`/`original` but web is 2048px not 1600, and thumb is 480px not 400 — close but not to spec |
| Zip downloads (streamed, size choice) | partial | v1 streams a ZIP_STORED zip already (one size at a time, no "max 2 building at once" limit, no size choice) |
| Email as optional extra | partial | v1's email is **mandatory** (the only delivery mechanism), not an opt-in extra alongside in-app delivery; no daily-cap-and-queue UI, no "stop emails" link (daily cap counter and retry/backoff **do** exist in the MVP one directory up, not here) |
| Matching rules: reject multi-face, min size, blur | missing | v1 takes the largest face unconditionally, no size/blur checks |
| Guest matched against all faces at once; new photos matched against all guests | done | This part of v1's `matching.py` already does this (`match_guest`/`match_photo`), and the logic is sound — likely portable with light changes |

## Architecture rules (doc 11) vs what exists

| Rule | Status |
|------|--------|
| Two listeners (guest/admin split) | missing — one FastAPI app, one port |
| Face work in a process pool | missing — synchronous in the request handler (selfie) or a single background thread (indexing) |
| Database as queue | partial — `Photo.status` pending/done/failed already works this way in v1; portable |
| SQLite WAL mode | missing in this copy (the MVP one directory up already does this; easy to port) |
| Vendored guest-facing assets (offline-capable) | missing — no static assets beyond v1's plain CSS, nothing vendored |
| No Node build step, htmx for dashboard | missing — no htmx, no JS modules beyond v1's small inline scripts |
| Data folder per OS user | missing — `SNAP_DATA_DIR` defaults to a path under the repo, not the OS user data dir |

## Bugs / risks seen in this code specifically (not design feedback, just reading it)

1. **Guest token in the URL path, not the fragment** (`/g/<token>`) is a real privacy regression relative to the v2 plan's own stated reason for fragments (doc 14: "the relay only ever sees the event id, never a guest's key"). If T8's relay is built against this code unchanged, tokens would leak into relay request logs — the opposite of the documented guarantee. This has to be fixed as part of T1/T4, not bolted on later.
2. **Guest emails are shown in plaintext in the organiser's guest list** (`app/templates/event.html` equivalent in this draft) — doc 17 rule 7 explicitly forbids this. Needs fixing when O6 is rebuilt.
3. **Guest signup requires an email today**; v2 makes email nullable and optional. The unique constraint is currently `(event_id, email)` — dropping the requirement needs a schema and uniqueness-rule change (already flagged in doc 11's data model table).
4. **Selfie takes the "largest face"** silently when more than one face is found. v2 deliberately reverses this ("reject rather than guess") — this is a one-line-looking change in `faces.py`/`main.py` that is actually a behavior change guests will notice, worth calling out explicitly in T2's tests.
5. **No benchmarking, no measured capacity** — every number in doc 16 is "TBD". T7 can't be skipped or estimated from vibes; nothing here has been load tested at all.
6. **No WAL mode / single connection discipline** has not been set up in this copy, so the same "database is locked" class of bug that was found and fixed in the MVP (two sessions racing on a write) could easily be reintroduced here if ported code isn't carried over carefully. Worth deliberately checking for this during T1/T2, not just hoping it doesn't recur.
7. **No tests at all exist in this folder** (`tests/` doesn't exist). Everything in the "done" row above is "done" only in the sense that the code runs; none of it has regression coverage here.

## Proposed change to task order

None. T1 (Foundations) is correctly next — nothing downstream can start until the
two-listener split, data model changes, and Alembic migration exist. No task in
T1–T11 is already satisfied by what's in this folder.

One sequencing note: since token-in-fragment (risk 1) and no-raw-emails (risk 2) are
both *privacy* regressions relative to v1's own doc 04 rules as well as v2's, it's
worth fixing the data model (`email` nullable, drop the display of it) in T1 itself
rather than carrying it through T1–T3 and fixing it later in T6.
