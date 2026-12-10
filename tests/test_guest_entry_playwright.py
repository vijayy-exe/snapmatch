"""Playwright, live-server coverage of guest entry G1-G4 at 360 px (T4 BUILD_PLAN:
"Test with Playwright at 360 px including each error code from T2").

Starts a real uvicorn guest app on a random port (like scripts/screenshots.py) since
TestClient alone cannot run client-side JS (consent gating, resize, fetch, i18n).
Skipped automatically if Playwright's chromium browser isn't installed locally.
"""
from __future__ import annotations

import io
import os
import socket
import threading
import time

import pytest
from PIL import Image

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from .conftest import FIXTURES, make_event, make_organiser  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_guest_server():
    import uvicorn

    from app.guest.app import app as guest_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(guest_app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            yield b
            b.close()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"chromium not available: {exc}")


@pytest.fixture()
def page(browser):
    pg = browser.new_page(viewport={"width": 360, "height": 800})
    yield pg
    pg.close()


def _event_url(db, live_guest_server, **kwargs):
    make_organiser(db)
    kwargs.setdefault("guests_open", True)
    event = make_event(db, **kwargs)
    return f"{live_guest_server}/e/{event.public_id}"


def _accept_consent_and_start(page):
    page.check("#consentBox")
    page.check("#adultBox")
    page.click("#startSelfieBtn")
    page.wait_for_selector("#stepSelfie:not([hidden])")


def _submit_image_bytes(page, data: bytes) -> None:
    page.set_input_files("#selfieInput", files=[{"name": "s.jpg", "mimeType": "image/jpeg", "buffer": data}])
    page.wait_for_selector("#selfieActions:not([hidden])")
    page.click("#usePhotoBtn")


@pytest.mark.parametrize(
    "fixture_name,make_bytes,expected_copy",
    [
        ("blank", lambda: _blank_jpeg(), "We could not see a face"),
        ("two_people.jpg", None, "more than one face"),
    ],
)
def test_g2_error_shows_right_copy(db, live_guest_server, page, fixture_name, make_bytes, expected_copy):
    url = _event_url(db, live_guest_server)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    data = make_bytes() if make_bytes else (FIXTURES / fixture_name).read_bytes()
    _submit_image_bytes(page, data)
    page.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=15000)
    assert expected_copy in page.inner_text("#selfieErrorBanner")
    # the error state returns the guest to G2, selfie frame still usable
    assert page.is_hidden("#stepFinding")


def _blank_jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (300, 300), color=(10, 10, 10)).save(buf, "JPEG")
    return buf.getvalue()


def test_g2_too_small_face_shows_right_copy(db, live_guest_server, page):
    url = _event_url(db, live_guest_server)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    img = Image.open(FIXTURES / "obama2.jpg").convert("RGB")
    small = img.resize((img.width // 8, img.height // 8))
    buf = io.BytesIO()
    small.save(buf, "JPEG")
    _submit_image_bytes(page, buf.getvalue())
    page.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=15000)
    text = page.inner_text("#selfieErrorBanner")
    assert "closer to the camera" in text or "could not see a face" in text


def test_g1_to_gallery_happy_path(db, live_guest_server, page):
    """Phase 1 part 3: a successful selfie goes straight to the photos.

    This used to wait for the "Keep your gallery" sheet, which was the old G4
    step -- there is deliberately no link page and no tap in between any more, so
    what this asserts now is that the browser actually ends up at the gallery.
    """
    url = _event_url(db, live_guest_server)
    page.goto(url, wait_until="networkidle")
    assert page.is_disabled("#startSelfieBtn")
    _accept_consent_and_start(page)
    _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
    page.wait_for_url("**/g#g=*", timeout=20000)
    # The token travels in the fragment, never in the path or query (docs/14).
    assert "#g=" in page.url
    assert "?g=" not in page.url


def test_g1_event_closed_shows_banner(db, live_guest_server, page):
    url = _event_url(db, live_guest_server, guests_open=False)
    page.goto(url, wait_until="networkidle")
    assert "no longer taking new guests" in page.inner_text("body")


def test_g1_pin_gates_the_start_button_and_wrong_pin_shows_right_copy(db, live_guest_server, page):
    # T19 (docs/17): client-side gating (the button must stay disabled until a
    # 4-digit PIN is typed) is only observable with real JS, same reasoning as
    # the consent-box gating this file already covers elsewhere.
    url = _event_url(db, live_guest_server, pin_enabled=True, guest_pin="1234")
    page.goto(url, wait_until="networkidle")
    page.check("#consentBox")
    page.check("#adultBox")
    assert page.is_disabled("#startSelfieBtn")  # PIN not typed yet

    page.fill("#pinInput", "000")  # only 3 digits
    assert page.is_disabled("#startSelfieBtn")

    page.fill("#pinInput", "0000")  # wrong, but 4 digits -- button should enable
    assert not page.is_disabled("#startSelfieBtn")
    page.click("#startSelfieBtn")
    page.wait_for_selector("#stepSelfie:not([hidden])")
    _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
    page.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=15000)
    assert "PIN is not right" in page.inner_text("#selfieErrorBanner")


def test_g1_tamil_toggle_renders_real_tamil_text(db, live_guest_server, page):
    # T17: a real browser, not just the key-parity/placeholder checks in
    # tests/test_i18n.py -- catches anything only visible once the JSON actually
    # reaches the page and data-i18n spans get filled (mis-escaped quotes, a stray
    # literal {placeholder}, the toggle button itself not being wired up).
    url = _event_url(db, live_guest_server, tamil_enabled=True)
    page.goto(url, wait_until="networkidle")
    assert "Take a selfie" in page.inner_text("body")
    page.click('[data-lang="ta"]')
    body_text = page.inner_text("body")
    assert "செல்ஃபி எடுங்கள்" in body_text
    assert "Take a selfie" not in body_text  # toggle actually switched, not just appended
