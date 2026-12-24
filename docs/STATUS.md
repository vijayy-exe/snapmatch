# Status (T0 audit, 30 Nov 2026; updated after T1, T2, T3, T4, T5, T6, T7, T8, T9, T10/T11, T8 relay deploy, phase 1 upgrade part 1)

## Made dependable for real events -- 24 Dec 2026 (overnight, branch `upgrade/wedding-ready`)

Running on Vijay's Mac from a fixed copy (`~/SnapMatchLive/current`, `scripts/live/deploy.sh`)
under launchd: job `app` (guest + organiser apps) and job `tunnels` (two quick tunnels, main
and a warm spare, both known to the relay). One command: `scripts/live/status.sh`
(`start.sh`, `stop.sh`, `backup.sh`). Runbook: `docs/RUNBOOK.md`. Live log of the work and
every measurement: `docs/READY_PROGRESS.md`; evidence in `evidence/` (not in git).

Measured: app killed, guests back in 6-11 s (5 runs); main tunnel killed, guests on the spare
in 9-11 s (5 runs); both tunnels killed, 62 s; 100 guests through a real tunnel, 0 errors,
p95 305 ms; 200 guests, 0 errors, p95 206 ms; outside checks from India, Singapore and Germany
20/20 (three times). 3-hour soak 04:37-07:37: live public check 167/168 (the miss
was the planned Wi-Fi-off test), open files and memory flat, 0 restarts. Test copy beside it
had 2 of 16 rounds with 17-22% client timeouts, cause not proven. Automatic deletion of expired events is off; deletion is by hand only.
Fixed on the way: relay offline page never retried on older iPhones, no restart backoff
reset, open-file leak in the tunnels process, launchd's 256 open-file limit, public API
docs, cache headers, iPhone HEIC photos unreadable, colour fallbacks for older phones,
per-address selfie limit too low for one venue Wi-Fi.
Not proven: IPv6 (this Mac has none), real phones on real mobile networks
(`docs/22-real-phone-checklist.md`), matching accuracy on family photos (T10), Tamil
wording (`docs/21-tamil-text-check.md`).


## Wedding-ready upgrade: reliability, guest photos, full redesign -- 23 Dec 2026

Branch `upgrade/wedding-ready`. The code before it is tagged `before-upgrade-2026-12-23`.

**First start after this change** backs up the database next to itself and then updates it
(guest uploads, migration `e2b7a90c41d3`). Tried on a copy of the real one: 4 events, 7 guests
and 923 photos came through.

Added
- Guests can add photos (G9, O7): off per event by default, approved one by one or in bulk,
  location and camera data removed, 50 per guest, removable by the guest.
- "This Wi-Fi only" really listens on the Wi-Fi (`app/lanserver.py`). Before, the mode showed
  a code that no phone could open, because the guest app only listened on 127.0.0.1.
- Folder import runs in the background with progress. Large photo lists are paged.
- Zip downloads are streamed with real sizes shown first.
- Replace every gallery link at once (docs/17). Privacy contact and dashboard password can be
  changed in Settings. A checklist on the event page for the days before.
- `bench/label_photos.py`: tick who is in each photo, for `bench/rules_eval.py`. That script
  already does what docs/19 asks of the accuracy test, so `accuracy_eval.py` was left alone.

Redesigned: every guest and organiser screen, poster, table cards, setup, start-up page and
the relay's pages. All text is in `app/i18n/`. `scripts/screenshots.py` captures every screen;
`tests/visual/` checks each for errors, outside requests, sideways scroll and small buttons.

Found on the way: the relay's "offline" page never tried again by itself when the laptop was
down, because its script was added with innerHTML. Fixed in `relay/src/worker.js`, **not
deployed**: the live relay still has the old page. The relay's own tests (`npm test` in
`relay/`) were not run, vitest is not installed here. The page was checked in a browser.

"Online" was too early (found 23 Dec 2026, live): the dashboard said Online as soon as
cloudflared was connected, but the new address only began to answer 3 min 50 s after the
start (one timed run on Vijay's Mac, ACT fibre; an earlier run took between 2 and 4
minutes). `tunnel.answers_in_public` now has to succeed first.

Still needs people
- T10 and T27: the family accuracy test. All thresholds are still defaults, not measured ones.
- T11: rehearsal at the venue, with real phones, including once in Wi-Fi mode.
- T17: a native Tamil reader. Most Tamil text is new and machine written.

## T19 Event PIN -- half of the two docs/17 mitigations -- 11 Dec 2026

docs/17 "Open risk: someone uses another person's photo" lists **two** Phase 2
mitigations. Only the first is done:

- **Done: event PIN.** Opt-in per event (`Event.pin_enabled`/`guest_pin`,
  migration `cdb7c88d0e10`, default off -- same style as `tamil_enabled`).
  Turning it on in O3 "Guests" auto-generates a plain 4-digit code
  (`generate_guest_pin()`); a "Generate new PIN" button on the event edit
  page replaces it without touching guests who already joined. Guests see a
  PIN field on G1 only when enabled (`guest_form.html`, gated client-side in
  `guest-entry.js` the same way consent/adult already are), checked
  server-side in `api_selfie` against `event.guest_pin`, rate-limited
  **separately** from the selfie-submission limit (10 attempts / 10 min; a
  mistyped PIN shouldn't burn a selfie attempt, and a PIN guess shouldn't get
  a free one either -- plain 4-digit arithmetic makes a hard cap necessary,
  not just polite). Printed **only on table cards** (`cards.html`), never the
  poster (`poster.html` deliberately has no PIN at all) -- the whole point
  being that someone who only ever saw the QR on social media never sees the
  PIN either. `app/export_import.py`'s manifest carries both fields now
  (`.get()` defaults so older exports without them still import fine).

- **Not done: liveness.** docs/17's own text flags this one itself --
  "**[needs design and its own accuracy test]**" -- a short front-camera
  video with a head turn, checked on the laptop. Left alone deliberately:
  there is no accuracy-test harness or real recorded test videos to validate
  any implementation against here (the same class of gap as T10's threshold
  tuning and T18's R2/R3 benchmarks -- both already blocked on data this
  environment doesn't have), and shipping an unvalidated anti-spoofing check
  risks doing the opposite of its job: blocking real guests, or not actually
  stopping a static-photo attack, with no way to tell which from here. Needs
  Vijay's own design call (what "a head turn" means precisely, what signal
  proves it) plus real test footage before it can be built honestly.

**Live-verified**: a real Playwright test
(`test_g1_pin_gates_the_start_button_and_wrong_pin_shows_right_copy`) in a
real browser -- the start button stays disabled until 4 digits are typed,
and a wrong PIN shows the right error copy after a real round trip through
`/api/e/<id>/selfie`. `pytest -q`: 221 passed, 4 skipped
(`tests/test_event_pin.py` 11 new).

## T14 Updates -- 10 Dec 2026

docs/15 "Updates", all four bullets:

