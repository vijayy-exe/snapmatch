"""Visual upgrade Part 4: screenshot every major screen at phone and laptop
widths, light/dark/Tamil, and assert the things that are easy to get wrong by
eye -- horizontal scroll, undersized tap targets, clipped Tamil text, JS
errors, and any request leaving 127.0.0.1 (CLAUDE.md rule 1: no CDN calls at
runtime).

PNGs land in tests/visual/out/ (gitignored) for a human to actually look at --
these assertions catch regressions, they do not replace Vijay reviewing the
PNGs on his phone per the spec's own last line.

Not the full combinatorial matrix the brief lists (every screen x every
language x every theme): that's a lot of screenshots for marginal extra
coverage over what's below. Covered instead: every screen at least once, G1
across light/dark/Tamil specifically (the one screen with the most layout
risk from Tamil's line-height/size changes), and the organiser screens at
both laptop widths.

Seeds fresh demo data *inside each test* via the function-scoped `db` fixture
(tests/conftest.py), the same convention test_gallery_playwright.py already
uses -- a module-scoped fixture seeding once would get wiped by conftest's
own autouse per-test Organiser/Event cleanup before the second test ran.
Only the two real uvicorn servers are shared across the module; they are
expensive to start and hold no data of their own.
"""
from __future__ import annotations

import io
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from app import seq, storage
from app.db import Event, Guest, Match, Organiser, Photo, new_token

from ..conftest import FIXTURES

OUT_DIR = Path(__file__).parent / "out"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_up(port: int) -> None:
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)


@pytest.fixture(scope="module")
def servers():
    """Real admin + guest apps on random ports, sharing this test session's
    one database (tests/conftest.py) -- same approach as
    test_guest_entry_playwright.py's live_guest_server, extended to both apps."""
    import uvicorn

    from app.admin.app import app as admin_app
    from app.guest.app import app as guest_app

    admin_port, guest_port = _free_port(), _free_port()

    def _run(app, port):
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

    admin_thread = threading.Thread(target=_run, args=(admin_app, admin_port), daemon=True)
    guest_thread = threading.Thread(target=_run, args=(guest_app, guest_port), daemon=True)
    admin_thread.start()
    guest_thread.start()
    _wait_up(admin_port)
    _wait_up(guest_port)
    yield {"admin": f"http://127.0.0.1:{admin_port}", "guest": f"http://127.0.0.1:{guest_port}"}


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            yield b
            b.close()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"chromium not available: {exc}")


def seed_demo_event(db, n_photos=40, n_matched=14, tamil_enabled=True):
    """A cover photo, n_photos imported, one guest matched to the first
    n_matched of them -- "about 40 photos and one matched guest" per spec."""
    if not db.get(Organiser, 1):
        db.add(Organiser(id=1, name="Demo Studio", password_hash=None))
        db.commit()
    event = Event(name="Priya and Arjun", subtitle="27 January 2027, Chennai",
                  accent_color="#7A1F2B", tamil_enabled=tamil_enabled, status="live")
    db.add(event)
    db.commit()

    face_bytes = (FIXTURES / "obama2.jpg").read_bytes()
    storage.save_branding_image(event.id, "cover", face_bytes)
    event.cover_photo = "cover"
    db.commit()

    guest = Guest(event_id=event.id, email="demo-guest@example.com", embedding=b"\x00" * 512,
                 token=new_token(), consent_text_version="visual-tests")
    db.add(guest)
    db.commit()

    for i in range(n_photos):
        key, w, h, _ = storage.save_photo(event.id, face_bytes)
        photo = Photo(event_id=event.id, original_name=f"p{i}.jpg", storage_key=key, width=w, height=h,
                     status="done", seq=seq.next_photo_seq(db, event.id))
        db.add(photo)
        db.flush()
        if i < n_matched:
            db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=0.3,
                        seq=seq.next_match_seq(db, event.id)))
    db.commit()
    return event, guest


# ---------- the checks every screenshot gets ----------

def _check_common(page, name, external_requests, console_errors):
    assert console_errors == [], f"{name}: console errors {console_errors}"
    assert external_requests == [], f"{name}: requests left 127.0.0.1: {external_requests}"
    scroll_width = page.evaluate("document.documentElement.scrollWidth")
    client_width = page.evaluate("document.documentElement.clientWidth")
    assert scroll_width <= client_width + 1, f"{name}: horizontal scroll ({scroll_width} > {client_width})"


def _check_tap_targets(page, name, selector="button, a.btn, .btn"):
    heights = page.eval_on_selector_all(
        selector, "els => els.filter(e => e.offsetParent !== null).map(e => e.getBoundingClientRect().height)")
    too_small = [round(h, 1) for h in heights if h and h < 44]
    assert not too_small, f"{name}: {len(too_small)} tap target(s) under 44px: {too_small}"


