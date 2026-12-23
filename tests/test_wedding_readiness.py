"""Problems found in the 23 Dec 2026 audit that would have hurt a real event. Each test
fails on the code from before it."""
from __future__ import annotations

import asyncio
import io
import socket
import sqlite3
import time
import zipfile
from datetime import datetime, timedelta

import httpx
import pytest
from PIL import Image

from app import importing, links, matching, network, zipstream
from app.db import Event, Guest, Match, Photo, SessionLocal, set_setting

from .conftest import FIXTURES, make_event, make_organiser, setup_via_wizard

CONSENT = {"consent": "on", "adult": "on"}


def jpeg(color=(120, 80, 40), size=(320, 240), exif=None) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", **({"exif": exif} if exif else {}))
    return buf.getvalue()


def join(guest_client, event, name="obama.jpg") -> dict:
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie", data=CONSENT,
                             files={"selfie": ("s.jpg", (FIXTURES / name).read_bytes(), "image/jpeg")})
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------- retention ----------
def test_an_event_made_early_is_not_deleted_before_it_happens(db):
    event = make_event(db, event_date="2027-01-27", retention_days=30, created_at=datetime(2026, 12, 1))
    assert event.expires_at == datetime(2027, 2, 27)


def test_photos_of_a_past_event_still_get_their_full_days(db):
    event = make_event(db, event_date="2026-11-01", retention_days=30, created_at=datetime(2026, 12, 1))
    assert event.expires_at == datetime(2026, 12, 31)
    event.event_date = "next spring"
    assert event.expires_at == datetime(2026, 12, 31)


# ---------- importing ----------
def test_a_folder_import_does_not_hold_the_database(db, tmp_path):
    event = make_event(db)
    for i in range(3):
        (tmp_path / f"{i}.jpg").write_bytes(jpeg((i * 40, 10, 10)))
    (tmp_path / "._0.jpg").write_bytes(b"mac sidecar")
    path = db.get_bind().url.database
    writes = []

    def other_writer(done, total, counts):
        other = sqlite3.connect(path, timeout=0.2)
        other.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('probe', ?)", (str(done),))
        other.commit()
        other.close()
        writes.append(done)

    result = importing.import_from_folder(db, event, str(tmp_path), progress=other_writer)
    assert result == {"saved": 3, "duplicate": 0, "invalid": 0}
    assert writes == [1, 2, 3]


def test_background_import_reports_progress(db, admin_client, tmp_path):
    setup_via_wizard(admin_client)
    event = make_event(db)
    (tmp_path / "a.jpg").write_bytes(jpeg())
    base = f"/dashboard/events/{event.id}/photos"
    resp = admin_client.post(f"{base}/import-folder", data={"folder": str(tmp_path)},
                             headers={"accept": "application/json"})
    assert resp.status_code == 200
    deadline = time.time() + 10
    while (status := admin_client.get(f"{base}/import-status.json").json())["running"]:
        assert time.time() < deadline
        time.sleep(0.05)
    assert (status["saved"], status["done"], status["total"]) == (1, 1, 1)


