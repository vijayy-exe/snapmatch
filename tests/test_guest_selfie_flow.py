"""End-to-end selfie submission through the guest app's real HTTP route.

Rewritten for T4 (docs/14): selfie submission is now a JSON API with no email
field -- POST /api/e/<public_id>/selfie, consent/adult form fields plus the
selfie file, {token, matches_count, gallery_url} or {error, message} JSON."""
from __future__ import annotations

import io

from PIL import Image

from app.db import Guest

from .conftest import FIXTURES, make_event, make_organiser


def _submit(client, event, filename_or_bytes):
    data = filename_or_bytes if isinstance(filename_or_bytes, bytes) else (FIXTURES / filename_or_bytes).read_bytes()
    return client.post(f"/api/e/{event.public_id}/selfie", files={"selfie": ("s.jpg", data, "image/jpeg")},
                       data={"consent": "on", "adult": "on"})


def test_successful_selfie_creates_guest(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    resp = _submit(guest_client, event, "obama2.jpg")
    assert resp.status_code == 200
    body = resp.json()
    assert "token" in body and "gallery_url" in body and "matches_count" in body
    guest = db.scalar(__import__("sqlalchemy").select(Guest).where(Guest.event_id == event.id))
    assert guest is not None
    assert guest.embedding is not None
    assert guest.email is None  # T4: email is never collected at selfie time


def test_no_face_selfie_is_rejected_with_right_copy(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    blank = Image.new("RGB", (300, 300), color=(10, 10, 10))
    buf = io.BytesIO()
    blank.save(buf, "JPEG")
    resp = _submit(guest_client, event, buf.getvalue())
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "no_face"
    assert "We could not see a face" in body["message"]


def test_multi_face_selfie_is_rejected_with_right_copy(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    resp = _submit(guest_client, event, "two_people.jpg")
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"] == "many_faces"
    assert "more than one face" in body["message"]


def test_too_small_face_is_rejected(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    img = Image.open(FIXTURES / "obama2.jpg").convert("RGB")
    small = img.resize((img.width // 8, img.height // 8))
    buf = io.BytesIO()
    small.save(buf, "JPEG")
    resp = _submit(guest_client, event, buf.getvalue())
    # Either "too small" is triggered, or detection fails to find the now-tiny face at
    # all -- both are valid rejections and both show a "try again" style message.
    assert resp.status_code == 400
    assert resp.json()["error"] in ("too_small", "no_face")


def test_event_closed_rejects_selfie(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    event.guests_open = False
    db.commit()
    resp = _submit(guest_client, event, "obama2.jpg")
    assert resp.status_code == 403
    assert resp.json()["error"] == "event_closed"


def test_missing_consent_rejects_selfie(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    data = (FIXTURES / "obama2.jpg").read_bytes()
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie", files={"selfie": ("s.jpg", data, "image/jpeg")},
                             data={"consent": "off", "adult": "on"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "consent_required"
