"""'Delete my data' and the retention purge must both fully remove their data."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app import matching, storage
from app.db import Event, Face, Guest, Match, Photo, utcnow
from app.faces import get_engine, to_bytes

from .conftest import FIXTURES, add_photo, make_event, make_photographer


def test_delete_my_data_removes_guest_and_matches(db, client):
    owner = make_photographer(db, "delete-owner@test.com")
    event = make_event(db, owner)
    add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    faces = get_engine().detect_bytes((FIXTURES / "obama2.jpg").read_bytes())
    face = max(faces, key=lambda f: f.area)
    guest = Guest(event_id=event.id, email="delete-guest@test.com", embedding=to_bytes(face.embedding),
                  consent_text_version="test")
    db.add(guest)
    db.commit()
    matching.match_guest(db, guest)
    db.commit()
    guest_id = guest.id
    assert db.scalar(select(Match).where(Match.guest_id == guest_id)) is not None

    resp = client.post(f"/g/{guest.token}/delete")
    assert resp.status_code == 200
    db.expunge_all()  # the delete happened through a different session (the app's own); drop our identity map
    assert db.get(Guest, guest_id) is None
    assert db.scalar(select(Match).where(Match.guest_id == guest_id)) is None


def test_purge_expired_removes_event_and_files(db):
    owner = make_photographer(db, "purge-owner@test.com")
    event = make_event(db, owner, retention_days=1)
    photo = add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    event_id = event.id
    photo_path = storage.photo_path(event.id, photo.storage_key, "original")
    assert photo_path.exists()

    event.created_at = utcnow() - timedelta(days=2)
    db.commit()

    removed = matching.purge_expired(db)
    assert removed == 1
    assert db.get(Event, event_id) is None
    assert db.scalar(select(Face).where(Face.event_id == event_id)) is None
    assert not photo_path.exists()
    assert not storage.event_dir(event_id).exists()