def test_watched_folder_does_not_reopen_files_it_has_seen(db, tmp_path, monkeypatch):
    make_event(db, watch_folder=str(tmp_path))
    photo = tmp_path / "a.jpg"
    whole = jpeg(size=(900, 700))
    photo.write_bytes(whole[: len(whole) // 2])  # still being copied
    assert matching.scan_watch_folders(db) == 0
    photo.write_bytes(whole)
    assert matching.scan_watch_folders(db) == 1
    monkeypatch.setattr(importing, "import_photo_bytes", lambda *a, **k: pytest.fail("opened again"))
    assert matching.scan_watch_folders(db) == 0


# ---------- local Wi-Fi ----------
def test_wifi_mode_opens_the_guest_app_on_the_network_address(db, monkeypatch):
    from app.guest.app import app as guest_app
    from app import lanserver
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(lanserver.settings, "guest_port", port)
    monkeypatch.setattr(lanserver.settings, "guest_host", "somewhere-else")
    monkeypatch.setattr(network, "lan_ip", lambda: "127.0.0.1")

    async def scenario():
        listener = lanserver.LanListener(guest_app)
        await listener.sync()
        assert listener.host is None  # internet mode: nothing extra listens
        network.set_network_mode(db, "lan")
        db.commit()
        await listener.sync()
        async with httpx.AsyncClient() as client:
            for _ in range(50):
                try:
                    ok = (await client.get(f"http://127.0.0.1:{port}/healthz")).json()["ok"]
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(0.05)
        network.set_network_mode(db, "internet")
        db.commit()
        await listener.sync()
        assert listener.host is None
        return ok
    assert asyncio.run(scenario()) is True


def test_lan_ip_without_an_internet_route(monkeypatch):
    class NoRoute:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def connect(self, _): raise OSError("no route")
    monkeypatch.setattr(network.socket, "socket", lambda *a: NoRoute())
    stat = type("S", (), {"isup": True})()
    addr = lambda ip: type("A", (), {"family": socket.AF_INET, "address": ip})()  # noqa: E731
    monkeypatch.setattr(network.psutil, "net_if_stats", lambda: {"lo0": stat, "en0": stat})
    monkeypatch.setattr(network.psutil, "net_if_addrs", lambda: {"en0": [addr("192.168.1.7")], "lo0": [addr("127.0.0.1")]})
    assert network.lan_ip() == "192.168.1.7"


# ---------- guests sharing one address ----------
def test_many_guests_on_one_wifi_with_the_right_pin_get_in(db, guest_client):
    event = make_event(db, pin_enabled=True, guest_pin="1234")
    for _ in range(30):
        resp = guest_client.post(f"/api/e/{event.public_id}/selfie", data={"pin": "1234"},
                                 files={"selfie": ("s.jpg", b"x", "image/jpeg")})
        assert resp.json()["error"] == "consent_required"  # past the PIN, never limited


# ---------- gallery ----------
def test_feed_carries_the_lasting_link(db, guest_client, monkeypatch):
    event = make_event(db)
    token = join(guest_client, event)["token"]
    monkeypatch.setattr(links.settings, "relay_url", "https://relay.example")
    feed = guest_client.get("/api/g/feed", headers={"X-Guest-Token": token}).json()
    assert feed["link"] == f"https://relay.example/e/{event.public_id}#g={token}"


def test_feed_notices_when_processing_finishes(db, guest_client):
    event = make_event(db)
    headers = {"X-Guest-Token": join(guest_client, event)["token"]}
    photo = Photo(event_id=event.id, original_name="p", storage_key="k")
    db.add(photo)
    db.commit()
    first = guest_client.get("/api/g/feed", headers=headers)
    assert first.json()["processing"]["pending"] == 1
    photo.status = "done"
    db.commit()
    again = guest_client.get("/api/g/feed", headers={**headers, "If-None-Match": first.headers["etag"]})
    assert again.status_code == 200 and again.json()["processing"]["pending"] == 0


def test_gallery_closes_after_its_last_day(db, guest_client):
    event = make_event(db)
    headers = {"X-Guest-Token": join(guest_client, event)["token"]}
    event.guest_view_until = datetime.now().strftime("%Y-%m-%d")
    db.commit()
    assert guest_client.get("/api/g/feed", headers=headers).status_code == 200
    event.guest_view_until = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    db.commit()
    assert guest_client.get("/api/g/feed", headers=headers).status_code == 410
    assert guest_client.post("/api/g/delete", headers=headers).status_code == 200


def test_a_guest_cannot_claim_someone_elses_face(db, guest_client):
    event = make_event(db)
    from app import storage
    key, w, h, sha1 = storage.save_photo(event.id, (FIXTURES / "biden.jpg").read_bytes())
    db.add(Photo(event_id=event.id, original_name="b", storage_key=key, width=w, height=h, sha1=sha1, seq=1))
    db.commit()
    matching.process_pending(db)
    from app.db import Face
    face = db.query(Face).filter(Face.event_id == event.id).one()
    token = join(guest_client, event, "obama.jpg")["token"]
    resp = guest_client.post(f"/api/me/candidates/{face.id}", data={"answer": "me"}, headers={"X-Guest-Token": token})
    assert resp.status_code == 404
    assert db.query(Match).count() == 0


def test_a_large_selfie_never_reaches_a_temp_file(db, guest_client, monkeypatch):
    import tempfile
    event = make_event(db)
    rolled = []
    original = tempfile.SpooledTemporaryFile.rollover
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover",
                        lambda self: (rolled.append(1), original(self))[1])
    big = (FIXTURES / "obama.jpg").read_bytes() + b"\0" * (3 * 1024 * 1024)
    guest_client.post(f"/api/e/{event.public_id}/selfie", data=CONSENT, files={"selfie": ("s.jpg", big, "image/jpeg")})
    assert rolled == []


# ---------- guest uploads ----------
def test_guest_upload_waits_for_approval_then_reaches_people(db, guest_client, admin_client):
    setup_via_wizard(admin_client)
    event = make_event(db)
    headers = {"X-Guest-Token": join(guest_client, event, "obama.jpg")["token"]}
    photo = {"photo": ("IMG_priya_home.jpg", (FIXTURES / "obama2.jpg").read_bytes(), "image/jpeg")}
    send = lambda **d: guest_client.post("/api/g/uploads", data=d, files=photo, headers=headers)  # noqa: E731
    assert send(rights="on").json()["error"] == "uploads_off"
    event.guest_uploads = True
    db.commit()
    assert send().json()["error"] == "rights"
    assert send(rights="on").json() == {"result": "saved"}
    assert send(rights="on").json() == {"result": "duplicate"}

    stored = db.query(Photo).one()
    assert (stored.approval, stored.original_name) == ("waiting", "guest photo")
    assert matching.process_pending(db) == 0  # nobody's face is looked for yet
    mine = guest_client.get("/api/g/uploads", headers=headers).json()["items"]
    assert guest_client.get(mine[0]["thumb"]).status_code == 200  # the uploader sees their own

    page = admin_client.get(f"/dashboard/events/{event.id}/approvals")
    assert f'value="{stored.id}"' in page.text or f'data-id="{stored.id}"' in page.text
    admin_client.post(f"/dashboard/events/{event.id}/approvals", data={"action": "approve", "ids": str(stored.id)})
    db.expire_all()
    assert matching.process_pending(db) == 1
    assert guest_client.get("/api/g/feed", headers=headers).json()["total"] == 1


def test_guest_upload_drops_location(db, guest_client):
    event = make_event(db, guest_uploads=True)
    headers = {"X-Guest-Token": join(guest_client, event)["token"]}
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"
    exif.get_ifd(0x8825)[2] = (13.0, 5.0, 0.0)
    guest_client.post("/api/g/uploads", data={"rights": "on"}, headers=headers,
                      files={"photo": ("a.jpg", jpeg(exif=exif), "image/jpeg")})
    from app import storage
    p = db.query(Photo).one()
    for variant in ("original", "web", "thumb"):
        assert not dict(Image.open(storage.photo_path(event.id, p.storage_key, variant)).getexif())


@pytest.mark.parametrize("choice,left", [("on", 0), ("off", 1)])
def test_delete_my_data_and_my_uploads(db, guest_client, choice, left):
    event = make_event(db, guest_uploads=True)
    headers = {"X-Guest-Token": join(guest_client, event)["token"]}
    guest_client.post("/api/g/uploads", data={"rights": "on"}, headers=headers,
                      files={"photo": ("a.jpg", jpeg(), "image/jpeg")})
    db.query(Photo).update({"approval": "approved"})
    db.commit()
    guest_client.post("/api/g/delete", data={"uploads": choice}, headers=headers)
    assert db.query(Guest).count() == 0
    assert db.query(Photo).count() == left
    db.expire_all()
    assert all(p.uploader_guest_id is None for p in db.query(Photo))


# ---------- organiser ----------
def test_other_websites_cannot_post_to_the_organiser_app(db, admin_client):
    make_organiser(db)
    event = make_event(db)
    url = f"/dashboard/events/{event.id}/delete"
    assert admin_client.post(url, headers={"origin": "https://evil.example"}).status_code == 403
    assert admin_client.post(url, headers={"origin": "null"}).status_code == 403
    assert admin_client.get("/dashboard", headers={"host": "evil.example"}).status_code == 403
    assert db.query(Event).count() == 1
    assert admin_client.post(url, headers={"origin": "http://testserver"}, follow_redirects=False).status_code == 303


def test_changing_strictness_rematches_photos_already_in(db, admin_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.70, maybe_threshold=0.70)
    import numpy as np
    from app.db import Face, GuestVector
    from app.faces import to_bytes
    vec = np.zeros(128, dtype=np.float32)
    near = vec.copy()
    near[0] = 0.6
    photo = Photo(event_id=event.id, original_name="p", storage_key="k", status="done", face_count=1)
    guest = Guest(event_id=event.id, embedding=to_bytes(vec), consent_text_version="t")
    db.add_all([photo, guest])
    db.flush()
    db.add_all([Face(photo_id=photo.id, event_id=event.id, embedding=to_bytes(near), box="0,0,1,1"),
                GuestVector(guest_id=guest.id, kind="selfie", vector=to_bytes(vec))])
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()
    assert db.query(Match).one().band == "strong"
    admin_client.post(f"/dashboard/events/{event.id}/settings", data={"name": "E", "match_threshold": "0.45"})
    db.expire_all()
    assert db.query(Match).count() == 0


def test_footer_can_be_switched_off_and_photos_page_has_pages(db, admin_client):
    make_organiser(db)
    event = make_event(db)
    admin_client.post(f"/dashboard/events/{event.id}/settings", data={"name": "E"})
    db.refresh(event)
    assert event.show_branding_footer is False
    db.add_all([Photo(event_id=event.id, original_name=f"p{i}", storage_key=f"k{i}") for i in range(130)])
    db.commit()
    base = f"/dashboard/events/{event.id}/photos"
    first, second = admin_client.get(base).text, admin_client.get(f"{base}?page=2").text
    assert first.count('class="photo-select"') == 120 and second.count('class="photo-select"') == 10


def test_reset_every_link(db, admin_client, guest_client):
    make_organiser(db)
    event = make_event(db)
    token = join(guest_client, event)["token"]
    admin_client.post(f"/dashboard/events/{event.id}/guests/reset-links")
    assert guest_client.get("/api/g/feed", headers={"X-Guest-Token": token}).status_code == 404
    again = join(guest_client, event)
    assert again["returning"] and again["token"] != token


def test_privacy_notice_names_the_organiser(db, admin_client, guest_client):
    setup_via_wizard(admin_client, name="Meera Studio")
    admin_client.post("/dashboard/settings/profile", data={"name": "Meera Studio", "privacy_contact": "hello@meera.test"})
    page = guest_client.get("/privacy").text
    assert "Meera Studio" in page and "hello@meera.test" in page and "example.com" not in page


# ---------- zips and start-up ----------
def test_streamed_zip_is_whole_and_keeps_little_in_memory(tmp_path):
    names = [f"{i}.bin" for i in range(20)]
    for i, n in enumerate(names):
        (tmp_path / n).write_bytes(bytes([i]) * 100_000)
    chunks = list(zipstream.stream_zip([(n, tmp_path / n) for n in names] + [("gone", tmp_path / "gone")]))
    assert max(map(len, chunks)) < 110_000
    with zipfile.ZipFile(io.BytesIO(b"".join(chunks))) as z:
        assert z.testzip() is None and z.namelist() == names


def test_starting_from_source_updates_an_older_database(tmp_path):
    from .test_migrate import _alembic, _run
    _alembic(["upgrade", "cdb7c88d0e10"], tmp_path)
    conn = sqlite3.connect(tmp_path / "snapmatch.db")
    conn.execute("INSERT INTO organiser (id, name, default_accent_color, setup_complete, created_at) "
                 "VALUES (1, 'Kept', '#7A4E2D', 1, '2026-11-01 10:00:00')")
    conn.commit()
    conn.close()
    _run("from app.migrate import ensure_schema; assert ensure_schema().exists(); assert ensure_schema() is None", tmp_path)
    conn = sqlite3.connect(tmp_path / "snapmatch.db")
    assert conn.execute("SELECT name FROM organiser").fetchone() == ("Kept",)
    conn.close()


@pytest.mark.parametrize("code", [
    "from app.migrate import ensure_schema; ensure_schema(); assert ensure_schema() is None",
    "from app.db import init_db; init_db(); from app.migrate import ensure_schema; ensure_schema(); assert ensure_schema() is None",
])
def test_starting_from_source_on_a_new_database(tmp_path, code):
    from .test_migrate import _run
    _run(code, tmp_path)


def test_install_without_a_secret_key_makes_its_own(tmp_path):
    from app.config import _persistent_secret
    key = _persistent_secret(tmp_path)
    assert len(key) == 64 and _persistent_secret(tmp_path) == key
    assert (tmp_path / "secret.key").stat().st_mode & 0o077 == 0
