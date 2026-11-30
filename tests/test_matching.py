"""Obama's selfie should match photos containing him, and no others."""
from __future__ import annotations

import io

from app import matching
from app.db import Guest
from app.faces import get_engine, to_bytes

from .conftest import add_photo, make_event, make_photographer


def _submit_selfie(db, event, filename: str, email: str) -> Guest:
    from .conftest import fixture_bytes
    faces = get_engine().detect_bytes(fixture_bytes(filename))
    face = max(faces, key=lambda f: f.area)
    guest = Guest(event_id=event.id, email=email, embedding=to_bytes(face.embedding),
                  consent_text_version="test")
    db.add(guest)
    db.commit()
    return guest


def test_obama_matches_photos_with_obama_only(db):
    owner = make_photographer(db)
    event = make_event(db, owner)
    for name in ("obama.jpg", "two_people.jpg", "obama_and_biden.jpg", "biden.jpg", "rose_leslie.jpg"):
        add_photo(db, event, name)
    matching.process_pending(db)

    guest = _submit_selfie(db, event, "obama2.jpg", "obama@test.com")
    matching.match_guest(db, guest)
    db.commit()

    matched_names = {m.photo.original_name for m in guest.matches if not m.hidden}
    assert matched_names == {"obama.jpg", "two_people.jpg", "obama_and_biden.jpg"}
