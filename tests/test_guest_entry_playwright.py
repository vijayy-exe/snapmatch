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
def playwright_instance():
    # One sync_playwright() context shared by every browser fixture below --
    # Playwright's sync API cannot have two of these open at once in the same
    # thread/process, which nesting a second `with sync_playwright()` (one per
    # browser fixture) ran straight into.
    try:
        with sync_playwright() as p:
            yield p
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"playwright not available: {exc}")


@pytest.fixture(scope="module")
def browser(playwright_instance):
    # SNAP_TEST_ENGINE=webkit (Safari on iPhone) or firefox runs the same tests there.
    b = getattr(playwright_instance, os.environ.get("SNAP_TEST_ENGINE", "chromium")).launch()
    yield b
    b.close()


@pytest.fixture()
def page(browser):
    pg = browser.new_page(viewport={"width": 360, "height": 800})
    yield pg
    pg.close()


@pytest.fixture(scope="module")
def camera_browser(playwright_instance):
    # Separate from `browser`: Chromium's fake video/UI flags are the only way
    # to exercise the live-camera path (visual upgrade Part 2.2) without a real
    # webcam -- `getUserMedia` resolves against a synthetic test-pattern feed
    # instead of rejecting/hanging, same technique Chromium's own test suite uses.
    b = playwright_instance.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    yield b
    b.close()


@pytest.fixture()
def camera_page(camera_browser):
    pg = camera_browser.new_page(viewport={"width": 360, "height": 800})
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


def test_g2_live_camera_shows_oval_guide_and_circular_confirm(db, live_guest_server, camera_page):
    # Part 2.2 ([NOW, careful]): the live camera path used to submit immediately
    # on capture with no review step -- it now shows the same circular confirm
    # UI as the file-input fallback. Frame count/averaging/the API call itself
    # are untouched (asserted by the existing happy-path test still passing).
    url = _event_url(db, live_guest_server)
    camera_page.goto(url, wait_until="networkidle")
    camera_page.check("#consentBox")
    camera_page.check("#adultBox")
    camera_page.click("#startSelfieBtn")
    camera_page.wait_for_selector("#cameraActions:not([hidden])", timeout=5000)
    assert camera_page.is_visible("#selfieOvalMask")  # oval guide shown over the live feed

    camera_page.click("#captureBtn")
    camera_page.wait_for_selector("#selfieActions:not([hidden])", timeout=8000)
    # Confirm step: a circular preview with Retake/Use, camera UI gone.
    assert camera_page.is_hidden("#cameraActions")
    assert "confirming" in (camera_page.get_attribute("#stepSelfie", "class") or "")
    assert camera_page.is_visible("#retakeBtn")
    assert camera_page.is_visible("#usePhotoBtn")


def test_g2_retake_discards_the_capture_and_restarts_the_camera(db, live_guest_server, camera_page):
    url = _event_url(db, live_guest_server)
    camera_page.goto(url, wait_until="networkidle")
    camera_page.check("#consentBox")
    camera_page.check("#adultBox")
    camera_page.click("#startSelfieBtn")
    camera_page.wait_for_selector("#cameraActions:not([hidden])", timeout=5000)
    camera_page.click("#captureBtn")
    camera_page.wait_for_selector("#selfieActions:not([hidden])", timeout=8000)

    camera_page.click("#retakeBtn")
    camera_page.wait_for_selector("#cameraActions:not([hidden])", timeout=5000)
    assert "confirming" not in (camera_page.get_attribute("#stepSelfie", "class") or "")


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


def test_g2_camera_refused_falls_back_to_the_phones_camera_app(db, live_guest_server, page):
    """A guest who presses "Don't allow" (getUserMedia rejects) can still tap the frame:
    the file input opens the phone's own camera (capture="user"), and that selfie works."""
    url = _event_url(db, live_guest_server)
    page.add_init_script("""
      if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia =
        () => Promise.reject(new DOMException("denied", "NotAllowedError"));
    """)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    assert page.locator("#selfieVideo").is_hidden()
    assert page.get_attribute("#selfieInput", "capture") == "user"
    with page.expect_file_chooser(timeout=5000) as chooser:
        page.click("#selfiePick")
    chooser.value.set_files(files=[{"name": "s.jpg", "mimeType": "image/jpeg",
                                    "buffer": (FIXTURES / "obama.jpg").read_bytes()}])
    page.wait_for_selector("#selfieActions:not([hidden])")