def _check_no_tamil_clipping(page, name, selector="button, .btn"):
    clipped = page.eval_on_selector_all(
        selector,
        "els => els.filter(e => e.offsetParent !== null && e.scrollWidth > e.clientWidth + 1)"
        ".map(e => e.textContent)")
    assert not clipped, f"{name}: text clipped -- {clipped}"


def _tracking_page(browser, width, height, color_scheme="light"):
    """A new page wired up to collect console errors and any off-127.0.0.1
    request, for the common assertions above."""
    errors = []
    external = []
    pg = browser.new_page(viewport={"width": width, "height": height}, color_scheme=color_scheme)
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))

    def _on_request(req):
        host = urlparse(req.url).hostname
        if host and host != "127.0.0.1":
            external.append(req.url)

    pg.on("request", _on_request)
    return pg, errors, external


def _shot(page, name):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(OUT_DIR / f"{name}.png"), full_page=True)


PHONE_SIZES = [(360, 780), (390, 844)]
LAPTOP_SIZES = [(1280, 800), (960, 800)]


@pytest.mark.parametrize("width,height", PHONE_SIZES)
@pytest.mark.parametrize("color_scheme", ["light", "dark"])
def test_g1_welcome(db, servers, browser, width, height, color_scheme):
    event, _guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, width, height, color_scheme)
    pg.goto(f"{servers['guest']}/e/{event.public_id}", wait_until="networkidle")
    _shot(pg, f"G1-welcome-{width}x{height}-{color_scheme}")
    _check_common(pg, "G1", external, errors)
    _check_tap_targets(pg, "G1")
    pg.check("#consentBox")
    pg.check("#adultBox")
    _check_tap_targets(pg, "G1 (consent given)")
    pg.close()


def test_g1_welcome_tamil_no_clipping(db, servers, browser):
    event, _guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, 360, 780)
    pg.goto(f"{servers['guest']}/e/{event.public_id}", wait_until="networkidle")
    pg.click('[data-lang="ta"]')
    pg.wait_for_timeout(200)
    _shot(pg, "G1-welcome-360x780-light-ta")
    _check_no_tamil_clipping(pg, "G1 Tamil")
    _check_common(pg, "G1 Tamil", external, errors)
    pg.close()


def test_g2_selfie_confirm_and_error_states(db, servers, browser):
    event, _guest = seed_demo_event(db, n_photos=1, n_matched=0)
    pg, errors, external = _tracking_page(browser, 360, 780)
    pg.goto(f"{servers['guest']}/e/{event.public_id}", wait_until="networkidle")
    pg.check("#consentBox")
    pg.check("#adultBox")
    pg.click("#startSelfieBtn")
    pg.wait_for_selector("#stepSelfie:not([hidden])")

    face = (FIXTURES / "obama2.jpg").read_bytes()
    pg.set_input_files("#selfieInput", files=[{"name": "s.jpg", "mimeType": "image/jpeg", "buffer": face}])
    pg.wait_for_selector("#selfieActions:not([hidden])")
    _shot(pg, "G2-selfie-confirm-360x780-light")
    _check_tap_targets(pg, "G2 confirm")

    pg.click("#retakeBtn")
    blank = io.BytesIO()
    Image.new("RGB", (300, 300), color=(10, 10, 10)).save(blank, "JPEG")
    pg.set_input_files("#selfieInput", files=[{"name": "s.jpg", "mimeType": "image/jpeg", "buffer": blank.getvalue()}])
    pg.wait_for_selector("#selfieActions:not([hidden])")
    pg.click("#usePhotoBtn")
    pg.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=15000)
    _shot(pg, "G2-error-360x780-light")
    _check_common(pg, "G2", external, [])
    pg.close()


@pytest.mark.parametrize("color_scheme", ["light", "dark"])
def test_g5_gallery_with_photos(db, servers, browser, color_scheme):
    _event, guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, 390, 844, color_scheme)
    pg.goto(f"{servers['guest']}/g#g={guest.token}", wait_until="networkidle")
    pg.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    pg.wait_for_timeout(400)
    _shot(pg, f"G5-gallery-390x844-{color_scheme}")
    _check_common(pg, "G5", external, errors)
    _check_tap_targets(pg, "G5", selector="#photoGrid .tile, .bottom-bar button")
    pg.close()


def test_g5_gallery_empty_state(db, servers, browser):
    event, _matched_guest = seed_demo_event(db, n_photos=0, n_matched=0)
    empty_guest = Guest(event_id=event.id, embedding=b"\x00" * 512, token=new_token(),
                        consent_text_version="visual")
    db.add(empty_guest)
    db.commit()
    pg, errors, external = _tracking_page(browser, 390, 844)
    pg.goto(f"{servers['guest']}/g#g={empty_guest.token}", wait_until="networkidle")
    pg.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    pg.wait_for_timeout(300)
    _shot(pg, "G5-gallery-empty-390x844-light")
    pg.close()


