"""The thin edge path end to end, against the real Worker code on a local wrangler dev
(Durable Objects and R2 emulated by miniflare): QR page -> selfie -> laptop match -> photo
from R2 (docs/20-edge.md). Skipped when Node or wrangler is missing.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select

from app import edge, storage
from app.db import EdgeJob, Face, Guest, Photo
from app.faces import to_bytes
from app.pool import SelfieResult
from tests.conftest import make_event, make_organiser

ROOT = Path(__file__).resolve().parent.parent
RELAY = ROOT / "relay"
WRANGLER = RELAY / "node_modules" / ".bin" / "wrangler"

pytestmark = pytest.mark.skipif(not WRANGLER.exists() or not shutil.which("node"), reason="needs wrangler (relay/)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def edge_url(tmp_path_factory):
    subprocess.run([str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "build_edge_site.py")],
                   check=True, capture_output=True)
    port = _free_port()
    state = tmp_path_factory.mktemp("edge-state")
    log = open(state / "wrangler.log", "w")
    proc = subprocess.Popen([str(WRANGLER), "dev", "-c", "wrangler.edge.toml", "--port", str(port), "--ip", "127.0.0.1",
                             "--var", "EDGE_SECRET:test-edge-secret-0123456789abcdef", "--persist-to", str(state),
                             "--show-interactive-dev-session=false"],
                            cwd=RELAY, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            with urllib.request.urlopen(base + "/api/health", timeout=2):
                break
        except OSError:
            time.sleep(0.5)
    else:
        proc.kill()
        pytest.fail("wrangler dev did not start: " + (state / "wrangler.log").read_text()[-2000:])
    yield base
    os.killpg(proc.pid, 15)
    proc.wait(timeout=20)


def vec(x: float) -> bytes:
    arr = np.zeros(128, dtype=np.float32)
    arr[0] = x
    return to_bytes(arr)


def jpeg(color=(200, 120, 80), size=(640, 480)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=80)
    return buf.getvalue()


def add_photo(db, event, face: bytes) -> Photo:
    key, w, h, sha1 = storage.save_photo(event.id, jpeg())
    photo = Photo(event_id=event.id, original_name="p.jpg", storage_key=key, width=w, height=h,
                  status="done", face_count=1, sha1=sha1)
    db.add(photo)
    db.flush()
    db.add(Face(photo_id=photo.id, event_id=event.id, embedding=face, box="0,0,100,100",
                height_px=200, det_score=1.0, sharpness=500.0))
    db.commit()
    return photo


def fake_detect(embedding: bytes):
    def detect(data: bytes):
        assert data[:3] == b"\xff\xd8\xff"  # the real frame bytes came down from R2
        return SelfieResult(faces_found=1, embedding=embedding, height_px=300, blur_score=500.0)
    return detect


def http(method, url, body=None, headers=None, form=None):
    data = body
    headers = dict(headers or {})
    if form is not None:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in form:
            if isinstance(value, bytes):
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="s.jpg"\r\n'
                             f"Content-Type: image/jpeg\r\n\r\n".encode() + value + b"\r\n")
            else:
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        data = b"".join(parts) + f"--{boundary}--\r\n".encode()
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            raw = res.read()
            ctype = res.headers.get("Content-Type", "")
            return res.status, (json.loads(raw) if "json" in ctype else raw), res.headers
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw), e.headers
        except ValueError:
            return e.code, raw, e.headers


def selfie(edge_url, public_id, submission_id, frames=3):
    form = [("submission_id", submission_id), ("consent", "on"), ("adult", "on")]
    form += [("selfie", jpeg((10 * i, 20, 30), (320, 240))) for i in range(frames)]
    return http("POST", f"{edge_url}/api/e/{public_id}/selfie", form=form)


def feed(edge_url, token):
    return http("GET", f"{edge_url}/api/g/feed?since=0", headers={"X-Guest-Token": token})


def run_link(link, until, steps=15):
    for _ in range(steps):
        link.step()
        if until():
            return True
    return False


@pytest.fixture()
def live_event(db):
    from app.db import EdgeEvent, EdgeGuestSync, EdgeOutbox, EdgeUpload
    for model in (EdgeEvent, EdgeJob, EdgeOutbox, EdgeUpload, EdgeGuestSync):
        db.query(model).delete()
    db.commit()
    make_organiser(db)
    event = make_event(db, status="live", guests_open=True)
    mine = add_photo(db, event, vec(0.0))
    other = add_photo(db, event, vec(0.9))
    return event, mine, other


def make_link(edge_url, tmp_path, embedding, name="a"):
    key = edge.InstallKey(tmp_path / f"install-{name}.key")
    return edge.EdgeLink(edge.EdgeClient(edge_url, key), detect=fake_detect(embedding))


def test_static_guest_page_and_unknown_event(edge_url):
    status, body, headers = http("GET", f"{edge_url}/e/NoSuchEvent1", headers={"Sec-Fetch-Mode": "navigate"})
    assert status == 200 and b"edge-boot.js" in body  # the static page, whatever the event
    status, body, _ = http("GET", f"{edge_url}/api/e/NoSuchEvent1")
    assert status == 404 and body["error"] == "unknown"


def test_thin_path_selfie_match_photo(edge_url, live_event, db, tmp_path):
    event, mine, other = live_event
    pid = event.public_id
    link = make_link(edge_url, tmp_path, vec(0.02))
    link.step()  # claims the event and sends its details

    status, info, _ = http("GET", f"{edge_url}/api/e/{pid}")
    assert status == 200 and info["name"] == event.name and info["laptop_online"] is True

    sid = uuid.uuid4().hex
    status, first, _ = selfie(edge_url, pid, sid)
    assert status == 200 and first["state"] == "received"
    token = first["token"]
    assert first["next_url"] == "/g#g=" + token
    # The same selfie sent again (a retry on weak 4G) is the same job and the same guest link.
    status, again, _ = selfie(edge_url, pid, sid)
    assert status == 200 and again["token"] == token and again.get("again") is True

    status, body, _ = feed(edge_url, token)
    assert status == 200 and body["edge"]["state"] == "received" and body["items"] == []

    def matched():
        s, b, _ = feed(edge_url, token)
        return s == 200 and len(b["items"]) == 1

    assert run_link(link, matched)
    status, body, _ = feed(edge_url, token)
    assert body["edge"]["state"] == "matched"
    assert body["ids"] == [mine.id]  # never the other guest's photo
    item = body["items"][0]
    status, img, headers = http("GET", edge_url + item["thumb"])
    assert status == 200 and headers["Content-Type"] == "image/jpeg" and img[:3] == b"\xff\xd8\xff"
    status, img, _ = http("GET", edge_url + item["web"])
    assert status == 200 and img[:3] == b"\xff\xd8\xff"
    # A changed signature, or another photo's address, is refused.
    status, _, _ = http("GET", edge_url + item["thumb"].replace(f"/{mine.id}/", f"/{other.id}/"))
    assert status == 403
    # One job, one guest, however often it was sent.
    db.expire_all()
    assert db.scalars(select(EdgeJob).where(EdgeJob.event_id == event.id)).all().__len__() == 1
    assert len(db.scalars(select(Guest).where(Guest.event_id == event.id)).all()) == 1


def test_selfie_waits_while_laptop_is_off_then_matches(edge_url, live_event, tmp_path):
    event, mine, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.01))
    link.step()
    # Laptop "off": no steps while the guest sends their selfie.
    status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    assert status == 200 and first["state"] == "received"
    status, body, _ = feed(edge_url, first["token"])
    assert body["edge"]["state"] == "received"
    # Laptop back: the result arrives with nothing done by the guest.
    assert run_link(link, lambda: len(feed(edge_url, first["token"])[1]["items"]) == 1)


def test_no_face_is_reported_for_a_retake(edge_url, live_event, tmp_path):
    event, _, _ = live_event
    key = edge.InstallKey(tmp_path / "install-nf.key")
    link = edge.EdgeLink(edge.EdgeClient(edge_url, key), detect=lambda data: SelfieResult(faces_found=0))
    link.step()
    status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    assert run_link(link, lambda: feed(edge_url, first["token"])[1]["edge"]["state"] == "no_face")


def test_unknown_token_and_tampered_laptop_requests(edge_url, live_event, tmp_path):
    event, _, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.0))
    link.step()
    status, _, _ = feed(edge_url, f"e1.{event.public_id}.notarealtokenatall000000000000")
    assert status == 404
    status, body, _ = http("POST", f"{edge_url}/api/laptop/{event.public_id}/next", body=b"{}",
                           headers={"X-Snap-Install": link.client.key.install_id, "X-Snap-Ts": str(int(time.time() * 1000)),
                                    "X-Snap-Nonce": "abcdefgh1234", "X-Snap-Sig": "AAAA"})
    assert status == 401 and body["error"] == "bad_signature"


def test_second_laptop_is_refused_until_it_takes_over_with_the_owner_code(edge_url, live_event, db, tmp_path):
    event, _, _ = live_event
    first = make_link(edge_url, tmp_path, vec(0.0), "first")
    first.step()
    second = make_link(edge_url, tmp_path, vec(0.0), "second")
    with pytest.raises(edge.EdgeError) as err:
        second.client.call("POST", event.public_id, "claim",
                           {"public_key": second.client.key.public_b64, "owner_code": "x" * 32, "info": {}})
    assert err.value.status == 409 and err.value.error == "held"
    from app.db import EdgeEvent
    code = db.get(EdgeEvent, event.id).owner_code
    with pytest.raises(edge.EdgeError) as err:
        second.client.call("POST", event.public_id, "claim", {"public_key": second.client.key.public_b64,
                                                              "owner_code": "wrong-code-0123456789", "takeover": True})
    assert err.value.status == 403
    answer = second.client.call("POST", event.public_id, "claim", {"public_key": second.client.key.public_b64,
                                                                   "owner_code": code, "takeover": True})
    assert answer["taken_over"] is True
    # The first laptop is now refused, and stops instead of fighting over the event.
    assert first.ensure_claimed(event.id, event.public_id) in (True, False)
    with pytest.raises(edge.EdgeError) as err:
        first.client.call("POST", event.public_id, "next", {})
    assert err.value.status == 409


def _matched_guest(edge_url, event, tmp_path, embedding=None):
    link = make_link(edge_url, tmp_path, embedding or vec(0.02), "g" + uuid.uuid4().hex[:6])
    link.step()
    status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    token = first["token"]
    assert run_link(link, lambda: len(feed(edge_url, token)[1]["items"]) >= 1)
    return link, token


def test_not_me_hidden_list_and_reset_link(edge_url, live_event, tmp_path):
    event, mine, _ = live_event
    link, token = _matched_guest(edge_url, event, tmp_path)
    h = {"X-Guest-Token": token}
    assert http("POST", f"{edge_url}/api/g/hide/{mine.id}", body=b"", headers=h)[0] == 200
    assert feed(edge_url, token)[1]["ids"] == []
    status, body, _ = http("GET", f"{edge_url}/api/g/hidden", headers=h)
    assert [i["id"] for i in body["items"]] == [mine.id]
    assert http("POST", f"{edge_url}/api/g/unhide/{mine.id}", body=b"", headers=h)[0] == 200
    assert feed(edge_url, token)[1]["ids"] == [mine.id]
    status, body, _ = http("POST", f"{edge_url}/api/g/reset-link", body=b"", headers=h)
    new = body["token"]
    assert status == 200 and new != token
    assert feed(edge_url, token)[0] == 404           # the old link stops at once
    assert feed(edge_url, new)[1]["ids"] == [mine.id]  # the new one shows the same photos


def test_delete_my_data_on_the_edge_reaches_the_laptop(edge_url, live_event, db, tmp_path):
    event, _, _ = live_event
    link, token = _matched_guest(edge_url, event, tmp_path)
    db.expire_all()
    gid = db.scalars(select(EdgeJob).where(EdgeJob.event_id == event.id)).first().guest_id
    assert db.get(Guest, gid) is not None
    status, _, _ = http("POST", f"{edge_url}/api/g/delete", body=b"uploads=on",
                        headers={"X-Guest-Token": token, "Content-Type": "application/x-www-form-urlencoded"})
    assert status == 200
    assert feed(edge_url, token)[0] == 404
    link.step()  # the laptop hears about it on its next request and deletes its copy
    db.expire_all()
    assert db.get(Guest, gid) is None


def test_old_guest_links_keep_working_on_the_edge(edge_url, live_event, db, tmp_path):
    event, mine, _ = live_event
    from app.db import GuestVector
    guest = Guest(event_id=event.id, embedding=vec(0.01), consent_text_version="t1")
    db.add(guest)
    db.flush()
    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=vec(0.01)))
    db.commit()
    from app import matching
    matching.match_guest(db, guest)
    db.commit()
    old_token = guest.token  # a link printed or saved before the edge existed
    link = make_link(edge_url, tmp_path, vec(0.0), "old")
    assert run_link(link, lambda: feed(edge_url, old_token)[0] == 200 and len(feed(edge_url, old_token)[1]["items"]) == 1)


def test_download_all_makes_a_real_zip_on_the_phone(edge_url, live_event, tmp_path):
    import zipfile
    from playwright.sync_api import sync_playwright
    event, mine, _ = live_event
    link, token = _matched_guest(edge_url, event, tmp_path)
    with sync_playwright() as p:
        browser = getattr(p, os.environ.get("SNAP_TEST_ENGINE", "chromium")).launch()
        page = browser.new_page(viewport={"width": 390, "height": 844}, accept_downloads=True)
        page.goto(f"{edge_url}/g#g={token}")
        page.wait_for_selector(".tile img")
        page.click("#downloadAllBtn")
        with page.expect_download(timeout=30000) as dl:
            page.click('[data-size="web"]')
        path = tmp_path / "photos.zip"
        dl.value.save_as(path)
        browser.close()
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        names = z.namelist()
        assert len(names) == 1 and z.read(names[0])[:3] == b"\xff\xd8\xff"


def test_daily_limit_says_busy_and_loses_nothing(edge_url, live_event, tmp_path, monkeypatch):
    """Stage 5 test 10, with a low test limit (never the real allowance)."""
    from app.config import settings
    monkeypatch.setattr(settings, "edge_limits", json.dumps({"selfies_per_day": 1}))
    event, _, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.02), "limit")
    link.step()
    status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    assert status == 200
    status, second, headers = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    assert status == 429 and second["error"] == "busy" and second["message"]
    # The first guest's selfie is still matched as normal.
    assert run_link(link, lambda: len(feed(edge_url, first["token"])[1]["items"]) == 1)


def test_ten_copies_of_one_selfie_at_once_make_one_job(edge_url, live_event, db, tmp_path):
    """Stage 5 test 6."""
    from concurrent.futures import ThreadPoolExecutor
    event, _, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.02), "ten")
    link.step()
    sid = uuid.uuid4().hex
    with ThreadPoolExecutor(10) as ex:
        answers = list(ex.map(lambda _: selfie(edge_url, event.public_id, sid), range(10)))
    assert all(a[0] == 200 for a in answers)
    assert len({a[1]["token"] for a in answers}) == 1
    run_link(link, lambda: len(feed(edge_url, answers[0][1]["token"])[1]["items"]) == 1)
    db.expire_all()
    assert len(db.scalars(select(EdgeJob).where(EdgeJob.event_id == event.id)).all()) == 1
    assert len(db.scalars(select(Guest).where(Guest.event_id == event.id)).all()) == 1


def test_crash_between_match_and_send_resends_without_a_second_guest(edge_url, live_event, db, tmp_path, monkeypatch):
    """Stage 5 test 3: the laptop dies after saving the result, before sending it."""
    event, _, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.02), "crash")
    link.step()
    status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    real_send = link.send_outbox
    calls = {"n": 0}

    def dies_once(*a):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("laptop lost power")
        return real_send(*a)
    monkeypatch.setattr(link, "send_outbox", dies_once)
    with pytest.raises(OSError):
        link.take_job(event.id, event.public_id)
    # A fresh link (the restarted app) sends what was saved.
    monkeypatch.setattr(link, "send_outbox", real_send)
    restarted = edge.EdgeLink(link.client, detect=fake_detect(vec(0.02)))
    assert run_link(restarted, lambda: len(feed(edge_url, first["token"])[1]["items"]) == 1)
    db.expire_all()
    assert len(db.scalars(select(Guest).where(Guest.event_id == event.id)).all()) == 1


def test_busy_edge_keeps_the_selfie_and_sends_it_by_itself(edge_url, live_event, tmp_path):
    """The edge says 429: the page keeps the selfie, says so, and sends it again by itself."""
    from playwright.sync_api import sync_playwright
    event, _, _ = live_event
    make_link(edge_url, tmp_path, vec(0.02), "busy").step()
    state = {"n": 0, "seen": False}
    with sync_playwright() as p:
        browser = getattr(p, os.environ.get("SNAP_TEST_ENGINE", "chromium")).launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})

        def busy_twice(route):
            state["n"] += 1
            if state["n"] <= 2:
                route.fulfill(status=429, headers={"Retry-After": "1", "Content-Type": "application/json"},
                              body='{"error":"busy","message":"x"}')
            else:
                route.continue_()
        page.route("**/api/e/*/selfie", busy_twice)
        page.goto(f"{edge_url}/e/{event.public_id}")
        page.wait_for_function("document.querySelector('.g1-title').textContent.length > 0")
        page.check("#consentBox")
        page.check("#adultBox")
        page.click("#startSelfieBtn")
        page.set_input_files("#selfieInput", files=[{"name": "s.jpg", "mimeType": "image/jpeg", "buffer": jpeg()}])
        page.click("#usePhotoBtn")
        page.wait_for_function("document.getElementById('findingText').textContent.includes('kept on this phone')", timeout=10000)
        page.wait_for_url("**/g#g=*", timeout=20000)
        browser.close()
    assert state["n"] == 3


def test_doorbell_wakes_an_idle_laptop_at_once(edge_url, live_event, tmp_path):
    """With the WebSocket up the laptop only polls once a minute, yet a selfie is picked up
    within seconds, because the edge rings."""
    event, _, _ = live_event
    link = make_link(edge_url, tmp_path, vec(0.02), "bell")
    link.start()
    try:
        deadline = time.time() + 20
        while time.time() < deadline and not (link.doorbells and all(d.up for d in link.doorbells.values())):
            time.sleep(0.2)
        assert link.doorbells and all(d.up for d in link.doorbells.values())
        time.sleep(2)  # the link is now idle, waiting up to 60 s
        status, first, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
        t0 = time.time()
        while time.time() - t0 < 15 and len(feed(edge_url, first["token"])[1]["items"]) < 1:
            time.sleep(0.5)
        assert time.time() - t0 < 15
    finally:
        link.stop()
        link.join(timeout=10)


def test_check_my_event_passes_only_with_the_laptop_on(edge_url, db, tmp_path):
    from app.db import EdgeEvent, EdgeGuestSync, EdgeOutbox, EdgeUpload
    from app.tools import check_event
    for model in (EdgeEvent, EdgeJob, EdgeOutbox, EdgeUpload, EdgeGuestSync):
        db.query(model).delete()
    db.commit()
    make_organiser(db)
    make_event(db, name="Wedding", status="live", guests_open=True)
    make_event(db, name=check_event.CHECK_EVENT_NAME, status="live", guests_open=True)
    key = edge.InstallKey(tmp_path / "install-check.key")
    from app.pool import SelfieResult as R
    link = edge.EdgeLink(edge.EdgeClient(edge_url, key), detect=lambda d: R(faces_found=1, embedding=vec(0.3), height_px=300, blur_score=500.0))
    link.start()
    try:
        deadline = time.time() + 20
        while time.time() < deadline and len(link.doorbells) < 2:
            time.sleep(0.2)
        results = check_event.check(edge_url, wait_seconds=30)
    finally:
        link.stop()
        link.join(timeout=10)
    failed = [what for ok, what, _ in results if not ok]
    assert failed == [], failed
    assert any("full path" in what for _, what, _ in results)


def test_in_app_browser_gets_the_open_in_browser_hint(edge_url, live_event, tmp_path):
    from playwright.sync_api import sync_playwright
    event, _, _ = live_event
    make_link(edge_url, tmp_path, vec(0.02), "inapp").step()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ua = "Mozilla/5.0 (Linux; Android 13; wv) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36 Instagram 300.0"
        page = browser.new_page(viewport={"width": 390, "height": 844}, user_agent=ua)
        page.goto(f"{edge_url}/e/{event.public_id}")
        page.wait_for_function("document.getElementById('selfieTip').textContent.includes('Open in browser')")
        browser.close()


def test_a_rush_never_removes_other_guests_photos(edge_url, live_event, tmp_path):
    """Jobs reconcile only their own guest: that must never remove anyone else's photos."""
    event, mine, _ = live_event
    link, first = _matched_guest(edge_url, event, tmp_path)
    status, second, _ = selfie(edge_url, event.public_id, uuid.uuid4().hex)
    link.state.queue = 5  # pretend a rush: no full passes
    for _ in range(10):
        if not link.take_job(event.id, event.public_id):
            break
    assert feed(edge_url, second["token"])[1]["ids"] == [mine.id]
    assert feed(edge_url, first)[1]["ids"] == [mine.id]
    items = feed(edge_url, first)[1]["items"]
    assert http("GET", items[0]["thumb"] if items[0]["thumb"].startswith("http") else edge_url + items[0]["thumb"])[0] == 200