- **`app/updates.py`**: a background `UpdateChecker` thread (same shape as
  `app/tunnel.py`'s `TunnelManager` -- a stoppable loop) checks once on
  start and every 24h, fetching `settings.update_feed_url` (new,
  `SNAP_UPDATE_FEED_URL`, **empty by default**) and caching the result in
  the `settings` table. The dashboard route only ever reads that cache
  (`updates.update_status(db)`) -- a slow or offline feed can never slow
  down a page load, matching the existing `link_health`/system-health
  convention of never doing live network I/O inside a page render.
- **No feed is configured by default**: there is no public releases repo
  publishing `{version, url, notes, min_supported}` yet (BUILD_PLAN's T11
  `v0.9-wedding` tag hasn't happened, and `app/version.py`'s
  `CURRENT_VERSION` starts at a `0.1.0-dev` placeholder for the same
  reason) -- so today this checks nothing and shows nothing. CLAUDE.md rule
  1 (zero cost, ask before adding an external service) stays satisfied
  until Vijay points `SNAP_UPDATE_FEED_URL` at something real.
- **Dashboard banner + header badge**: shown only when the cached feed's
  version is actually newer than `CURRENT_VERSION`, and hidden while any
  event is Live (restarting the app to update would drop guests
  mid-event) -- both per docs/15 exactly.
- **Never automatic**: the banner is a "Download" link to the feed's own
  `url`; nothing in this app downloads or installs anything on its own.
- **"Keep the last 3 database backups made before migrations"**:
  `app/migrate.py` `backup_database()` created a new timestamped `.bak`
  file on every call but never pruned old ones -- now prunes down to
  `BACKUPS_TO_KEEP = 3` per `reason` right after each new backup.

**Live-verified**: a real `python -m app.run` against a real local HTTP
server serving a fake feed (`SNAP_UPDATE_FEED_URL` pointed at it) -- the
background checker fetched it on start, and the dashboard showed the real
"Update available: version 9.9.9" banner with its notes, through a real
cookie-based session, not `TestClient`.

`pytest -q`: 209 passed, 4 skipped (`tests/test_updates.py` 13 new,
`tests/test_migrate.py` 1 new).

## T17 Tamil -- 10 Dec 2026

`app/i18n/ta.json` had 90+ keys, every one still the English placeholder
text (`_todo: "Machine/placeholder only -- every value below is still
English"`). All filled in with real Tamil now -- plain, short register to
match the English (CLAUDE.md "UI and email text: plain, short English. No
jargon."), common loanwords kept as-is where that's how people actually say
them (செல்ஃபி for "selfie"), brand names (WhatsApp, iPhone, Android, Chrome,
Safari) left untranslated on purpose.

**Honest limit, same as BUILD_PLAN T17 always said**: this is a translation
pass by Claude, not a native Tamil speaker -- `ta.json`'s own `_todo` note
now says so explicitly and still asks for a native-speaker review before
the wedding, especially the two longest sentences
(`g1_privacy_notice`, `g8_delete_body`) where register matters most.

**New tests** (`tests/test_i18n.py`): `en.json`/`ta.json` key sets match
exactly, and every `{placeholder}` in an English string has a matching one
in its Tamil counterpart -- the kind of typo that's easy to make by hand and
would otherwise only surface live, mid-translation, as a literal `{count}`
on a guest's phone. Also added a real-browser Playwright test (the language
toggle needs client-side JS -- `tests/test_guest_entry_playwright.py`
`test_g1_tamil_toggle_renders_real_tamil_text`) clicking the தமிழ் toggle and
checking real Tamil text actually renders, catching anything only visible
once the JSON reaches the page (mis-escaped quotes, the toggle not wired up).

**Also found and fixed while in here**: docs/13 O8 says the share kit's
poster and table cards get "an invite line in English and Tamil," but
`poster.html`/`cards.html` were English-only with no Tamil branch at all.
Added a short Tamil line to both, shown only when `event.tamil_enabled`.

`pytest -q`: 195 passed, 4 skipped.

## T16 Backup, export, import -- 10 Dec 2026

docs/15 "Backup and export" has three bullets; all three now exist:

- **"Back up now"**: `app/backup.py` `backup_zip_stream()`, streamed through a
  new `GET /dashboard/settings/backup` (O9) the same way the guest zip
  download already streams (`app/guest/app.py` `api_zip` -- one open
  `ZipFile` over a growing `BytesIO`, flushed per entry, `ZIP_STORED`). "Any
  folder or external drive" turned out to need no server-side folder picker
  at all: a browser download already lets the user save anywhere, including
  a mounted drive. Uses the real SQLite **online backup API**
  (`sqlite3.Connection.backup()`), not a checkpoint-and-copy like
  `app/migrate.py`'s `backup_database()` -- that one runs from a cold
  process before `app.db` ever opens a connection (a different constraint);
  this one runs from the live admin app, where the main process's own
  connection may be mid-write, which only the real online-backup API
  handles safely.

- **"Export event"**: `app/export_import.py`, a zip per event (manifest.json
  plus photo/branding files) with its own `GET .../export` and
  `POST /dashboard/events/import`, both wired into the UI (event edit page,
  dashboard's event list). Carries over the event, photos, faces, guests
  (selfie embedding + token, so an already-saved gallery link keeps working)
  and matches (band/confirmed/hidden). **Deliberately left out**:
  `GuestVector` rows of kind confirmed/negative (adaptive matching from a
  guest's own "Me"/"Not me" taps) -- each is tied to a `source_face_id`, and
  faces get new ids on import, so re-linking them for a minor refinement
  signal wasn't worth the complexity; matching still works from each guest's
  selfie vector. `public_id` and guest `token` are preserved exactly (not
  regenerated), so a printed QR/poster and a relay registration, and any
  guest's already-saved gallery link, keep working unchanged after a move --
  the actual point of "moving to a better laptop" mid-event. Importing on
  the *same* install while the source event still exists collides on that
  same uniqueness (by design) and fails with a clear message rather than a
  raw IntegrityError.

- **"Delete event ... confirms the disk space freed"**: `storage.delete_event()`
  now measures the event's folder before removing it and returns the byte
  count; the route redirects with `?deleted_mb=`, and `dashboard.html` reads
  that query param into a toast on load (no server-side flash mechanism
  exists in this app, so a query param is the whole trick). Also: the
  `/delete` route existed already but had **no UI calling it anywhere** --
  added "Export this event" and "Delete event" (with a confirm dialog, same
  pattern as "Stop SnapMatch") to the event edit page's new "Backup and
  export" / "Delete event" sections.

**Noticed, not fixed**: `app/templates/login.html` still uses dead pre-T3 CSS
classes and renders unstyled -- same issue flagged in T13's section above,
still the one page that migration missed.

**Live-verified**: a real `python -m app.run`, curled through create ->
export -> delete -> import -> the recreated event's page, and separately
through "Back up now", confirming the restored database opens with
`sqlite3` and has the right row -- not just `TestClient`. `pytest -q`: 189
passed, 4 skipped (`tests/test_export_import.py` 7 new, `tests/test_backup.py`
2 new).

## T13 First run wizard -- 10 Dec 2026

O1 (docs/13): the old `/setup` was one plain page (name + optional password,
no design system, not even `ui.*` macros) that skipped straight to the empty
dashboard. Replaced with the real 4-screen flow the doc describes --
`/setup` (welcome), `/setup/profile` (name, logo, accent -- "studio
defaults"), `/setup/password` (optional), `/setup/connection` (live tunnel
status, `link_health()` reused from the O2 header dot) -- ending in
`POST /setup/finish`, whose "Create your first event" button lands on
`/dashboard`, where the empty-state create-event form already lives (no need
to duplicate it inside the wizard).

**Schema**: new migration `65576a97eadc` adds `organiser.default_accent_color`
and `organiser.setup_complete`. The second one matters for the live wedding
install specifically: it defaults **true** via `server_default`, so an
organiser row that already went through the old one-page setup is never sent
through this wizard on its next launch -- only a brand-new organiser (created
mid-wizard with `setup_complete=False` explicitly) sees it, and `root()`
resumes it at `/setup/password` if abandoned partway. A new event now starts
with the organiser's `default_accent_color` and, if a studio logo was
uploaded, a copy of it (`app/storage.py` `organiser_logo_path()` /
`save_organiser_logo()`, parallel to per-event branding storage, factored
through a shared `_save_resized_jpeg()` helper).

**Test impact**: the old single-shot `admin_client.post("/setup", data={...})`
pattern, used by ~6 unrelated tests purely to bootstrap an organiser, no
longer exists as one call. Added `tests/conftest.py` `setup_via_wizard()`
(drives the real 3-step POST chain through `admin_client`) for tests that
want a real HTTP-level organiser, and switched the ones that only needed a
row in the database to `make_organiser(db)` directly -- that fixture already
defaults `setup_complete=True`, so it still goes straight to the dashboard.
New wizard-specific tests in `tests/test_admin_flow.py`: resume/skip
behavior, studio defaults applied to a new event, password-length
validation, connection step's live.

**Live-verified**: a real `python -m app.run`, `curl`'d through the whole
chain (welcome -> profile -> password -> connection -> finish -> dashboard)
with real cookies, not just `TestClient`. `pytest -q`: 180 passed, 4 skipped.

**Noticed, not fixed (out of this task's scope)**: `app/templates/login.html`
still uses dead pre-T3 CSS classes (`.card.narrow`, `.btn`, `.muted` --
`.narrow` is not defined anywhere in `app.css`), so it renders essentially
unstyled. `setup.html` had the same problem before this task replaced it
entirely; `login.html` is the one page T3's design-system migration missed.

## T15 System health screen -- 10 Dec 2026

O10 (docs/13): CPU/memory/disk via `psutil` (works on Windows, unlike
`os.getloadavg()`), face pool worker counts, photo queue pending/failed,
tunnel link status, and relay registration status with its last error.
`TunnelManager` now tracks `relay_registered`/`relay_last_error` itself
(previously only logged) so the dashboard can show real relay state. "Copy
diagnostics" reuses the `data-copy` pattern from `event_share.html`; the
dict it copies is deliberately counts and status strings only -- no guest
emails, tokens, selfies, or face vectors.

## T12 Packaging, closed: dynamic port picking -- 10 Dec 2026

The one item docs/15's step list left open (`app/launcher.py`'s own
docstring flagged it as deliberately deferred -- "touches QR codes, the
relay registration, and signed-URL generation elsewhere"). Turned out not
to need touching any of those: every real consumer of
`settings.guest_port`/`settings.admin_port` (the LAN QR in `app/network.py`,
the tunnel `--url` and relay target in `app/tunnel.py`, the boot page and
both uvicorn servers in `app/launcher.py`/`app/run.py`) already reads those
two settings at call time rather than caching its own copy. So the fix is
`app/ports.py` (new): `pick_port(host, preferred, avoid=None)` tries the
configured port first, falls back to an OS-assigned free one otherwise, and
refuses to hand back whatever `avoid` is (prevents guest and admin landing
on the same port if both have to fall back). `app/run.py` and
`app/launcher.py` each call it twice, right at the top of `_serve()`,
*writing the result back into `settings.guest_port`/`settings.admin_port`*
before anything else runs -- that write-back is what makes every downstream
reader correct without changing any of them.

**Live-verified** (same convention as the rest of this project, not just
`pytest -q`): held port 8001 with a real socket in a separate process, ran
`python -m app.launcher` against it for real. Admin fell back to an
OS-assigned port (53417 that run) and served correctly there; guest kept its
preferred 8000 since it was free. `pytest -q`: 174 passed, 4 skipped
(`tests/test_ports.py`, new, 5 tests).

This closes out every item in docs/15's one-click-start step list.

## T12 Packaging, continued: the in-browser start page -- 8 Dec 2026

The last unstarted piece of docs/15's step list: steps 1-6 (migrate, warm the
pool, keep-awake, tunnel) only ever logged to a console, invisible once that
console is replaced by the start page as the primary feedback surface.

**The obvious design -- add a route to `app.admin.app` -- doesn't work.**
`admin_app`'s own lifespan calls `init_db()` unconditionally, which raises on a
pre-migration database (real schema drift, not a bug). Starting `admin_server`
before migration finishes would crash the whole process; waiting until after
means the admin app can't show migration's own progress. Solved with a
**separate, throwaway ASGI app** (`app/bootpage.py`, new): a tiny ad-hoc ASGI
page bound to the real admin port, serving one auto-refreshing (`<meta
http-equiv="refresh">`, no JS needed) progress page while steps 1-4 run, then
stopped and handed off to the real `admin_server` on the exact same port --
the port handoff *is* the redirect, since the real app's own `/` already
redirects to `/setup` or `/dashboard`. `app/launcher.py` now opens the browser
immediately (to the boot page) instead of waiting until step 5, and updates
`bootpage.set_step()` at each step. **Zero changes to `app/admin/app.py` or
`app/guest/app.py`** -- both stay completely unaware this module exists, so
nothing about `python -m app.run` (what the live wedding event runs) changes.

**Found a real, unrelated bug while building this**: `SNAP_OPEN_BROWSER=0`,
used in every manual test today assuming it suppressed `webbrowser.open()`,
was never an actual setting -- `app/config.py` never read it. Every hand-test
run today really did call a real `webbrowser.open()` against this laptop's
real browser (harmless since each target URL was already dead by the time
anything would have loaded, but still a real gap). Added
`settings.open_browser` (`SNAP_OPEN_BROWSER`, default on) for real this time,
and `app.launcher` now actually checks it before opening anything.

**Test isolation lesson from writing this task's own test**: a port-reuse
check (`s.bind()` on the just-freed boot-page port, proving the handoff is
safe) failed intermittently with "Address already in use" in isolation but
not in the full suite. Verified against a real `python -m app.launcher` run
first, twice (source and the rebuilt frozen binary), before trusting either
result -- the real handoff works both times (boot page visible at t+1s,
real admin app answering 200 by t+7s). The test's raw `socket.bind()` check
was stricter than reality: it didn't set `SO_REUSEADDR`, which asyncio's own
server sockets set by default, so it could trip on a TIME_WAIT leftover the
real code never hits. Fixed the test to set `SO_REUSEADDR` too, matching what
the production code actually relies on, rather than loosening or deleting the
check.

New tests: `tests/test_bootpage.py` (3) -- step state updates, the page
escapes its label (XSS-shaped, even though today's labels are all hardcoded),
and a real bind/serve/stop/port-reuse round trip, run 3x in a row to confirm
it isn't flaky after the `SO_REUSEADDR` fix. `pytest -q`: 164 passed, 4
skipped, run twice in a row.

This closes out every item in docs/15's one-click-start step list except
dynamic port picking, which stays a deliberate follow-up -- it touches QR
codes, relay registration, and signed URLs elsewhere, genuinely different
risk profile from anything else done today.

## T12 Packaging, continued: GitHub Actions build workflow -- 8 Dec 2026

`.github/workflows/package.yml` (new): builds the unsigned beta app on
`macos-14` (Apple silicon, docs/15's priority-1 platform) and `windows-latest`
on every push of a `v*` tag, or on demand (`workflow_dispatch`). Each job:
installs `requirements.txt`, installs PyInstaller pinned to **6.22.3** (the
exact version this spec has actually been built and hand-verified against
locally all day, not a loose `latest`), fetches the face models and
`cloudflared` binary the same way a human would (`scripts/fetch_models.py`,
`scripts/fetch_cloudflared.py`), runs `pytest -q` as a gate before spending
time on a build that would otherwise just fail differently inside PyInstaller,
then runs `pyinstaller launcher.spec --noconfirm` and uploads the result
(`SnapMatch.app` on macOS, the `dist/SnapMatch/` folder on Windows) as a
workflow artifact. Publishes nothing yet -- no GitHub Release, no update feed
(docs/15 "Updates" is separate, later work); this only proves the build
succeeds per OS and gives Vijay something to download and try.

**Honestly unverified**: this machine has no way to trigger an actual GitHub
Actions run, so nothing above has been watched execute for real, unlike every
other T12 piece today. The macOS leg mirrors exactly what was hand-verified
locally all day (same OS family, same pyinstaller version, same scripts), so
it's the lower-risk half. The `windows-latest` leg is the one actually worth
watching closely on its first real run -- `dlib-bin`'s prebuilt-wheel claim and
the Windows-specific code paths in `app/keepawake.py`/`app/tunnel.py` have
never been exercised by anything in this session.

## T12 Packaging, continued: PyInstaller build, real frozen-binary testing -- 8 Dec 2026

Picked up where 7 Dec left off: `launcher.spec` and `pyinstaller_entry.py` existed
as uncommitted files, and `dist/SnapMatch/SnapMatch` (a real arm64 Mach-O, built
that session) was sitting there untested against real data. Ran it for real with
an isolated `SNAP_DATA_DIR` and `SNAP_START_TUNNEL=0` (never touching the live
wedding database or its relay registration) rather than trusting the build
succeeded just because PyInstaller exited 0.

**Found a real fork bomb, not caught by any test.** The frozen binary spawned 80+
runaway processes within 6 seconds and never opened the guest/admin ports.
Root cause: `pyinstaller_entry.py` had no `multiprocessing.freeze_support()`. On
`spawn` (macOS/Windows's default start method), every child process the face pool
creates re-executes the *entire* frozen binary from the top; without
`freeze_support()`, that child lands on `if __name__ == "__main__":` again (always
true for a frozen entry script) and calls `run()` again, which warms its own pool
and spawns its own children -- unbounded recursive forking. Fixed by adding
`multiprocessing.freeze_support()` as the first line inside the `__main__` guard,
before importing `app.launcher`. All runaway processes were killed by hand
(`pkill -9`) before rebuilding; none were from the live event.

**Then chased what looked like a second bug and wasn't one.** `POST
/dashboard/stop` appeared to leave the process running indefinitely. Added
temporary `print(..., file=sys.stderr, flush=True)` diagnostics (plain `log.info`
calls from `app.launcher`'s own logger never appeared in the output at all --
confirmed afterward in dev mode too, so this is **not** frozen-specific as first
guessed below: nothing in the codebase ever calls `logging.basicConfig()`, so
Python's last-resort handler silently drops anything below WARNING on every
`snapmatch.*` logger; only uvicorn's own loggers show, because `uvicorn.Config`
wires those up itself. Fixed properly right after, see below). The diagnostics
showed the stop route was never actually reached:
every test had been run against a freshly created, isolated data dir with no
organiser account yet, so `current_organiser` was redirecting (also a 303,
indistinguishable in a plain status-code check from the real "stopping" redirect)
before the route body ran. Completed `/setup` first, then retried: `should_exit`
was set on both servers, the full finally block ran end to end (worker, tunnel,
keepawake, face pool all stopped), and the process exited completely -- confirmed
with `ps` finding nothing, in a loop over 70+ seconds, not just a one-off check.
All diagnostic prints were removed afterward; `git diff` on `app/launcher.py` and
`app/admin/app.py` is clean. **Lesson**: a same-status-code redirect from an auth
dependency can look identical to a feature's own "success" redirect in a quick
curl check -- always confirm which route body actually ran (here, by adding a
print inside the route) rather than trusting the HTTP status code alone.

`pytest -q`: 156 passed, 4 skipped, unchanged by any of this (none of it is
reachable from the in-process TestClient, which is exactly why it needed a real
frozen-binary run to find).

**Follow-up fixed same session**: `app.launcher.run()` now calls
`logging.basicConfig(level=logging.INFO, ...)` before `asyncio.run(_serve())`, so
`snapmatch.launcher`/`migrate`/`tunnel`/`keepawake` log lines are visible in both
`python -m app.launcher` and the frozen binary's console -- verified directly in
both (grepped the real output for "step 1/6" after the fix, found it; confirmed
it was absent before). Deliberately left `app/run.py` untouched even though it
has the exact same gap: that file is what the live wedding event starts with
today, and docs/STATUS.md's own stated rule for this task is that nothing about
how it runs should change as a side effect of packaging work, even a
log-visibility improvement with no behavioural effect on matching/timing.
`pytest -q`: 156 passed, 4 skipped, unchanged (no test calls `run()` directly).

**Still not done** (unchanged from 7 Dec, each a separate follow-up): dynamic
port picking, the in-browser start page.

## T12 Packaging, continued: a real macOS .app bundle, and docs/INSTALL.md -- 8 Dec 2026

The spec only produced `dist/SnapMatch/SnapMatch` (a bare one-folder build) --
no `.app` at all, so there was nothing for Gatekeeper's "Open Anyway" flow
(docs/15's whole reason for needing an install guide) to actually apply to.
Added a `BUNDLE()` step to `launcher.spec`, macOS-only (guarded on
`sys.platform == "darwin"`), wrapping the same `COLLECT` output into
`dist/SnapMatch.app`.

**First build failed signing** with "resource fork, Finder information, or
similar detritus not allowed" from `codesign --deep`. Root cause, found by
walking the bundle for extended attributes rather than guessing: two source
templates (`app/templates/message.html`, `app/templates/privacy.html`) carried
a stray `com.apple.quarantine` xattr (unrelated to this task -- looks like it
was picked up from however those files were written at some point) that got
copied into the bundle and tripped codesign's detritus check. Fixed with
`xattr -c` on both files (not a code change, not visible in `git diff` since
git doesn't track xattrs); rebuilt clean.

**Verified for real, not assumed**: `codesign -dv` shows a valid ad-hoc
signature (`flags=0x2(adhoc)`); `spctl -a -t exec` correctly reports
`rejected` -- i.e. Gatekeeper really would block a downloaded copy of this
exact build, confirming the install guide's "Open Anyway" steps are the real
necessary path, not a guess. `open dist/SnapMatch.app` (with isolated
`SNAP_DATA_DIR`, tunnel disabled) ran the full migrate/warm/serve cycle, and
`/dashboard/stop` after `/setup` brought it down to zero processes, same as
the two previous 8 Dec checks on the bare executable.

**`docs/INSTALL.md` (new)**: macOS steps written against this actually-built
and actually-rejected `.app` (not copied from generic Gatekeeper docs).
Windows steps are written from Microsoft's own published SmartScreen wording,
explicitly flagged as **not yet hand-verified** -- no Windows build exists at
all yet (GitHub Actions CI is still the follow-up that would produce one), and
the guide says so plainly rather than implying it was tested. A "what's not
built yet" section lists the missing `.dmg`/Inno Setup installer and signing,
so this doesn't read as more finished than it is.

`pytest -q`: 161 passed, 4 skipped, unchanged.

## T12 Packaging, continued: THIRD_PARTY_NOTICES.txt -- 8 Dec 2026

`scripts/generate_third_party_notices.py` (new): walks every distribution
installed in the venv (`importlib.metadata.distributions()` -- the real
dependency closure requirements.txt resolves to, not a hand-typed guess),
excludes a small `DEV_ONLY` set that genuinely never reaches the frozen app
(pytest, playwright, httpx/httpcore, pyinstaller and its own build tooling,
pip/setuptools), and for everything left pulls the actual licence file out of
that package's own dist-info -- never paraphrased text, per
[[deliverable-style]]'s "no invented facts" extended here to legal text. Appends
cloudflared's Apache 2.0 notice and the already-vendored static asset licences
(`app/static/vendor/htmx-LICENSE.txt`, `icons-LICENSE.txt`, the three `OFL-*.txt`
font licences).

**Caught a real gap in my own first guess at which packages to include.** Before
writing the script, I drafted a hand-picked list of "obviously real" runtime
dependencies and was about to exclude PyYAML and opentelemetry-api as unused.
Checked `dist/SnapMatch/_internal` from the 7 Dec build first instead of trusting
that guess, and both packages' dist-info directories are physically there --
genuinely bundled, almost certainly as an indirect dependency somewhere in the
fastapi/pydantic/starlette chain. That's exactly the kind of omission a
hand-maintained list would make silently; the enumerate-and-exclude approach the
script actually uses doesn't have this failure mode, since anything not
explicitly denylisted is included by default.

`launcher.spec` now runs the generator as a subprocess at the top of the spec
(so a failure there fails the build loudly, not a silently-skipped step) and adds
`THIRD_PARTY_NOTICES.txt` to `datas`. Verified in the real rebuilt frozen binary:
`dist/SnapMatch/_internal/THIRD_PARTY_NOTICES.txt` exists (227,578 bytes), and
the full migrate -> warm -> serve -> setup -> stop cycle still runs clean (4
processes while running, 0 after Stop), same as the two previous 8 Dec checks.

New tests (`tests/test_third_party_notices.py`, 5): known runtime deps present,
dev-only tooling absent (checked against real section headers, not a bare
substring match), every vendored static licence file actually exists on disk,
no package silently falls back to the "licence not declared" placeholder today,
cloudflared's notice is present. `pytest -q`: 161 passed, 4 skipped.

## T12 Packaging, started: the launcher (not yet the PyInstaller build itself) -- 7 Dec 2026

Both Phase 1 user-blocked items (T10 data, T11 venue/phone tests) are still waiting on
Vijay, so this starts Phase 2's T12 at his request, ahead of the wedding -- Phase 2 is
normally "only relevant once he wants to productise this for other organisers," so
this is explicitly early and may be revisited rather than assumed permanent.

Built the one-click-start runtime (docs/15) as a genuinely new entry point,
**`app/launcher.py`**, rather than changing `app/run.py` -- `app.run` is what the live
wedding event starts with today, and nothing about how it runs should change as a side
effect of packaging work. `app.launcher` will become the PyInstaller entry point once
that exists.

- **`app/migrate.py`**: backs up the sqlite file (WAL checkpoint, then a timestamped
  copy) before running `alembic upgrade head` in-process, raising with the backup's
  path named in the message if the migration itself fails. `db.init_db()`'s existing
  "tell a human to run alembic by hand" behaviour is untouched -- this is additive, for
  the packaged app, which has no terminal for that message to reach.
- **`app/pool.py` gained `warm()`**: creates both pools and blocks on one trivial
  detection task per pool, so the dlib models are loaded before the dashboard opens
  rather than on the first real selfie. Only guarantees the *first* worker per pool is
  warm (noted honestly in the docstring) -- enough for the selfie pool, which only ever
  has one worker.
- **`app/lifecycle.py`** (new, tiny, dependency-free): a stop-handler registry so the
  admin app can offer "Stop SnapMatch" without importing the launcher, and the launcher
  can register a handler without importing the admin app -- avoids a circular import
  between the two. `app.web.render()` now passes `launcher_active` into every template
  automatically; `base.html` only shows the Stop button when it is true, which is never
  the case under `app.run` (dev mode, Ctrl+C is how that stops).
- **`POST /dashboard/stop`**: calls the registered handler (sets `should_exit` on both
  uvicorn servers) and renders a small "Stopping SnapMatch" page; 404s if nothing
  registered one, which is correct for `app.run`.
- **A real bug caught by the new tests, not written to match one already seen**:
  `sqlite_path()`'s first draft used `urlsplit(settings.database_url).path` directly,
  which doubles the leading slash for this project's always-absolute `data_dir`
  (`sqlite:////abs/path` -> `path="//abs/path"` -- `urlsplit` has no netloc to absorb
  the extra slash). `test_sqlite_path_matches_the_configured_database_url` failed
  against the real implementation; fixed by stripping exactly one leading slash when
  doubled.
- **Hand-verified end-to-end, not only through TestClient** (which never opens a real
  socket or spawns a real browser): ran `python -m app.launcher` for real against an
  isolated `SNAP_DATA_DIR` with the tunnel disabled (`SNAP_START_TUNNEL=0`, to avoid
  touching the live event's relay registration) -- the full migration chain ran from
  scratch, the browser genuinely opened to `/setup`, both apps answered `/healthz`,
  a real organiser profile was created over HTTP, the dashboard showed the Stop button,
  and `POST /dashboard/stop` shut the whole process down (confirmed with `ps -p
  <pid>` finding nothing afterward). Confirmed the live wedding database
  (`~/Library/Application Support/SnapMatch/snapmatch.db`) was untouched by any of this
  -- no new backup file appeared there, threshold still 0.40/0.45 from the accuracy fix
  above.
- **Not done yet, each a separate follow-up**: dynamically picking two free ports
  (docs/15 step 2) -- the current fixed ports are also baked into QR codes, relay
  registration and signed URLs elsewhere, so this needs more care than this pass gave
  it; the in-browser "small start page" showing live step progress while migration/
  warming run (right now that only logs to a console a packaged app's user will not
  see); the PyInstaller spec file and GitHub Actions CI builds (the actual "packaging"
  half of T12); `THIRD_PARTY_NOTICES.txt` generation; the unsigned-app install guide.
  | tests: 17 new (`test_migrate.py` x6, `test_pool.py::test_warm...` x1,
  `test_lifecycle.py` x3, `test_stop_route.py` x5, plus the `_clean_lifecycle` autouse
  fixture in conftest.py). `pytest -q`: 156 passed, 4 skipped (unchanged skips).

## Live-event accuracy fix, part 2: applied the backfill and found a second live bug -- 7 Dec 2026
## Live-event accuracy fix, part 2: applied the backfill and found a second live bug -- 7 Dec 2026

Continuing the 5 Dec diagnosis above. Backed up `snapmatch.db` (WAL checkpointed first, so
the backup is not missing in-flight writes) before touching anything live.

**1. Ran `python -m app.tools.rescan_faces` for real** (dry-run first). 405 photos, 3,070
faces updated, 0 unpaired, 0 failed. Every face's `height_px` is now a real measured value
(71-1,155px, mean 245px) instead of the placeholder 0 that made the quality gate a no-op.
At the current `SNAP_MIN_FACE_PX=40` default this changed nothing numerically (every
measured face clears 40px easily) -- the real value of this run is that the gate now
*works* for any face that does come in small, and `det_score`/`sharpness` are measured too
if those gates are ever turned on.

**2. Found the maybe-band fix (54372d8) had not actually taken effect on the live event.**
The fix changes `update_settings` to recompute `maybe_threshold` on every save, but the
live event's row was never re-saved since the fix landed -- it was still sitting at the
stale `maybe_threshold=0.60` from before the bug was found, with `match_threshold=0.43`.
Applied the exact formula the fixed code uses directly to the stored row
(`min(0.75, match_threshold + maybe_gap)` = 0.48), then ran `rematch_event` to reconcile
stored matches against the corrected band. The event's `maybe` pool dropped from 814 to
350 rows; `strong` matches (562) were unaffected, and no guest's own "Me"/"Not me" decision
was touched (`_reconcile` never deletes a `confirmed` or `hidden` row). Lesson for next
time: a fix to a *default/derived* value never retroactively applies to already-written
rows -- check for this specifically whenever a settings-derived column changes.

**3. New diagnostic: `scripts/threshold_sweep.py`.** Reruns the real
`app.matching._desired_matches` across a range of thresholds and reports each guest's
match count at each one, so a collapsing guest (threshold-driven noise) is visible next to
a flat one (a real, stable match set) without guessing. Re-ran the 5 Dec stability analysis
with the quality-gate backfill now in place:

| threshold | g8 | g2 | g3 | g7 | g5 | g6 | g1 | g4 | total |
|-----------|----|----|----|----|----|----|----|----|-------|
| 0.55 | 250 | 241 | 232 | 130 | 95 | 16 | 12 | 4 | 980 |
| 0.50 | 192 | 229 | 217 | 116 | 92 | 11 | 11 | 2 | 870 |
| 0.45 | 147 | 195 | 151 | 90 | 90 | 9 | 11 | 1 | 694 |
| 0.42 | 136 | 145 | 23 | 81 | 90 | 9 | 6 | 1 | 491 |
| 0.40 | 133 | 92 | 1 | 81 | 90 | 9 | 0 | 1 | 407 |
| 0.35 | 125 | 6 | 0 | 81 | 90 | 7 | 0 | 1 | 310 |

g5 and g7 are flat (90 and 81) across the whole sweep, same plateau pattern as 5 Dec's
g5 -- real, stable match sets. g2 and g3 collapse to near-zero by 0.40-0.35, confirming 5
Dec's finding that they were threshold noise, not real matches. g1 collapses to 0 exactly
at 0.40, which could be a real but weak guest losing legitimate matches rather than noise
-- worth asking the organiser about specifically if 0.40 or tighter is chosen. **g6 and g4**
are small and roughly stable. **g8 is new since 5 Dec's 6-guest analysis and does not fit
either pattern**: 125 matches even at 0.35, the tightest threshold tested -- far higher
than any other guest's floor. That is either a genuinely very-photographed person, or a
selfie/vector problem making g8 match broadly; the sweep alone cannot tell which, and it
needs the organiser's eyes on g8's actual gallery before anything is concluded.

**4. Threshold set to 0.40**, Vijay's call (he chose to skip checking g8 individually and
asked for a reasonable pick from the data above): 0.40 is exactly where g3 (232->1) and g1
(12->0) finish collapsing -- the clearest noise -- while g5/g6/g7 cost nothing, since their
plateaus were already flat by 0.45. g2 stays partially elevated (92) rather than fully
resolving until 0.35, but 0.35 also fully zeroes g6, which looks stable the whole way down
-- too aggressive a cut for a guest with a real, if small, match set. Applied directly to
the event row (`match_threshold=0.40`, `maybe_threshold=0.45` via the same formula) and
`rematch_event` run: 407 strong matches (down from 980 at the old 0.43/stale-band state),
359 maybe. Verified the per-guest counts after rematch match the sweep's 0.40 row exactly.
`pytest -q`: 141 passed, 4 skipped, unchanged.

**g8 remains unresolved** (133 matches even at 0.40, same anomaly as above) -- worth a look
in the admin dashboard next time, not urgent enough to block on today.

## Why guests were seeing misclassified photos -- diagnosed 5 Dec 2026
Vijay reported a lot of wrong photos in galleries. Diagnosed against the live
event (420 photos, 3,070 faces, 6 guests) rather than guessed at. Four causes,
in order of size.

**1. The threshold contradicts this project's own measurement.** CLAUDE.md
records (27 Nov): same person **0.06-0.38**, different people **0.71-1.01**. The
event threshold was **0.55**, which sits in the gap between them. Of the 796
photos being shown to guests, **551 (69%) were at a distance beyond the measured
same-person range**. That is the main cause and it is not subtle.

Re-running the real matcher across thresholds shows which guests are genuine:

| threshold | g1 | g2 | g3 | g4 | g5 | g6 | total shown |
|-----------|----|----|----|----|----|----|-------------|
| 0.55 | 17 | 257 | 235 | 4 | 103 | 184 | 800 |
| 0.45 | 11 | 195 | 151 | 1 | 90 | 136 | 584 |
| 0.42 | 6 | 145 | 23 | 1 | **90** | 129 | 394 |
| 0.40 | 0 | 92 | 1 | 1 | **90** | 127 | 311 |
| 0.35 | 0 | 6 | 0 | 1 | **90** | 119 | 216 |

g5 is flat at 90 from 0.45 all the way down to 0.35, and g6 settles around
120-130: those are **real** match sets, unaffected by tightening. g2 (257 -> 6)
and g3 (235 -> 0) collapse completely -- they have no stable plateau at all, so
their photos were coming from threshold laxity, not from being in them. g2 was
claiming 257 of 420 photos (61% of the whole event), which is not plausible.

**2. Bad reference selfies.** The guests that collapse (g1-g4) have only a
`selfie` vector each, taken single-frame before part 2 landed. The stable ones
have confirmed vectors too: g6 has 4 confirmed and 5 negatives, g5 has 2
confirmed. A poor selfie sits at a mediocre distance from *everyone*, and a loose
threshold then sweeps in hundreds of photos. The cure already exists -- the
3-frame capture (part 2) and "Is this you?" (part 4) -- but these guests predate
both and are still running on their original single-shot vector.

**3. The quality gate is doing nothing.** All **3,070** faces have
`height_px = 0`, meaning they were indexed before part 1 added the column, so
`_matchable` treats them as "not measured" and matches them regardless of size.
`python -m app.tools.rescan_faces` fixes that. Note it will measure them in the
*full-resolution* space of those old originals (faces 156-222px), not the capped
2400px space new photos use -- see the storage-cap entry below.

**4. A real bug, now fixed: the maybe band never followed the strictness slider.**
Part 1 added `maybe_threshold` as a column with a sensible default but never
wired it into the settings form, which only ever wrote `match_threshold`. Found
live at `match=0.43, maybe=0.60` -- a 0.17-wide band instead of 0.05 -- which put
**605** weak matches into the "Is this you?" candidate pool. `update_settings`
now moves `maybe_threshold` with it, with a test.

**Not changed without Vijay**: the event's threshold itself. The stability
analysis above is strong evidence but it is not ground truth -- only he knows who
is actually in these photos.

## Can it actually take 4,000+ photos? Measured, 5 Dec 2026
Vijay asked whether the app copes at that size with disk set aside. Rather than
answer from the architecture, a realistic event was built and the real endpoints
measured: **4,000 photos, 28,000 faces, 150 guests, 28,000 matches**, with faces
clustered around guest vectors so distances land in the realistic 0.1-0.5 band
(random vectors match nothing and would have proved nothing).

| | Result |
|---|---|
| `rematch_event` (every signup, every Me/Not me) | **2.4s** |
| Guest feed, first load (busiest guest, 225 photos) | 23 ms, 50 KB |
| Guest feed poll (304, the common case) | 3 ms, 0 KB |
| `/api/me/candidates` | 9 ms |
| Admin dashboard / event page / photos (4,000) | 7-9 ms |
| Admin status poll | 6 ms |
| Admin guests (150) | **243 ms -> 13 ms**, see below |

Also confirmed: no SQLite variable-limit failure from `_reconcile`'s `IN` clause
over 4,000 photo ids (modern SQLite allows 32,766, so the ceiling there is around
30,000 photos, well past anything planned).

**One real defect found, and fixed.** The admin guests page was an N+1: it
touched `guest.matches` per guest, pulling every Match row into Python just to
test a boolean, and the template then counted them again per row. 243ms at 150
guests versus single-digit ms for every other admin page -- and it grew with the
event, so it was slowest exactly when the organiser would be looking at it.
Replaced with one grouped count: **13ms**, and verified to produce byte-identical
numbers to the old per-guest version across all 150 guests, plus a test covering
the "a guest whose only match is hidden counts as zero" case.

**The one number to keep an eye on** is `rematch_event` at 2.4s. It is ~20x better
than before the vectorisation, but it runs on every guest signup and every
"Me"/"Not me" tap, so at 4,000 photos a guest waits ~2.4s after their selfie.
That is acceptable but it is now the slowest thing a guest touches, and it grows
with photos x guests. If it ever needs to come down further, the work is in
`_reconcile` (28,000 Match rows loaded and diffed per call), not in the distance
maths, which is no longer the expensive part.

## Stored originals capped at 2400px -- 5 Dec 2026
Vijay's call, after the measurements below: he is planning 4,000+ photos and the
laptop has 31 GB free on a disk already 85% full. Measured per photo on real
engagement photos:

| Policy | Per photo | 4,000 photos | 8,000 |
|--------|-----------|--------------|-------|
| full original, q95 (before) | 7.9 MB | 32.5 GB | 65 GB |
| **capped 2400px, q90 (now)** | **1.4 MB** | **5.6 GB** | **11 GB** |
| no original at all | 377 KB | 1.5 GB | 3.1 GB |

`SNAP_ORIGINAL_MAX_SIDE` (default 2400) and `SNAP_ORIGINAL_QUALITY` (90); set the
side to 0 to keep full resolution. This costs matching nothing -- detection
downsamples to `max_detect_side` (2000) regardless -- and the photographer still
holds the true originals. This folder is a working copy, not the archive.

Verified on a real 9.7 MB photo: 1.41 MB stored in total (original 1,049 KB, web
371 KB, thumb 28 KB), reported dimensions match the file on disk, and detection
still works -- it actually found **9 faces where the full-res copy found 7**,
since the downsample to 2000px is now 1.2x rather than 3x.

**The part that needed care, and nearly went wrong silently.** Face boxes are
stored in the coordinate space of the image that gets detected, which is this
file. Two consequences:
1. `save_photo` now reports the **capped** dimensions, not the uploaded ones.
   Reporting the pre-cap size would have skewed every "Is this you?" crop, since
   that route scales boxes by `web.width / photo.width`. Covered by a test.
2. **`SNAP_MIN_FACE_PX` changed meaning.** The same faces measure 156-222px when
   the original is ~6000px but only 62-155px once it is capped at 2400. The old
   default of 60 therefore went from generous to sitting right on top of real
   faces in group shots -- which would have quietly cost guests photos, with no
   error anywhere. Default lowered to **40**. It is still an unmeasured
   placeholder; part 5 must measure it in whatever storage setting is actually in
   use, because the number is not portable between them.

Photos imported **before** this change keep their full-resolution originals and
their boxes in that larger space; old and new coexist correctly because each
photo's `width`/`height` describes its own stored file. The existing 420 photos
still occupy 3.3 GB, which is fine within the new budget.

## Matching made ~20x faster, so event size is no longer compute-bound -- 5 Dec 2026
Prompted by Vijay asking how many photos an event can hold, and answering 4,000+.
Measured first, then fixed.

`rematch_event` runs on **every guest signup and every "Me"/"Not me" tap**, so its
cost is felt directly by a guest waiting. `_desired_matches` looped over faces x
guests in Python with a NumPy call per pair. Measured on this Mac (8 cores, 8 GB),
synthetic events at 7.3 faces/photo, which is what the real engagement set averages:

| Photos | Guests | Before | After |
|-------|--------|--------|-------|
| 2,000 | 150 | 6.7s | **0.38s** |
| 4,000 | 150 | 14.7s | **0.75s** |
| 6,000 | 200 | -- | **1.23s** |
| 8,000 | 200 | -- | **1.65s** |

Now one matmul per chunk of faces (`||a-b||^2 = |a|^2 + |b|^2 - 2a.b`, chunked at
4,096 faces to bound memory) instead of a per-pair Python loop. **In float64 on
purpose**: in float32 that identity loses enough precision at these distances
(0.3-1.0) to flip a decision sitting exactly on a threshold.

**Verified behaviour-identical on the real 420-photo event**, not just by the test
suite: same 930 matches, identical keys, **zero band differences**, max distance
delta 6.1e-08 (float32 -> float64 rounding, in the new code's favour). A new test
covers a 14-face crowd scene against 12 guests, since the vectorised version is
faster but much easier to get subtly wrong than the old loop.

Also fixed a `RuntimeWarning` from `inf - inf` where a face is rejected by every
guest. The outcome was already right; the nan was noise.

**What this leaves**: event size is now limited by **disk**, not compute. At 7.9 MB
per photo (originals at q95 are 95% of it), 4,000 photos is 32.5 GB against 31 GB
free on a disk already 85% full. Measured alternatives on real photos: capping the
stored original at 2,400px/q90 gives 1.36 MB/photo (4,000 -> 5.6 GB), and not
storing originals at all gives 377 KB/photo (4,000 -> 1.5 GB). That is a product
decision -- it changes what guests could ever be offered and what
`app.tools.rescan_faces` can re-read -- so it is Vijay's call, not one to make
quietly in the storage layer.

## Broken-image question marks in the guest gallery -- fixed, 5 Dec 2026
Found by Vijay testing on a real phone, not by any test: some photos in a guest's
grid showed as broken-image question marks.

**Not a missing file and not a bad URL.** The files were all on disk and the
`404` was *correct*: those photos had stopped being that guest's. Guest 5 signed
up after guest 4, was clearly nearer to those faces, and took them under part 1's
"one face, one guest" rule. Confirmed from the live database -- photos 32, 100,
113, 167, 186, 187, 250 and 327 had moved from guest 4 to guest 5.

**The real gap, and it is one phase 1 introduced.** `/api/g/feed` is incremental:
it returns only `items` with `seq > since`, and the client appended them to an
array that never shrank. That was sound when a match could only ever be *added*,
which was true before phase 1. Part 1 made matches withdrawable (a nearer guest
takes the photo; "Not me" removes it) without giving the client any way to learn
it -- so the tile stayed, pointing at an image URL the server then rightly
refused. The count in the header was already correct, which is why the grid and
the count disagreed.

Fixed in two layers:
- The feed now also returns `ids`: the authoritative list of photo ids that are
  this guest's right now. The client prunes anything missing from it and
  re-renders. Ids only, so it stays a few bytes per photo even for a whole
  wedding. The existing ETag already changes on a removal (it includes `total`),
  so this needed no extra round trip.
- A tile whose image fails now removes itself, as a safety net for the gap
  between two poll ticks. A tile that cannot show its photo is of no use anyway.

Covered by a unit test that reproduces the exact live sequence (early guest sees
the photo, nearer guest signs up, feed must report it gone and the image must
404) and a Playwright test that the tile actually disappears from the grid.

## Phase 1 upgrade part 5 (measure and set the values) -- harness done, the run is blocked on real data, 4 Dec 2026
`bench/rules_eval.py` is written and **verified working end to end**, but the
numbers it exists to produce do not exist yet, and nothing here can invent them.

**Why it is a new script rather than an extension of `accuracy_eval.py`**: the two
measure genuinely different things. `accuracy_eval.py` (docs/16 B7) sweeps a raw
threshold against its own nearest-face logic, to calibrate the *selfie* checks.
`rules_eval.py` measures the phase 1 rule set, which cannot be evaluated by
comparing one distance to one threshold at all -- "one face, one guest", the
margin against the runner-up and the `maybe` band all interact, and whether a
guest is shown a photo depends on the *other* guests present. So it does not
reimplement any of it: it seeds a throwaway SQLite database, calls the real
`matching.rematch_event`, and reads the `Match` rows back. Whatever ships is what
gets measured, bugs included.

It sweeps `match_threshold` x `SNAP_MATCH_MARGIN` x `SNAP_MIN_FACE_PX` x jitters,
reports precision, recall, **wrong photos per guest** and the maybe count per
setting, writes a CSV and (with `--html`) a page of every false match and miss as
thumbnails, and `--pick --min-precision 0.98` prints the best-recall setting that
clears that bar. When nothing clears it, it says so and refuses to recommend
anything rather than quietly returning the least-bad option.

**Verified on synthetic data, 4 Dec 2026**: run against a 3-photo, 2-person set
built from `tests/fixtures/` (Obama/Biden), including a genuine two-face photo.
The whole path works -- detection, seeding, the real matcher, scoring, `--pick`,
`--html`, and the "nothing reaches this precision" branch. It scored
precision 1.000 / recall 1.000, **which is exactly why that result is worthless as
a calibration**: two obviously different people are the easy case. The synthetic
set was deleted afterwards so it cannot later be mistaken for real data.

**Needs from Vijay (D5, new in `bench/README.md`)**: `bench/data/small/` with 8-10
consenting people, 3 selfies each, and photos they are in **plus lookalikes --
siblings and cousins especially**. Without near-lookalikes the margin rule cannot
be measured at all, because nothing is ever ambiguous. Until that exists:
- `SNAP_MATCH_MARGIN` 0.05, `SNAP_MIN_FACE_PX` 60, `SNAP_MAYBE_GAP` 0.05 and
  `SNAP_SELFIE_JITTERS` 10 remain **unmeasured starting points**, marked as such
  in `app/config.py`. They are not facts and are not in CLAUDE.md's "Matching
  facts", which still holds only the 27 Nov measurements.
- `SNAP_MIN_DET_SCORE` and `SNAP_MIN_FACE_SHARPNESS` stay **off** (0). Part 1's
  real-photo measurement is the reason: good faces scored as low as +0.06, so a
  plausible cutoff would have discarded most of them.

The spec's "run it once before part 1 (baseline) and again after part 4" could not
be done: there was no data to baseline against, then or now.

## Phase 1 upgrade parts 2-4 (frames, straight to photos, "Is this you?") -- done, 4 Dec 2026

**Part 2, several frames per selfie.** `POST /api/e/<id>/selfie` now takes one *or
several* files under the same `selfie` field. The camera path sends 3 taken a third
of a second apart; frames that fail the existing checks are dropped, one good frame
is enough, and the stored vector is the mean of the ones that passed -- so a blink
or a motion blur costs the guest nothing instead of costing them a retake. When
*every* frame fails, the reported reason is the most actionable one across them
(`many_faces` > `no_face` > `too_small` > `blurry`), not whichever came last. No
frame touches disk. Client side: `getUserMedia` with a live mirrored preview, which
needs a secure context -- so LAN mode (plain HTTP) and a declined camera both fall
back to the existing single-photo file input, unchanged.

**Part 3, straight to the photos.** A successful selfie now goes directly to the
gallery; the old G4 "here is your link" sheet is gone from the entry flow, and the
unused `guest_sent.html` with it. Saving the link moved to the gallery, which
already had a header button for it, plus a one-time dismissible banner.

This surfaced a real flaw worth recording: the response's `gallery_url` is
absolute, built from `SNAP_BASE_URL` (default `http://localhost:8000`). As a link
to *share*, a stale base was cosmetic. As the redirect every guest now follows, it
would send them to a host their phone cannot resolve -- which is exactly how the
Playwright test failed, with `ERR_NAME_NOT_RESOLVED`. There is now a separate
`links.gallery_redirect()` / `next_url`: through the relay when there is one, and
otherwise a **relative** `/g#g=<token>`, which is correct however the guest reached
us (tunnel hostname, LAN IP, localhost). `gallery_url` stays absolute for sharing.

**Part 4, "Is this you?".** `GET /api/me/candidates` returns up to 3 faces -- the
nearest strong match first, then the nearest `maybe` ones, falling back to the
*least* confident strong matches. `GET /img/face/<id>` cuts a ~160px crop from the
web-size image on the fly and never stores it. Two independent checks guard it:
the HMAC signature (namespaced separately from photo signatures, so a crop
signature cannot be replayed as a photo one) **and** that the face is genuinely
within that guest's `maybe_threshold` -- otherwise a guest could sign their way
through every face at the event. `POST /api/me/candidates/<id>` takes `me` or
`not_me`, records a `confirmed` or `negative` vector, and re-matches.

The screen appears before the grid on arrival, and later as a once-a-day "Help us
find you (N)" card. Saying "Not me" to the match we were *most* confident about
offers a selfie retake, since that is the clearest sign the selfie itself did not
work.

**Bug found by the browser test**: `fetchFeed()` -> `firstLoadDone()` un-hid the
grid *behind* the "Is this you?" question, so the guest briefly saw photos the
answers might then remove. `firstLoadDone()` now leaves the grid hidden while that
step is up. Only a real browser could catch this -- the HTTP tests exercise the
same endpoints and pass either way.

**Tamil**: the new strings are in both `en.json` and `ta.json`, with English
values in `ta.json` -- which matches the rest of that file, still awaiting the real
translation (Phase 2 T17). `t()` falls back to English per key, so nothing breaks.

## Phase 1 upgrade part 1 (matching accuracy) -- done, 4 Dec 2026
From `../CHANGES_PHASE1_UPGRADE.md`. Matching no longer asks "is this face within
the threshold of this guest" one guest at a time; it now resolves a whole photo
across all guests at once, because the new rules need the runner-up.

**What changed**
- `faces` stores `height_px`/`det_score`/`sharpness` per face, and matching skips
  faces below the configured gates (`SNAP_MIN_FACE_PX` 60; score and sharpness
  default to **off** pending part 5). Such faces are still *stored* -- dropping
  them would mean a rescan silently re-adds them.
- `guest_vectors` replaces `guests.embedding` as the source of truth for who a
  guest looks like: `selfie`, plus `confirmed` faces they said "Me" to, plus
  `negative` faces they said "Not me" to. Distance to a guest is the distance to
  their *nearest* vector, and a face nearer to a negative than to the guest is
  refused outright. `guests.embedding` is kept as a fallback so a database that
  has not been migrated still matches.
- "One face, one guest": a face is a `strong` match only for its nearest guest,
  only within `match_threshold`, and only if the second-nearest guest is at least
  `SNAP_MATCH_MARGIN` (0.05) further away. Otherwise, within `maybe_threshold`, it
  is held as `band="maybe"`. A guest gets at most one face per photo.
- Rule 6 is enforced in one place (`SHOWN_TO_GUEST` in `app/guest/app.py`): a
  `maybe` is never in the gallery, feed, zip, or behind a signed image URL.
- "Not me" now also records a negative vector and re-matches, so dismissing a
  lookalike clears them from *other* photos too, not just the one dismissed.
- New: `rematch_event`/`rematch_guest`, and `python -m app.tools.rescan_faces` to
  backfill the quality columns for already-indexed photos.

**Measured on this Mac, 4 Dec 2026** (real engagement photo, dlib 20.0.1): 7
faces found, `height_px` 156-222, `det_score` +0.056 to +0.457, `sharpness`
768-1274. Two things follow, and both are why the two new gates ship **off**:
`det_score` on genuinely good faces goes as low as +0.06, so a naive 0.2 cutoff
would have discarded 4 of those 7 real faces; and event-photo `sharpness` is on
a completely different scale (hundreds to thousands) from the existing selfie
check's `60`, so that number must not be reused here. Part 5 sets both from data.
`SNAP_SELFIE_JITTERS=10` costs **+45ms** on a selfie (495ms -> 540ms at 1280px):
HOG detection dominates, not the descriptor, so this is comfortably inside T11's
measured selfie p95 lines and is not a regression.

**Bug found while writing the tests**: `_guest_vectors` originally read the
`Guest.vectors` relationship, whose collection is already cached by the time
"Not me" adds a negative and immediately re-matches -- so the negative was
silently ignored and the rematch did nothing. It now queries `guest_vectors`
directly. This is exactly the failure the "negative vector blocks a face" test
was asked for, and it only showed up because the test re-matched in the same
session the way the real route does.

**Migration note, important**: `init_db()` calls `create_all()`, which creates
missing *tables* but never adds a column to an existing one, and nothing ran
Alembic on startup -- so the live database had never been stamped (no
`alembic_version` row at all) and would have failed at query time with "no such
column", not at startup. The live database (420 photos, 3,070 faces, 539
matches) was backed up and brought up with
`alembic stamp 624c679569db && alembic upgrade head`: its 3 guests' selfie
vectors moved into `guest_vectors` and its 539 matches became `band="strong"`.
`init_db()` now *detects* this drift and raises with the exact commands instead
of failing later and more confusingly.

**Deliberately not done**: the spec line "Delete my data, Reset my link and purge
also delete `guest_vectors`" is applied to Delete-my-data and purge, but **not**
to Reset-my-link. Reset my link only issues a new token; deleting that guest's
vectors there would throw away their selfie and silently empty their gallery,
which is not what resetting a link means. Flagged rather than guessed.

## T8 relay deploy -- done, and four real bugs found by deploying it, 3 Dec 2026
The relay Worker from T8 had never actually been deployed (T8's own section
below says "done except the relay deploy"). Deploying it against a real
Cloudflare account and driving it from a real phone found **four separate bugs
that each broke guest access completely** -- none of which any unit test or the
relay's own vitest suite could have caught, because each one only exists at the
seam between the app, Cloudflare's edge, and a real browser.

**Deployed**: `snapmatch-relay` on the organiser's own free Cloudflare account,
KV namespace `29e00dad2e6a4021b766b57f829276f4` (id now in `relay/wrangler.toml`
-- an identifier, not a secret), reachable at
`https://snapmatch-relay.vijay-snapmatch.workers.dev`. `SNAP_RELAY_URL` must be
set when starting `app.run` or the dashboard falls back to the raw (changing)
trycloudflare address. Still **not** done: turning off Logpush/observability in
the Cloudflare dashboard (relay/README.md step 5 -- no code can do it).

**Bug 1: the app invented its own relay credentials, so every registration was
rejected.** `get_or_create_install_id`/`get_or_create_relay_secret` generated an
`install_id` and secret locally with `secrets.token_urlsafe` and never called
the relay's `POST /api/install`. But the relay only recognises pairs it issued
itself (`install:<id>` in its KV) and returns `401 unknown_install` for anything
else -- so no registration could ever have succeeded. Fixed: added
`_install_with_relay()` and `_ensure_relay_credentials()`; the handshake runs
once, lazily, only when a relay is configured, and the result is cached in
`settings`. With no relay configured the old local-generation path is kept, so
the existing "created once and persist" test still holds.

**Bug 2: Cloudflare's bot protection `403`'d the app before it reached the
Worker.** `*.workers.dev` rejects urllib's default User-Agent outright with
`error code: 1010` ("browser's signature could not be determined"). This is why
the failure first looked like an application-level `403 owned_by_another_install`
and not the `401` bug 1 would have produced. Fixed: `USER_AGENT` constant sent
on every relay request. Worth remembering generally -- `curl` passes this check
and urllib does not, so testing the relay with `curl` hides it.

**Bug 3 (the big one): the health check was killing healthy tunnels every ~35s.**
`_healthy()` fetched `<public tunnel url>/healthz` -- a DNS lookup plus a round
trip out to Cloudflare and back. macOS's resolver frequently cannot resolve a
freshly-created `*.trycloudflare.com` subdomain for minutes (`dig` succeeds,
`getaddrinfo` fails -- reproduced directly), so the check failed on a tunnel
that was working perfectly, hit `FAILURES_BEFORE_RESTART`, and `terminate()`d
it. The manager then requested a brand-new quick tunnel, with a new hostname,
and repeated. Confirmed from cloudflared's own log: `Initiating graceful
shutdown due to signal terminated` -- it was never crashing, we were killing it.
**This single bug caused both of the other symptoms chased for two days**: the
QR address changing every few seconds, and Cloudflare rate-limiting
(`429 quick tunnel provisioning failed`) quick-tunnel creation twice, which took
hours to clear. Fixed: cloudflared is now started with a pinned
`--metrics 127.0.0.1:<SNAP_TUNNEL_METRICS_PORT>` and `_healthy()` asks its own
`/ready` endpoint over localhost (`readyConnections > 0`) -- authoritative about
the thing we actually care about, with no DNS and no internet round trip.
Verified: same cloudflared PID and a green dot after 2 minutes, where before it
never went green at all. A `STARTUP_GRACE_SECONDS = 45` window was added too,
and kept: it is the right behaviour for a genuinely slow start even though the
localhost check made it no longer load-bearing.

**Bug 4: CORS made the relay show "offline" to every guest, always.** The
relay's `/e/<public_id>` page `fetch`es `<target>/healthz` from the *guest's*
browser, on the relay's origin, and calls `r.json()` on the result. `/healthz`
sent no `Access-Control-Allow-Origin`, so the browser blocked that read
unconditionally, the promise rejected, and the page fell through to "The photo
host is offline right now" **no matter how healthy the tunnel was**. Fixed by
setting `Access-Control-Allow-Origin: *` on that one route -- deliberately not
globally, since a blanket CORS policy would let any page cross-origin-read the
gallery API (doc 11 rule 4). The body is a fixed `{"ok": true}` and reveals
nothing about the event or its guests.

**Two smaller fixes found along the way**:
- The relay's checking page embedded the offline page's HTML -- including a
  literal `</script>` -- inside its own inline `<script>`. `JSON.stringify`
  escapes JSON, not HTML, so the browser's parser ended the script element early
  and rendered the rest of the JS source as visible text on the page. Now
  escaped to `<\/script>`.
- Tunnel restarts logged **nothing**: the `cloudflared process exited` branch had
  no log call, and cloudflared's own stdout was read only to regex out the URL
  and otherwise discarded. This is the main reason bug 3 took so long to find --
  the terminal showed a silent restart loop with zero errors. cloudflared's
  output is now relayed to the log, and the exit branch logs its return code.
  Both use `log.warning`, not `log.info`, because nothing in this app configures
  a logging handler and Python's default level is WARNING -- `log.info` would be
  silently dropped.

**Still unverified** (needs a venue/real guests, same as B8): a real guest
completing the selfie-to-gallery flow through the relay end to end. The relay
redirect, the tunnel, and a real phone reaching `/healthz` through the tunnel
have each been confirmed individually.

## T10 (Family test and threshold) -- blocked on real consent data, not done, 1 Dec 2026
T10's own task prompt is explicit: **"You: collect 15+ relatives' selfies and
200+ labelled photos with their consent."** That data (docs/16 D1) does not
exist anywhere in this repo or environment, and nothing here can create it --
it has to be real people's real, consented photos. `bench/accuracy_eval.py`
(written and smoke-tested in T7) is ready to run the moment
`bench/data/family/labels.csv` plus `selfies/` and `photos/` exist (see
`bench/README.md`'s layout, or pass `--data bench/data/family` to match
BUILD_PLAN's exact wording). Nothing else about T10 -- a chosen threshold, a
minimum selfie face size, a sharpness cutoff, the docs/16 precision/recall row
-- can be decided honestly without that real run. **Fabricating a threshold
recommendation from no data would be worse than leaving it undone.**

## T11 (Rehearsal and freeze) -- partially done, 1 Dec 2026
**What was run for real**: `bench/load_guests.py` profiles **M** (150 guests
over 5 min) and **Burst** (60 guests in 60s) against this Mac directly
(127.0.0.1) -- both pass every docs/16 B4 line with real numbers (0% errors, 0
`429`s, selfie p95 638ms/1,119ms, feed p95 under 3ms;
`bench/results/rehearsal-local-*-2026-12-01/`). This is real evidence the app
itself handles the load T11 asks for.

**What could not be run here**: T11's prompt says "through the real tunnel" --
this sandboxed environment's network cannot reliably resolve a
freshly-created `*.trycloudflare.com` subdomain (confirmed directly with
`curl`/`dig`, independent of any of this app's own code), so the
tunnel-specific half of the load test needs to run on the real wedding
laptop's real network, not here. The same applies to B8 (phone tests at a
venue-like hall) and "generate the final poster and table cards" -- O6/O8
already produce a poster and cards for any event (T6), but there is no real
wedding event with final branding entered yet to generate *the final* ones
from.

**What was written**: `docs/RUNBOOK.md` -- start-up steps, what to check before
guests arrive, and concrete recovery steps for every failure mode T11 names
(tunnel fails, laptop restarts/crashes, disk fills, venue has no internet/LAN
mode fallback), plus an after-the-event checklist. This needed no real data,
so it's fully done.

**Not done, and deliberately not done without being asked**: tagging
`v0.9-wedding`. docs/18's own roadmap ties that tag to the **20 Jan 2027 code
freeze** decision point, which hasn't arrived and isn't something to pre-empt
just because the code itself is far along -- that's a real milestone the user
should trigger explicitly when they're actually ready to stop making changes,
not something to do as a matter of course while working through the task list.

## T9 (Optional email) -- done except real Gmail delivery, 2 Dec 2026
Implements docs/14 "Email as an optional extra" end to end. SMTP settings
(host/port/user/password/from address/daily cap) live in the Setting table,
editable from a new section on `/dashboard/settings` (O9) with Gmail app
password help text and a "Send test" button (`app/mailer.py::send_test`) that
shows the real SMTP error inline rather than a generic failure. A blank
password field on save means "keep the one already stored", so the organiser
never has to re-paste it.

**The three email types** (`app/mailer.py`), all branded with the event's
accent colour and a plain-text part alongside the HTML: `send_confirm` (the
"right away" email docs/14 asks for -- now actually wired to fire the moment a
guest opts in on G4 or G8, which T4/T5 had deliberately left as a stub pending
this task), `send_new_photos` (already existed from T1, now logged and
cap-aware), and a new `send_reminder` ("3 days before the gallery closes",
driven by `Event.guest_view_until`, sent once per guest via a new
`mail_log` table rather than a boolean flag).

**Daily cap and implicit queue**: a new `mail_log` table (migration
`624c679569db`) records every email actually sent; `mailer.can_send_more_today`
checks it against the configured cap (default 400) before every send.
Matches whose email would have exceeded the cap are simply left unmarked
("notified") rather than dropped, so the next worker tick -- once the 24h
window has room again -- picks them right back up. No separate queue table
needed.

**One-click stop link**: every email's footer carries a signed
`/unsubscribe/<guest_id>` link (HMAC over the guest id, `app/mailer.py::
sign_unsubscribe`/`verify_unsubscribe`) that flips `email_opt_in` off with no
login step, matching docs/14's "every email has a one click stop emails link".
G8's email checkbox now actually calls a matching `POST /api/g/email-opt-out`
when unticked -- previously only the "tick to opt in" half was wired (a real
gap T5 left, now closed), so unticking silently did nothing server-side.

**Real privacy bug found and fixed while writing cascade-delete tests**:
`MailLog.to_email` is a copy of the guest's email address, but `MailLog` had
no ORM relationship from `Guest`, so deleting a guest ("Delete my data") or
purging an expired event did not cascade to their `mail_log` rows -- the email
address would have survived both of docs/14's own deletion guarantees. Fixed
by adding `Guest.mail_log` with `cascade="all, delete-orphan"` (Event already
cascades through Guest, so the retention-purge path is covered transitively).

**Verified live**: rendered and sent real emails through the no-SMTP-configured
`.eml` outbox fallback for all three types plus a test email, and inspected the
actual generated content -- correct accent colour, correct fragment-token
gallery link, working unsubscribe link, correct plain-text fallback. Confirmed
the daily cap blocks the 3rd send when the cap is 2, and that a 25-hour-old
log row correctly drops out of the 24h window. Confirmed the unsubscribe route
rejects a wrong signature (403) and flips `email_opt_in` off on a correct one.
11 new tests (`tests/test_email.py`) cover all of this plus the SMTP
settings/test-email routes and the cascade-delete fix. Found a fifth instance
of the same cross-test pollution bug class this session has hit repeatedly
(`MailLog` rows with no cleanup fixture inflating the daily cap count and
`already_sent` checks in later, unrelated tests) -- fixed with
`_clean_mail_log`, mirroring the by-now-established pattern.

**Deliberately not done, needs the user**: the "Done when" criterion ("a test
email arrives in your inbox, not spam") needs a real SMTP account -- most
realistically the user's own Gmail address with an app password, entered into
the new Settings page's form. Nothing in this environment can supply that
credential or receive a real inbound email to confirm spam-folder placement;
the `smtplib` + STARTTLS + login pattern itself is unchanged from the original
MVP project, which already proved this exact approach works against real
Gmail (see `../CLAUDE.md`'s own status notes).

## T8 (Internet access: tunnel, relay, LAN mode) -- done except the relay deploy, 1 Dec 2026
**Tunnel manager** (`app/tunnel.py`): starts cloudflared's free quick tunnel
(`scripts/fetch_cloudflared.py` downloads the right binary per OS into
`bin/`, gitignored), parses the `trycloudflare.com` address from its output,
health-checks through it every 10s, restarts after 3 consecutive failures, and
registers the address with a relay (signed `POST /api/register`) when one is
configured. `app/keepawake.py` runs `caffeinate -i -w <pid>` on macOS or
`SetThreadExecutionState` on Windows for the life of the process. Both are
wired into `app/run.py` (`SNAP_START_TUNNEL`, on by default).

**Relay** (`relay/`): a ~250-line Cloudflare Worker (`src/worker.js`,
`wrangler.toml`, `package.json`) implementing exactly the docs/15 spec table --
`POST /api/install` (rate limited per IP), `POST /api/register` (HMAC-signed,
rejects a stale timestamp, a non-trycloudflare target, or a `public_id` owned
by a different install; skips the KV write if the target is unchanged),
`GET /e/<public_id>` (stores/reads a `#g=` token against the relay's own
origin, health-checks the target, redirects or shows a 30s-retry offline
page), `POST /api/unregister`. Stores only event id, title, tunnel target and
install id -- no personal data. `relay/README.md` has the one-time deploy
steps (needs the user's own free Cloudflare account, `npx wrangler login` +
`kv namespace create` + `wrangler deploy`).

**LAN mode** (`app/network.py`): a new O9-equivalent settings page
(`/dashboard/settings`, linked from the nav) with a network-mode toggle
(Internet via relay / Local Wi-Fi only) and Wi-Fi SSID/password fields, stored
in the `Setting` table so they survive a restart without an env var. In LAN
mode, O4's event page shows two QRs side by side (join Wi-Fi via the
`WIFI:T:WPA;...` payload, then the LAN-IP guest link) instead of the usual QR.
`links.guest_link()`/`gallery_link()` now resolve the *effective* address
(LAN IP > relay > live tunnel address > `settings.base_url` fallback) instead
of a single static config value -- every admin route that builds a guest link
(QR, poster, cards, WhatsApp text, the dashboard page itself) was updated to
pass `db` through so this resolution actually has the context it needs.

**Relay fragment handoff**: docs/14 step 4 means a guest coming back through
the relay lands on `/e/<public_id>#g=<token>` (the relay's own redirect
target), not directly on `/g`. `guest-entry.js` now checks for that fragment
on load and immediately redirects to `/g#g=<token>` client side -- without
this, a returning guest would see G1's welcome screen again instead of their
gallery. O2's header link-health dot (Online/Starting/Offline/Local only) is
now wired to the real `TunnelManager`/network-mode state instead of a
hardcoded "Local only" placeholder.

**Real bug found live, not by a unit test**: the tunnel's own HTTPS health
check and relay registration calls failed every time with
`CERTIFICATE_VERIFY_FAILED` on this machine's Python build -- the exact same
"no trusted CA bundle wired up" issue `scripts/fetch_models.py` already had to
work around, just not yet applied to `urllib.request` calls added in this
task. Fixed with the same `certifi`-backed SSL context in `app/tunnel.py`.

**Verified live**: `scripts/fetch_cloudflared.py` downloaded and ran the real
`cloudflared` binary (`cloudflared version 2026.11.2`). A real quick tunnel was
started end to end multiple times -- `TunnelManager` correctly found the
printed URL and registered it, and after the SSL fix, a direct `curl` to the
tunnel's `/healthz` from this machine (bypassing Python entirely) returned
`200`/expected-502-with-nothing-behind-it as appropriate. Full automated
round-trip verification through `urllib` inside this sandboxed environment was
intermittent -- free quick tunnels have "no uptime guarantee" by Cloudflare's
own documentation, and this sandbox's network/DNS behaved inconsistently
between `curl`/`dig` and Python's resolver for the same freshly-created
subdomain. The restart-on-3-failures logic correctly detected and reacted to
this instability, which is exactly its job; it is not read as a code bug.
14 new unit tests (`tests/test_tunnel_and_network.py`) cover the pure logic
(URL regex, HMAC signing, Wi-Fi QR payload/escaping, LAN IP shape, settings
persistence, link resolution under every mode) without needing a live tunnel.
`relay/test/worker.test.js` (10 tests, via `@cloudflare/vitest-pool-workers`,
no Cloudflare account needed) passes for real: bad signature, wrong target
host, stale timestamp, ownership conflict, no-op-doesn't-rewrite, the event
page never stores or echoes a token value even when one is deliberately
planted in a query string, unknown-event offline page, and unregister.

**A fourth instance of the same cross-test pollution bug class** (T6 found two
already): the `Setting` table (now holding `network_mode`, `install_id`,
`relay_secret`, Wi-Fi credentials) is install-wide, so a test setting LAN mode
leaked into later unrelated tests asserting on `links.guest_link()`. Fixed
with `_clean_settings` (`tests/conftest.py`), mirroring `_clean_organiser`/
`_clean_events`/`_clean_rate_limits`.

**Deliberately not done, squarely the user's turn**: actually deploying the
relay (`npx wrangler login` + `kv namespace create` + `wrangler deploy`, all
in `relay/README.md`) needs the user's own free Cloudflare account -- nothing
in this repo can do that step. The full "Done when" (scan the QR on a real
phone on mobile data, kill cloudflared and watch it recover, confirm a saved
gallery still opens after a restart) needs a real phone and the user's own
network, not just this sandbox.

## T7 (Benchmarks) -- scripts done, real data still needed, 1 Dec 2026
Every script docs/16 asks for now exists under `bench/`: `bench_engine.py` (B1),
`bench_search.py` (B2), `bench_selfie.py` (B3), `load_guests.py` (B4),
`bench_e2e.py` (B5), `soak.py` (B6), `accuracy_eval.py` (B7), plus
`tests/test_recovery.py` (B9) and `tests/test_privacy.py` (B10). Each has
`--help`, prints a summary table, writes a CSV (B7 also an HTML report per
threshold) to `bench/results/<machine>-<date>/`, and records machine info via a
shared `bench/common.py`. `bench/README.md` has the data layout and a worked
example for each one.

**What could actually be run for real, and was**: B2 needs no external data
(it generates its own 100k synthetic vectors) -- 50k faces in 7.2ms on this Mac,
well under the 50ms pass line. B9 and B10 are real pytest files exercising the
actual app (disk-full refusal, corrupt/oversized file rejection, WAL integrity
after an uncommitted write, selfie bytes never touching disk or logs, signed-URL
tampering, cross-guest access, GPS/EXIF stripping, delete-my-data and retention
purge) -- 15 tests pass, 4 honestly `pytest.mark.skip`'d with a reason (tunnel/
relay needs T8, backup/restore needs T16, laptop-sleep is a manual check) rather
than faked.

**What could not yet be run for real**: B1 (engine speed), B3 (selfie latency),
B4 (guest load) and B5 (upload-to-guest latency) all need docs/16's D1 (2
selfies x 15-25 consenting people, 200-400 labelled event photos) or D2 (5,000+
JPEGs) -- neither exists in this repo (`bench/data/` is gitignored and empty).
Every one of these scripts was still run end-to-end as a smoke test against the
small committed `tests/fixtures/` (falls back automatically, printing a clear
"NOT representative" warning) to prove the scripts themselves work, catching one
real bug along the way (`bench/common.py::print_summary` assumed string keys and
crashed on `load_guests.py`'s integer HTTP status codes -- fixed). **The
capacity table in docs/16 is deliberately left at TBD**, with a dated status
note explaining exactly what's real vs. smoke-tested, rather than writing in
numbers from a 4-5 file sample as if they were a real capacity measurement.

**Deliberately not done in T7**: B6 (soak) and B8 (real phones at a venue) are
correctly not due yet per docs/16's own "When to run" table (B6: before each
release; B8: at the venue). B7 (accuracy) needs D1 with labels and is also
smoke-tested only. R2/R3 (a borrowed Windows/Intel machine and a low-end
machine) don't exist in this environment at all -- only R1 (this Mac) could be
measured even once real D1/D2 exist.

**Next step, squarely on the user**: drop 2,000+ JPEGs into
`bench/data/volume/` and set up `bench/data/faces/` (selfies + labelled event
photos) per `bench/README.md`, then re-run B1/B3/B4/B5 (and B7) for the real
numbers docs/16's capacity table needs.

## T6 (Organiser dashboard) -- done, 1 Dec 2026
O2 (events home), O3 (create/edit event), O4 (event dashboard), O5 (photos), O6
(guests) and O8 (share kit) are all rebuilt on the design system, replacing the
remaining v1-era markup (`dashboard.html`/`event.html`/`poster.html` had never
been touched since the T0 audit). O4's "Status" panel is htmx-driven
(`hx-get=".../status.html" hx-trigger="every 3s"`, docs/13's "refresh every 3s") --
the first real use of the vendored htmx, which T3 deliberately left unused until
this task.

**Import dedupe**: `app/importing.py` is the one shared path for bringing a photo
into an event -- the browser upload route, "Import from folder" (recursive,
`pathlib.rglob`) and "Watch a folder" all call `import_photo_bytes`, which skips a
file whose sha1 already exists for that event. `Photo.sha1` existed as a column
since T1 but was never populated or checked until now.

**Watch a folder**: a new `events.watch_folder` column (migration
`57cd67bc2f55`) plus `matching.scan_watch_folders()`, called from the worker loop
every 10s (docs/13 O5) alongside the existing 2s indexing tick. Re-scanning a
folder with nothing new imports 0 (same sha1 dedupe as above), so it is safe to
poll indefinitely.

**Processing rate and ETA** (`app/rate.py`): rather than a hardcoded
seconds-per-photo (docs/16 B5's formula input, not measured until T7), this
tracks actual completions in the running process directly -- a rolling window of
real timestamps gives "photos per minute" and `pending / rate` directly, which
already reflects however many pool workers are actually indexing right now. O4's
panel and the guest feed's `processing.eta_seconds` (left out in T5, pending a
real number) both use it now.

**O5 bulk actions**: hide/unhide/delete/retry, plus a new `Photo.hidden` flag
(migration `57cd67bc2f55`) for an organiser-side hide -- distinct from a guest's
own per-match "Not me" (`Match.hidden`) -- which the guest feed, signed image
route and gallery's `visible_matches` all now also check, so an organiser-hidden
photo disappears from every guest immediately. Filters (All/Processing/No
faces/Failed/From guests/Hidden) are server-side query variants
(`filtered_photos_query`), each filter's count shown on its own tab.

**Branding images** (O3 "Look"): cover photo and logo upload to
`event_dir/branding/{cover,logo}.jpg` (`storage.save_branding_image`), served
publicly at `/g-asset/<public_id>/<name>` (guest app, since the invite page itself
is public) -- this also means G1's cover-photo CSS and small top logo, left as an
unreachable, unused code path since T4 (`cover_photo` was always empty), are now
real. A live guest-welcome preview sits beside the O3 form as an iframe pointed at
the guest app's own `/e/<public_id>` -- simplified from "live as you type" to
"updates after you save" given the time budget; true per-keystroke live preview
would need either duplicating the guest template's rendering in JS or a
preview-specific endpoint, neither of which felt justified yet.

**Disk space**: `shutil.disk_usage` backs both O5's "almost full" banner (>=90%
used) and a hard upload refusal under 200MB free, so a genuinely full disk gets a
friendly message instead of a half-written file. O2's header also gets a CPU
meter (`os.getloadavg()`, gracefully omitted on platforms without it, i.e.
Windows) and the total cross-event pending count ("Queue N"); the link-health dot
always reads "Local only" since there is no tunnel yet (T8) -- update badge is
left out entirely, since there is no update mechanism to report on until T14.

**Two real bugs found live, both the same root cause this time**: O5's bulk
action bar (`.bulk-bar`) was visible immediately on page load despite its
`hidden` attribute, for the identical reason as T5's "new photos" pill --
`display: flex` declared directly on the class beats `hidden`'s default
`display: none` at equal CSS specificity. Having hit this exact bug twice now,
fixed it once and for all with a global `[hidden] { display: none !important; }`
rule in `app.css` rather than another one-off override, plus a regression test
guarding the rule itself (`test_hidden_attribute_css.py`) and a live Playwright
check that actually exercises it (`test_admin_playwright.py`).

**Verified live** three ways:
- `pytest -q`: `test_import_and_watch_folder.py` (exactly BUILD_PLAN T6's
  required list -- import dedupe, recursion, non-image rejection, missing-folder
  error, watch-folder import and re-scan dedupe, watch-folder off by default) and
  `test_admin_photos_and_guests.py` (upload dedupe over real HTTP, filters, bulk
  hide/delete, branding upload/fetch, every O3 field actually persists, guest
  delete, share-kit pages render). 70 tests pass total. Along the way, fixed a
  real cross-test pollution bug in the shared test suite itself: `_clean_events`
  (new autouse fixture, `tests/conftest.py`), mirroring `_clean_organiser` --
  without it, Photos left `pending` by one test silently inflated
  `process_pending()`'s global, unscoped queue count in a later, unrelated test.
- A scratch script rendering every new admin screen (O2/O3/O4/O5/O6/O8) at
  360/1280px, light/dark, with real seeded photos/guests -- this is what caught
  both `[hidden]` bugs above; neither showed up in pytest or in a quick
  click-through, only in an actual screenshot.
- The literal "Done when": created an event over real HTTP, imported 500 photos
  from a folder (1.3s for the import itself), then ran the real pool-backed
  `process_pending` loop against them and watched `status.json`'s `pending` count
  fall and `rate_per_minute`/`eta_seconds` populate with real numbers throughout
  -- not mocked, the same code path the dashboard's htmx panel polls.

**Deliberately not done in T6**: O7 (guest photos approval queue) is skipped --
it depends on G9/guest uploads, which do not exist in this codebase yet (same
reasoning T5 used to skip G9 itself). O9 (settings: SMTP test button, network
mode, backups) and O10 (system health, diagnostics) are separate, later tasks,
not part of T6's own screen list. The "shared album"/"guest upload
approval"/"guest upload on" toggles implied by docs/13 O3's "Guests" section are
left out of the edit form for the same reason -- building settings for a feature
that does not exist yet would be dead, misleading UI.

## T5 (In-app gallery G5-G8) -- done, 1 Dec 2026
The gallery is now entirely client-driven, matching docs/14's privacy design: `/g`
takes no path or query token at all (`app/guest/app.py::gallery_shell`) -- the
token lives only in the URL fragment (`#g=<token>`, never sent to any server) or
localStorage, and `app/static/js/gallery.js` does everything else through a new
`/api/g/*` JSON API authenticated by an `X-Guest-Token` header: `GET feed`,
`POST hide/<id>` and `unhide/<id>`, `GET hidden` (the "Not me" list), `POST
reset-link`, `POST email`, `POST delete`, `GET zip`. `links.gallery_link()` now
returns the fragment form, and `app/mailer.py`'s own copy of the old path-based URL
(a real dangling bug this surfaced -- it still pointed at the route T5 just
removed) was fixed to delegate to `links.gallery_link()` instead of duplicating
the URL shape a second time.

**Signed image URLs** (`app/signing.py`): HMAC-SHA256 over photo id, variant,
guest id and a day number (today or yesterday, so a URL handed out just before
midnight still works a few seconds into the next day), per docs/14. `GET
/i/<photo_id>/<variant>` needs no session or header -- just the signature -- so a
plain `<img src>` works, but still separately checks the match exists and is not
hidden, so hiding a photo or deleting a guest's data revokes access immediately
even before the signature would naturally expire. Responses carry `Cache-Control:
private, max-age=86400` and `Referrer-Policy: no-referrer`.

**Feed API**: `Photo.seq`/`Match.seq` (declared but inert since T1) are now
populated by `app/seq.py` -- an in-memory per-event counter, lazily seeded from
the real `max(seq)` in the database, which is enough given one writer process
(docs/11 rule 4) and avoids a migration. `GET /api/g/feed?since=<seq>` answers
with items newer than the cursor, an ETag over `(guest id, max seq, total)` for
304s, and a `processing.pending` count (the real rate/ETA formula is docs/16
B5/T7's job -- the banner today just shows the raw pending count once it is over
50, not a time estimate).

**Image sizes** changed to the docs/14 table (web 1600px q82, thumb 400px q75; was
2048/480 inherited from v1). `scripts/regenerate_variants.py` is the one-off
command for an existing install's already-uploaded photos (re-derives web/thumb
from each stored original at the new sizes; nothing to run yet here since there is
no real install, but it is what T6/packaging work would need to run after this
change on an install that already has photos).

