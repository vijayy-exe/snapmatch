"""Guests and photographers must only ever reach their own data."""
from __future__ import annotations

from app import matching
from app.db import Guest
from app.faces import get_engine, to_bytes

from .conftest import FIXTURES, add_photo, make_event, make_photographer


def test_guest_cannot_load_photo_that_did_not_match(db):
    owner = make_photographer(db, "access-owner@test.com")
    event = make_event(db, owner)
    matched_photo = add_photo(db, event, "obama.jpg")
    other_photo = add_photo(db, event, "biden.jpg")
    matching.process_pending(db)

    faces = get_engine().detect_bytes((FIXTURES / "obama2.jpg").read_bytes())
    face = max(faces, key=lambda f: f.area)
    guest = Guest(event_id=event.id, email="access-guest@test.com", embedding=to_bytes(face.embedding),
                  consent_text_version="test")
    db.add(guest)
    db.commit()
    matching.match_guest(db, guest)
    db.commit()

    from app.main import app
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        ok = client.get(f"/g/{guest.token}/p/{matched_photo.id}/thumb")
        assert ok.status_code == 200
        forbidden = client.get(f"/g/{guest.token}/p/{other_photo.id}/thumb")
        assert forbidden.status_code == 404


def test_other_photographer_cannot_open_event(db, client):
    owner = make_photographer(db, "owner-a@test.com")
    other = make_photographer(db, "owner-b@test.com")
    event = make_event(db, owner)

    client.post("/login", data={"email": "owner-b@test.com", "password": "testpass123"})
    resp = client.get(f"/dashboard/events/{event.id}")
    assert resp.status_code == 404