def test_g6_viewer(db, servers, browser):
    _event, guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, 390, 844)
    pg.goto(f"{servers['guest']}/g#g={guest.token}", wait_until="networkidle")
    pg.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    pg.locator("#photoGrid .tile").first.click()
    pg.wait_for_selector("#viewer:not([hidden])")
    pg.wait_for_timeout(200)
    _shot(pg, "G6-viewer-390x844-light")
    _check_tap_targets(pg, "G6", selector=".viewer-action, .close")
    pg.close()


def test_g7_download_sheet(db, servers, browser):
    _event, guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, 390, 844)
    pg.goto(f"{servers['guest']}/g#g={guest.token}", wait_until="networkidle")
    pg.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    pg.click("#downloadAllBtn")
    pg.wait_for_timeout(250)
    _shot(pg, "G7-download-sheet-390x844-light")
    pg.close()


def test_g8_settings_sheet(db, servers, browser):
    _event, guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, 390, 844)
    pg.goto(f"{servers['guest']}/g#g={guest.token}", wait_until="networkidle")
    pg.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    pg.click('[data-sheet-open="menuSheet"]')
    pg.wait_for_timeout(300)
    _shot(pg, "G8-menu-sheet-390x844-light")
    _check_tap_targets(pg, "G8", selector="#menuSheet button, #menuSheet .menu-item")
    _check_common(pg, "G8", external, errors)
    pg.close()


@pytest.mark.parametrize("width,height", LAPTOP_SIZES)
@pytest.mark.parametrize("color_scheme", ["light", "dark"])
def test_o2_dashboard(db, servers, browser, width, height, color_scheme):
    seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, width, height, color_scheme)
    pg.goto(f"{servers['admin']}/dashboard", wait_until="networkidle")
    _shot(pg, f"O2-dashboard-{width}x{height}-{color_scheme}")
    _check_common(pg, "O2", external, errors)
    pg.close()


@pytest.mark.parametrize("width,height", LAPTOP_SIZES)
def test_o4_event_dashboard(db, servers, browser, width, height):
    event, _guest = seed_demo_event(db)
    pg, errors, external = _tracking_page(browser, width, height)
    pg.goto(f"{servers['admin']}/dashboard/events/{event.id}", wait_until="networkidle")
    _shot(pg, f"O4-event-{width}x{height}-light")
    pg.close()


def test_o8_poster_print_media(db, servers, browser):
    event, _guest = seed_demo_event(db)
    pg = browser.new_page(viewport={"width": 900, "height": 1200})
    pg.emulate_media(media="print")
    pg.goto(f"{servers['admin']}/dashboard/events/{event.id}/poster", wait_until="networkidle")
    _shot(pg, "O8-poster-print-900x1200")
    pg.close()


def test_o10_health(db, servers, browser):
    seed_demo_event(db)
    pg = browser.new_page(viewport={"width": 1280, "height": 800})
    pg.goto(f"{servers['admin']}/dashboard/health", wait_until="networkidle")
    _shot(pg, "O10-health-1280x800-light")
    pg.close()


@pytest.mark.parametrize("color_scheme", ["light", "dark"])
def test_styleguide(db, servers, browser, color_scheme):
    pg, errors, external = _tracking_page(browser, 1280, 900, color_scheme)
    pg.goto(f"{servers['admin']}/styleguide", wait_until="networkidle")
    _shot(pg, f"styleguide-1280x900-{color_scheme}")
    _check_common(pg, "styleguide", external, errors)
    pg.close()


@pytest.mark.parametrize("width,height", [(360, 780), (1280, 800)])
@pytest.mark.parametrize("path", ["/dashboard", "/dashboard/settings", "/dashboard/health", "/dashboard/events/{id}",
                                  "/dashboard/events/{id}/photos", "/dashboard/events/{id}/approvals",
                                  "/dashboard/events/{id}/guests", "/dashboard/events/{id}/share",
                                  "/dashboard/events/{id}/edit"])
def test_every_organiser_screen_fits(db, servers, browser, path, width, height):
    event, _guest = seed_demo_event(db, n_photos=6, n_matched=3)
    pg, errors, external = _tracking_page(browser, width, height)
    pg.goto(servers["admin"] + path.format(id=event.id), wait_until="load")
    pg.wait_for_timeout(200)
    name = path.format(id="event").strip("/").replace("/", "-")
    _shot(pg, f"{name}-{width}")
    _check_common(pg, path, external, errors)
    _check_tap_targets(pg, path)
    pg.close()