def test_g2_one_dropped_upload_is_sent_again_by_itself(db, live_guest_server, page):
    """Weak 4G: the first send is cut off. The page sends the same selfie again by itself
    (same submission id) and reaches the gallery, with nothing for the guest to do."""
    url = _event_url(db, live_guest_server)
    state = {"n": 0, "ids": []}

    def cut_first(route):
        state["n"] += 1
        state["ids"].append(route.request.post_data_buffer.count(b"submission_id"))
        if state["n"] == 1:
            route.abort("connectionreset")
        else:
            route.continue_()
    page.route("**/api/e/*/selfie", cut_first)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
    page.wait_for_url("**/g#g=*", timeout=30000)
    assert state["n"] == 2
    assert state["ids"] == [1, 1]  # both tries carried the submission id


def test_g2_dropped_upload_says_so_and_the_retry_works(db, live_guest_server, page):
    """Every automatic try is cut off: the guest sees "Could not send", and sending again
    (same selfie) reaches the gallery."""
    url = _event_url(db, live_guest_server)
    state = {"n": 0}

    def cut_first_three(route):
        state["n"] += 1
        if state["n"] <= 3:
            route.abort("connectionreset")
        else:
            route.continue_()
    page.route("**/api/e/*/selfie", cut_first_three)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    data = (FIXTURES / "obama2.jpg").read_bytes()
    _submit_image_bytes(page, data)
    page.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=30000)
    assert "Could not send" in page.inner_text("#selfieErrorBanner")
    assert state["n"] == 3
    _submit_image_bytes(page, data)
    page.wait_for_url("**/g#g=*", timeout=20000)
    assert state["n"] == 4


def test_g2_stalled_upload_gives_up_with_a_message(db, live_guest_server, page):
    url = _event_url(db, live_guest_server)
    page.add_init_script("window.SNAP_SEND_TIMEOUT_MS = 3000;")
    page.route("**/api/e/*/selfie", lambda route: None)  # never answers
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
    page.wait_for_selector("#selfieErrorBanner:not([hidden])", timeout=15000)
    assert "Could not send" in page.inner_text("#selfieErrorBanner")


def test_g2_works_on_slow_3g(db, live_guest_server, browser):
    """About 400 kbit/s up, 400 ms latency (Chrome's "Slow 3G"): the selfie still gets through."""
    if browser.browser_type.name != "chromium":
        pytest.skip("network throttling uses Chrome's DevTools protocol")
    ctx = browser.new_context(viewport={"width": 360, "height": 740})
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 400,
             "downloadThroughput": 500 * 1024 / 8, "uploadThroughput": 400 * 1024 / 8})
    try:
        url = _event_url(db, live_guest_server)
        t0 = time.time()
        page.goto(url, wait_until="load", timeout=60000)
        _accept_consent_and_start(page)
        _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
        page.wait_for_url("**/g#g=*", timeout=60000)
        assert time.time() - t0 < 60
    finally:
        ctx.close()


def test_private_mode_where_storage_refuses_writes_still_reaches_the_gallery(db, live_guest_server, page):
    """Older Safari private tabs throw on every localStorage write. The selfie still leads to
    the gallery, and the gallery shows photos from the link alone."""
    page.add_init_script("""
      Storage.prototype.setItem = function () { throw new DOMException("QuotaExceededError", "QuotaExceededError"); };
    """)
    url = _event_url(db, live_guest_server)
    page.goto(url, wait_until="networkidle")
    _accept_consent_and_start(page)
    _submit_image_bytes(page, (FIXTURES / "obama2.jpg").read_bytes())
    page.wait_for_url("**/g#g=*", timeout=20000)
    page.wait_for_selector("#galleryRoot:not([hidden]), #galleryGone:not([hidden])", timeout=15000)
    assert page.locator("#galleryRoot").is_visible()