**Zip downloads** (`GET /api/g/zip?size=web|original`): streamed incrementally as
each photo is written into the archive (`ZIP_STORED`, no temp files, per docs/14),
capped at 2 concurrent builds process-wide (`_zip_active`/`_zip_lock` in
`app/guest/app.py`) -- a third request gets `202 {"status": "waiting", "position":
N}` rather than piling up unbounded work, and `gallery.js` polls until a slot
frees up, showing "Preparing, you are number N".

**G6 viewer**: swipe (touch events on the stage), native pinch-zoom, Download,
Share (Web Share API with the actual file where `navigator.canShare` allows it,
falling back to copying the gallery link), and "Not me" (hides immediately with
an undo toast rather than a blocking confirm dialog -- doc 13's "asks once" intent
satisfied with less friction). **Real bug found and fixed via a live Playwright
check, not caught by any unit test**: the viewer's close button and counter sat
behind the full-bleed stage `<img>` -- both were `position: absolute` with no
`z-index`, so DOM order (the image painting last) put it on top and silently ate
every click on the close button, even though it was visibly rendered. Fixed with
`z-index: 1` on `.photo-viewer .close`/`.counter` in `app.css`; a regression test
now explicitly clicks `#viewerClose` and asserts the viewer actually closes.

**Also found and fixed via live screenshots, not by reading the code**: the "N new
photos" pill used `display: flex` directly on its own class, which (per the same
specificity rule T3 already had to work around once for `.photo-viewer`) silently
overrides the `hidden` attribute's default `display: none` -- so the pill was
rendering, un-hidden, with its raw `{count} new photos` placeholder text, on every
page load regardless of whether there was anything new. Fixed with an explicit
`.new-pill[hidden] { display: none; }` rule, the same pattern already used for
`.photo-viewer`/`.sheet-backdrop`. Also added the `bookmark` icon to
`app/static/icons.svg`, missing from T3's sprite but used by the new Save Link
buttons (rendered as an invisible empty button until added).

