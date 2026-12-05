"""Gallery pages show a confidence score (0-100) derived from match distance."""
from __future__ import annotations

from app import matching
from app.db import Guest
from app.faces import get_engine, to_bytes

from .conftest import FIXTURES, add_photo, make_event, make_photographer


def test_confidence_score_shown_for_matched_photos(db, client):
    owner = make_photographer(db, "conf-owner@test.com")
    event = make_event(db, owner)
    add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    faces = get_engine().detect_bytes((FIXTURES / "obama2.jpg").read_bytes())
    face = max(faces, key=lambda f: f.area)
    guest = Guest(event_id=event.id, email="conf-guest@test.com", embedding=to_bytes(face.embedding),
                 consent_text_version="test")
    db.add(guest)
    db.commit()
    matching.match_guest(db, guest)
    db.commit()

    page = client.get(f"/g/{guest.token}").text
    assert "confidence" in page
    assert "%" in page

    from app.main import match_confidence
    scores = match_confidence(db, guest)
    assert len(scores) == 1
    score = next(iter(scores.values()))
    assert 0 <= score <= 100
    assert score > 0  # obama2.jpg vs obama.jpg matched, so it must be under the threshold distance


def test_confidence_is_zero_at_the_threshold_boundary(db):
    from app.main import match_confidence
    from app.db import Match

    owner = make_photographer(db, "conf-owner2@test.com")
    event = make_event(db, owner)
    photo = add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    guest = Guest(event_id=event.id, email="conf-boundary@test.com",
                 embedding=to_bytes(get_engine().detect_bytes((FIXTURES / "obama2.jpg").read_bytes())[0].embedding),
                 consent_text_version="test")
    db.add(guest)
    db.commit()
    db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=event.match_threshold))
    db.commit()

    scores = match_confidence(db, guest)
    assert scores[photo.id] == 0
