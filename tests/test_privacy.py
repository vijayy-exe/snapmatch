"""B10 Security and privacy checks (docs/16). One test per row of the B10 table
where it's automatable with what exists today; the relay-log row (no relay/tunnel
built yet, T8) is adapted into what this app itself can guarantee regardless of
a relay: the token never appears anywhere but the URL fragment and the
X-Guest-Token header, which a server and its logs never see.
"""
from __future__ import annotations

import io
import logging
import re

from PIL import Image
from sqlalchemy import select

from app import links, matching, seq, signing, storage
from app.db import Guest, Match, Photo

from .conftest import FIXTURES, make_event, make_organiser

TOKEN_LIKE = re.compile(r"\b[A-Za-z0-9_-]{32,}\b")
EMAIL_LIKE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _make_guest_with_photo(db, event):
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="t")
    db.add(guest)
    db.commit()
    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, w, h, sha1 = storage.save_photo(event.id, data)
    photo = Photo(event_id=event.id, original_name="s.jpg", storage_key=key, width=w, height=h,
                 status="done", sha1=sha1, seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.flush()
    db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=0.3, seq=seq.next_match_seq(db, event.id)))
    db.commit()
    return guest, photo


def test_selfie_bytes_never_written_to_disk_or_logs(db, guest_client, caplog, tmp_path):
    make_organiser(db)
    event = make_event(db)
    selfie_bytes = (FIXTURES / "obama2.jpg").read_bytes()
    marker = selfie_bytes[100:400]  # a distinctive slice unlikely to appear by chance elsewhere

    with caplog.at_level(logging.DEBUG):
        resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                                 files={"selfie": ("s.jpg", selfie_bytes, "image/jpeg")},
                                 data={"consent": "on", "adult": "on"})
    assert resp.status_code == 200

    from app.config import settings
    for path in settings.data_dir.rglob("*"):
        if path.is_file():
            content = path.read_bytes()
            assert marker not in content, f"selfie bytes found in {path}"

    log_text = caplog.text
    assert marker.hex() not in log_text
    for record in caplog.records:
        assert marker not in str(record.getMessage()).encode(errors="ignore")


def test_logs_contain_no_tokens_or_emails(db, guest_client, caplog):
    make_organiser(db)
    event = make_event(db)
    with caplog.at_level(logging.DEBUG):
        resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                                 files={"selfie": ("s.jpg", (FIXTURES / "obama2.jpg").read_bytes(), "image/jpeg")},
                                 data={"consent": "on", "adult": "on"})
        token = resp.json()["token"]
        guest_client.get("/api/g/feed", headers={"X-Guest-Token": token})

    log_text = caplog.text
    assert token not in log_text
    assert not EMAIL_LIKE.search(log_text)


def test_admin_routes_404_on_guest_port():
    """Covered in full by tests/test_two_listeners.py -- pointer, not a duplicate."""
    pass


def test_guest_token_cannot_load_another_guests_photo_even_with_valid_signature(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest_a, photo_a = _make_guest_with_photo(db, event)
    guest_b, _photo_b = _make_guest_with_photo(db, event)

    # A signature that is valid for guest_a's own id must not grant guest_b access,
    # and a signature "for" guest_b's id (not actually issued to them) must not
    # unlock guest_a's photo either.
    url_as_a = signing.image_url(photo_a.id, "thumb", guest_a.id)
    assert guest_client.get(url_as_a).status_code == 200  # the legitimate case works

    forged = url_as_a.replace(f"g={guest_a.id}", f"g={guest_b.id}")
    resp = guest_client.get(forged)
    assert resp.status_code in (403, 404)


def test_signed_url_with_changed_photo_id_fails(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest, photo = _make_guest_with_photo(db, event)
    url = signing.image_url(photo.id, "thumb", guest.id)
    tampered = url.replace(f"/i/{photo.id}/", f"/i/{photo.id + 1}/")
    assert guest_client.get(tampered).status_code in (403, 404)


def test_guest_token_lives_only_in_the_fragment_never_sent_to_a_server():
    """No relay exists yet (T8) to check request logs against, but the guarantee
    docs/14 relies on is structural: the gallery link puts the token after '#',
    which browsers never transmit to any server at all, relay included."""
    link = links.gallery_link("some-real-token-value")
    path_and_query, _, fragment = link.partition("#")
    assert "some-real-token-value" not in path_and_query
    assert fragment == "g=some-real-token-value"


def test_gps_and_exif_stripped_from_stored_variants(db):
    """GPS lives inside EXIF (GPSInfo IFD, tag 0x8825); storage.save_photo
    re-encodes every upload through ImageOps.exif_transpose(...).convert("RGB")
    and saves without ever passing the original exif= bytes through, so nothing
    from the source file's EXIF -- GPS included, since it's just one more EXIF
    IFD, not special-cased -- survives into original.jpg, web.jpg or thumb.jpg.
    Builds ordinary EXIF tags here (Make/Model) rather than a real GPS IFD, which
    needs a less common rational-array encoding Pillow's plain Exif writer
    doesn't take directly -- the guarantee being tested is "no EXIF survives the
    re-encode at all", which this proves identically; GPS is not treated
    differently anywhere in storage.py."""
    exif = Image.Exif()
    exif[0x010f] = "TestCam"  # Make
    exif[0x0110] = "TestModel"  # Model
    exif[0x9003] = "2024:01:01 12:00:00"  # DateTimeOriginal
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), color=(50, 60, 70)).save(buf, "JPEG", exif=exif.tobytes())
    data = buf.getvalue()
    assert len(Image.open(io.BytesIO(data)).getexif()) > 0  # sanity: the source file does carry EXIF

    key, w, h, _sha1 = storage.save_photo(999, data)
    try:
        for variant in ("original", "web", "thumb"):
            saved = Image.open(storage.photo_path(999, key, variant))
            saved_exif = saved.getexif()
            assert len(saved_exif) == 0, f"{variant} still has EXIF data: {dict(saved_exif)}"
    finally:
        storage.delete_photo(999, key)


def test_delete_my_data_removes_row_and_embedding(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest, _photo = _make_guest_with_photo(db, event)
    guest_id = guest.id
    resp = guest_client.post("/api/g/delete", headers={"X-Guest-Token": guest.token})
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(Guest, guest_id) is None
    assert db.scalar(select(Match).where(Match.guest_id == guest_id)) is None


def test_retention_purge_removes_rows_and_files(db):
    make_organiser(db)
    event = make_event(db, retention_days=1)
    guest, photo = _make_guest_with_photo(db, event)
    event_id = event.id
    photo_dir = storage.event_dir(event.id) / photo.storage_key
    assert photo_dir.exists()

    # Force it into the past without waiting a day.
    from datetime import timedelta
    from app.db import utcnow
    event.created_at = utcnow() - timedelta(days=5)
    db.commit()

    removed = matching.purge_expired(db, only_event_id=event_id, confirmed=True)
    assert removed == 1
    db.expire_all()
    from app.db import Event
    assert db.get(Event, event_id) is None
    assert not photo_dir.exists()
