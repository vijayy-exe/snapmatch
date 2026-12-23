"""Playwright, live-server coverage of the gallery (G5-G8) at 360px: a selfie that
already has matches lands on a populated grid, the viewer opens and downloads,
"Not me" hides a photo with an undo toast, and the download-all sheet streams a
real zip. Mirrors tests/test_guest_entry_playwright.py's pattern (T4)."""
from __future__ import annotations

import os
import socket
import threading
import time

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from app import seq, storage
from app.db import Guest, Match, Photo

from .conftest import FIXTURES, make_event, make_organiser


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
            # SNAP_TEST_ENGINE=webkit (Safari on iPhone) or firefox runs the same tests there.
            b = getattr(p, os.environ.get("SNAP_TEST_ENGINE", "chromium")).launch()
            yield b
            b.close()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"browser not available: {exc}")


@pytest.fixture()
def page(browser):
    pg = browser.new_page(viewport={"width": 360, "height": 800})
    yield pg
    pg.close()


def _seed_guest_with_photos(db, n=3):
    make_organiser(db)
    event = make_event(db)
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="test")
    db.add(guest)
    db.commit()
    data = (FIXTURES / "obama2.jpg").read_bytes()
    for _ in range(n):
        key, w, h, _ = storage.save_photo(event.id, data)
        photo = Photo(event_id=event.id, original_name="s.jpg", storage_key=key, width=w, height=h,
                     status="done", seq=seq.next_photo_seq(db, event.id))
        db.add(photo)
        db.flush()
        db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=0.3, seq=seq.next_match_seq(db, event.id)))
    db.commit()
    return event, guest


def test_gallery_shows_matches_and_viewer_opens(db, live_guest_server, page):
    event, guest = _seed_guest_with_photos(db)
    page.goto(f"{live_guest_server}/g#g={guest.token}", wait_until="networkidle")
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    tiles = page.locator("#photoGrid .tile")
    assert tiles.count() == 3
    assert "3" in page.inner_text("#galleryCount")

    tiles.first.click()
    page.wait_for_selector("#viewer:not([hidden])")
    assert "1 / 3" in page.inner_text("#viewerCounter")

    # Regression: the full-bleed stage <img> used to paint over the close button
    # (both position:absolute with no z-index, DOM order decided the stacking), so
    # the close button was visible but not actually clickable. Fixed with z-index
    # on .photo-viewer .close/.counter in app.css.
    page.click("#viewerClose", timeout=5000)
    page.wait_for_function("document.getElementById('viewer').hidden === true", timeout=5000)


def test_not_me_hides_photo_with_undo_toast(db, live_guest_server, page):
    event, guest = _seed_guest_with_photos(db, n=2)
    page.goto(f"{live_guest_server}/g#g={guest.token}", wait_until="networkidle")
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    page.locator("#photoGrid .tile").first.click()
    page.wait_for_selector("#viewer:not([hidden])")
    page.locator(".photo-viewer .actions .viewer-action").nth(2).click()  # "Not me"
    page.wait_for_selector(".toast", timeout=5000)
    page.wait_for_function("document.querySelectorAll('#photoGrid .tile').length === 1")


def test_download_all_sheet_streams_zip(db, live_guest_server, page):
    event, guest = _seed_guest_with_photos(db, n=2)
    page.goto(f"{live_guest_server}/g#g={guest.token}", wait_until="networkidle")
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    page.click("#downloadAllBtn")
    page.wait_for_selector("#downloadSheetBody button[data-size='web']")
    with page.expect_download() as dl_info:
        page.click("#downloadSheetBody button[data-size='web']")
    download = dl_info.value
    assert download.suggested_filename.endswith(".zip")


def test_unknown_token_shows_gone_state(live_guest_server, page):
    page.goto(f"{live_guest_server}/g#g=not-a-real-token", wait_until="networkidle")
    page.wait_for_selector("#galleryGone:not([hidden])", timeout=10000)


def test_photo_added_while_open_appears_without_reload(db, live_guest_server, page):
    """docs/14 "Done when": a photo added on the laptop appears in an already-open
    gallery within 60s, with no reload -- the poll loop is what has to do this."""
    event, guest = _seed_guest_with_photos(db, n=0)
    page.goto(f"{live_guest_server}/g#g={guest.token}", wait_until="networkidle")
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    assert page.locator("#photoGrid .tile").count() == 0

    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, w, h, _ = storage.save_photo(event.id, data)
    photo = Photo(event_id=event.id, original_name="late.jpg", storage_key=key, width=w, height=h,
                 status="done", seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.flush()
    db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=0.3, seq=seq.next_match_seq(db, event.id)))
    db.commit()

    page.wait_for_function("document.querySelectorAll('#photoGrid .tile').length === 1", timeout=20000)