**G8 settings**: language toggle, Not-me list with restore, Reset my link (new
token, old one invalidated immediately, response carries the replacement since
there is no other way the client could learn it), email opt-in (only shown when
`event.delivery_email` is on), Delete my data (confirm sheet, same semantics as
before: removes the guest row and cascades to matches).

**Verified live** three ways:
- `pytest -q`: `tests/test_gallery_feed.py` -- exactly the test list BUILD_PLAN's
  T5 prompt asked for (feed cursor, 304, signature tampering, hidden photos
  excluded, reset link kills the old token, zip contents), plus
  `tests/test_guest_flow.py` updated for the new shell/API shape. 57 tests pass
  total, no regressions.
- `tests/test_gallery_playwright.py`: a real `uvicorn` server (not `TestClient`)
  driven by headless Chromium at 360px -- grid renders real matches, the viewer
  opens and its close button actually closes it, "Not me" hides a photo with an
  undo toast, the download-all sheet streams a real zip through Playwright's
  download interception, an unknown token shows the "gone" state, and -- the
  literal T5 "Done when" criterion -- **a photo added to the database while the
  gallery is already open appears in the grid within the poll interval, with no
  reload**.
- `scripts/screenshots.py` plus an ad hoc scratch script seeding real matches:
  360/1280px, light/dark, for the empty-state gallery, a populated grid, the
  viewer, and every bottom sheet (menu, settings, download) -- this is what
  caught both CSS bugs above; a unit or even a basic Playwright click-through
  would not have shown either visually.

**Deliberately not done in T5** (G9 add-your-photos is explicitly skipped per the
BUILD_PLAN T5 prompt: "If guest uploads (docs/09) exist, restyle them into G9; if
not, skip for now" -- no guest-upload route exists anywhere in this codebase, only
the `source` column's unused `"guest"`/`"watch_folder"` values, so there is
nothing to restyle yet; that is T6+/doc 09's own build, not a T5 regression). The
feed's `processing.eta_seconds` from the docs/14 example payload is not sent --
only `pending` -- since a real ETA needs docs/16 B5's measured formula (T7), not a
guess; showing a wrong number felt worse than a plain pending count. Image
variants are not actually regenerated for any installed data since there is none
yet; `scripts/regenerate_variants.py` exists for when T6+ needs it.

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
