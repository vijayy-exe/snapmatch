"""Live-browser regression for the [hidden] CSS bug class (see
test_hidden_attribute_css.py): assert the bulk-action bar is actually invisible on
a fresh page load, not just carrying the `hidden` attribute while CSS overrides it."""
from __future__ import annotations

import socket
import threading
import time

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright  # noqa: E402

from app import seq, storage
from app.db import Photo

from .conftest import FIXTURES, make_event, make_organiser


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_admin_server():
    import uvicorn

    from app.admin.app import app as admin_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(admin_app, host="127.0.0.1", port=port, log_level="warning"))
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
def pw():
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="module")
def browser(pw):
    try:
        b = pw.chromium.launch()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"chromium not available: {exc}")
    yield b
    b.close()


def test_bulk_bar_hidden_on_load_and_shown_after_selection(db, live_admin_server, browser):
    make_organiser(db)
    event = make_event(db)
    key, w, h, sha1 = storage.save_photo(event.id, (FIXTURES / "obama2.jpg").read_bytes())
    photo = Photo(event_id=event.id, original_name="x.jpg", storage_key=key, width=w, height=h,
                 status="done", sha1=sha1, seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.commit()

    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.goto(f"{live_admin_server}/dashboard/events/{event.id}/photos", wait_until="networkidle")
    assert page.is_hidden("#bulkBar")  # the actual regression: this used to be visible despite [hidden]

    page.check(".photo-select")
    page.wait_for_selector("#bulkBar:not([hidden])")
    assert page.is_visible("#bulkBar")
    page.close()


@pytest.mark.parametrize("engine", ["chromium", "webkit", "firefox"])
def test_plain_forms_work_in_a_real_browser(db, live_admin_server, pw, engine):
    """Browsers sent "Origin: null" because of the page's referrer rule, so the admin app
    refused its own forms: no event could be created, saved or logged in to (25 Dec 2026)."""
    try:
        b = getattr(pw, engine).launch()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"{engine} not available: {exc}")
    page = b.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(10000)
    refused = []
    page.on("response", lambda r: refused.append(r.url) if r.status == 403 else None)

    page.goto(f"{live_admin_server}/setup/profile")  # first run
    page.fill('[name="name"]', "Studio")
    page.click('main button[type="submit"]')
    page.wait_for_url("**/setup/password")
    make_event(db, name="Another event")
    make_organiser_done(db)

    page.goto(f"{live_admin_server}/dashboard")
    page.click('[data-sheet-open="newEvent"]')
    page.fill("#newName", "Made in a browser")
    page.click('#newEvent button[type="submit"]')
    page.wait_for_url("**/dashboard/events/*")
    assert page.inner_text(".event-head h1") == "Made in a browser"

    page.goto(page.url + "/edit")
    page.fill('[name="subtitle"]', "Chennai")
    page.click('.save-bar button[type="submit"]')
    page.wait_for_load_state()
    page.goto(page.url.split("/edit")[0].split("?")[0])
    assert "Chennai" in page.inner_text(".event-meta")
    assert refused == []
    b.close()


def make_organiser_done(db):
    from app.db import Organiser

    db.expire_all()
    org = db.get(Organiser, 1)
    org.setup_complete = True
    db.commit()