def _seed_guest_with_a_maybe(db):
    """A guest with one `maybe` face and nothing shown: exactly the state the
    "Is this you?" step exists for."""
    import numpy as np

    from app import matching
    from app.db import GuestVector
    from app.faces import to_bytes

    def vec(x: float) -> bytes:
        arr = np.zeros(128, dtype=np.float32)
        arr[0] = x
        return to_bytes(arr)

    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = Guest(event_id=event.id, embedding=vec(0.0), consent_text_version="test")
    db.add(guest)
    db.flush()
    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=vec(0.0)))

    from app.db import Face
    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, w, h, _ = storage.save_photo(event.id, data)
    photo = Photo(event_id=event.id, original_name="s.jpg", storage_key=key, width=w, height=h,
                  status="done", face_count=1, seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.flush()
    db.add(Face(photo_id=photo.id, event_id=event.id, embedding=vec(0.58), box="100,100,300,300",
                height_px=200, det_score=1.0, sharpness=500.0))
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()
    return event, guest


def test_is_this_you_step_shows_a_crop_and_answering_moves_on(db, live_guest_server, page):
    """Phase 1 part 4, in a real browser: an uncertain face is asked about before
    the grid, the crop image actually loads, and answering reveals the gallery."""
    event, guest = _seed_guest_with_a_maybe(db)
    page.goto(f"{live_guest_server}/g#g={guest.token}", wait_until="networkidle")

    page.wait_for_selector("#candidatesStep:not([hidden])", timeout=10000)
    assert "Is this you?" in page.inner_text("#candidatesStep")
    assert page.locator("#galleryRoot").is_hidden(), "the grid must not be visible behind the question"

    card = page.locator("#candidatesList [data-face]").first
    assert card.count() == 1
    # The crop is generated on the fly from the web-size image -- assert it really
    # decoded, not just that an <img> exists.
    crop = card.locator("img").first
    page.wait_for_function(
        "el => el.complete && el.naturalWidth > 0",
        arg=crop.element_handle(), timeout=10000)

    card.locator('[data-answer="me"]').click()
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    # Saying "Me" confirms the match, so the photo is now shown.
    page.wait_for_function("document.querySelectorAll('#photoGrid .tile').length === 1", timeout=10000)


def test_tile_disappears_when_a_photo_stops_being_this_guests(db, live_guest_server, page):
    """Found live: a photo taken over by a later, nearer guest left a broken-image
    question mark in the first guest's grid. The tile must go, not break."""
    import numpy as np

    from app import matching
    from app.db import Face, GuestVector
    from app.faces import to_bytes

    def vec(x: float) -> bytes:
        arr = np.zeros(128, dtype=np.float32)
        arr[0] = x
        return to_bytes(arr)

    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    early = Guest(event_id=event.id, embedding=vec(0.0), consent_text_version="test")
    db.add(early)
    db.flush()
    db.add(GuestVector(guest_id=early.id, kind="selfie", vector=vec(0.0)))

    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, w, h = storage.save_photo(event.id, data)[:3]
    photo = Photo(event_id=event.id, original_name="s.jpg", storage_key=key, width=w, height=h,
                  status="done", face_count=1, seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.flush()
    db.add(Face(photo_id=photo.id, event_id=event.id, embedding=vec(0.50), box="10,10,110,110",
                height_px=100, det_score=1.0, sharpness=500.0))
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()

    page.goto(f"{live_guest_server}/g#g={early.token}", wait_until="networkidle")
    # This guest has a strong match, so "Is this you?" is offered first; skip past
    # it to get to the grid, which is what this test is about.
    page.wait_for_selector("#candidatesStep:not([hidden]), #galleryRoot:not([hidden])", timeout=10000)
    if page.locator("#candidatesStep").is_visible():
        page.click("#candidatesSkipBtn")
    page.wait_for_selector("#galleryRoot:not([hidden])", timeout=10000)
    page.wait_for_function("document.querySelectorAll('#photoGrid .tile').length === 1", timeout=10000)

    # A clearly nearer guest turns up and takes the face.
    late = Guest(event_id=event.id, embedding=vec(0.48), consent_text_version="test")
    db.add(late)
    db.flush()
    db.add(GuestVector(guest_id=late.id, kind="selfie", vector=vec(0.48)))
    db.commit()
    matching.rematch_guest(db, late.id)
    db.commit()

    # The next poll must remove the tile rather than leave it broken.
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function("document.querySelectorAll('#photoGrid .tile').length === 0", timeout=20000)
