"""Phase 1 part 1 matching rules: one face one guest, margins, bands, negatives.

These build face vectors by hand rather than running dlib, so every distance in
the test is exact and the assertions are about the *rules*, not about whether a
model happens to put two photos 0.42 apart today. The trick is that all the
vectors differ only in their first component, so the Euclidean distance between
v(a) and v(b) is exactly |a - b| -- which makes "just inside the threshold" and
"0.02 nearer than the other guest" something the test can state precisely.
"""
from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import select

from app import matching
from app.db import Face, Guest, GuestVector, Match, Photo
from app.faces import to_bytes

from .conftest import make_event, make_organiser

GOOD_FACE_PX = 200  # comfortably above settings.min_face_px


def v(x: float) -> bytes:
    """A 128-d vector whose distance to v(y) is exactly |x - y|."""
    arr = np.zeros(128, dtype=np.float32)
    arr[0] = x
    return to_bytes(arr)


def add_photo(db, event, faces: list[bytes], height_px: int = GOOD_FACE_PX) -> Photo:
    photo = Photo(event_id=event.id, original_name="p.jpg", storage_key=f"k{len(faces)}-{id(faces)}",
                  status="done", face_count=len(faces))
    db.add(photo)
    db.flush()
    for vec in faces:
        db.add(Face(photo_id=photo.id, event_id=event.id, embedding=vec, box="0,0,100,100",
                    height_px=height_px, det_score=1.0, sharpness=500.0))
    db.flush()
    return photo


def add_guest(db, event, selfie: bytes) -> Guest:
    guest = Guest(event_id=event.id, embedding=selfie, consent_text_version="t1")
    db.add(guest)
    db.flush()
    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=selfie))
    db.flush()
    return guest


def shown(db, guest) -> list[int]:
    """Photo ids this guest would actually see (strong or confirmed, not hidden)."""
    rows = db.scalars(select(Match).where(Match.guest_id == guest.id, Match.hidden.is_(False))).all()
    return sorted(m.photo_id for m in rows if m.band == "strong" or m.confirmed)


def bands(db, guest) -> dict[int, str]:
    rows = db.scalars(select(Match).where(Match.guest_id == guest.id)).all()
    return {m.photo_id: m.band for m in rows}


def test_two_siblings_and_one_face_give_neither_a_strong_match(db):
    """The whole point of SNAP_MATCH_MARGIN: when two guests are near-equidistant
    from one face, nobody gets the photo in their gallery. Before this rule the
    same photo appeared in both siblings' galleries, and one of them was wrong."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    a = add_guest(db, event, v(0.00))
    b = add_guest(db, event, v(0.10))
    photo = add_photo(db, event, [v(0.05)])  # exactly 0.05 from each of them
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    assert shown(db, a) == [], "sibling A should not be shown an ambiguous face"
    assert shown(db, b) == [], "sibling B should not be shown an ambiguous face"
    # Whoever is nominally nearest may hold it as a "maybe" for an "Is this you?"
    # prompt, but a maybe is never a photo the guest can see.
    held = {**bands(db, a), **bands(db, b)}
    assert set(held.values()) <= {"maybe"}
    assert photo.id in held or not held


def test_clearly_nearer_late_guest_takes_the_face(db):
    """One face belongs to one guest. A guest who signs up later but is clearly
    nearer takes the photo, and it leaves the first guest's gallery."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    early = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.50)])  # 0.50 from early: inside the threshold
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()
    assert shown(db, early) == [photo.id], "with no one else around, early matches it"

    late = add_guest(db, event, v(0.48))  # 0.02 from the face, 0.48 clear of early
    db.commit()
    matching.rematch_guest(db, late.id)
    db.commit()

    assert shown(db, late) == [photo.id]
    assert shown(db, early) == [], "the face was never early's -- it should be gone now"


def test_negative_vector_blocks_a_face(db):
    """A face the guest said "Not me" to stops matching them, in this photo and in
    any other photo containing that same person."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    lookalike = v(0.30)
    first = add_photo(db, event, [lookalike])
    second = add_photo(db, event, [v(0.31)])  # the same person again, elsewhere
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()
    assert shown(db, guest) == sorted([first.id, second.id])

    matching.add_guest_vector(db, guest.id, "negative", lookalike)
    db.flush()
    matching.rematch_guest(db, guest.id)
    db.commit()

    assert shown(db, guest) == [], "the negative should clear both photos, not just the one"


def test_small_face_never_matches_however_close(db):
    """A face below SNAP_MIN_FACE_PX is stored but never matched: a tiny face in a
    crowd carries no reliable identity, and matching it only invents false photos."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    # Distance 0 -- a perfect match on the vector, and still refused on size alone.
    photo = add_photo(db, event, [v(0.00)], height_px=20)
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    assert shown(db, guest) == []
    assert db.scalars(select(Face).where(Face.photo_id == photo.id)).all(), "still stored, just not matched"


def test_face_with_unmeasured_height_still_matches(db):
    """height_px == 0 means "indexed before the column existed", not "tiny". Those
    faces keep matching, so the migration does not silently empty every gallery
    until app.tools.rescan_faces has run."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.10)], height_px=0)
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    assert shown(db, guest) == [photo.id]


def test_guest_matches_at_most_one_face_per_photo(db):
    """A guest standing next to someone who resembles them produces one match for
    that photo, not two."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.10), v(0.20)])  # both within the threshold
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    rows = db.scalars(select(Match).where(Match.guest_id == guest.id,
                                          Match.photo_id == photo.id)).all()
    assert len(rows) == 1
    assert rows[0].distance == pytest.approx(0.10), "and it should be the nearer of the two faces"


def test_maybe_band_for_a_face_just_past_the_threshold(db):
    """Between match_threshold and maybe_threshold a face is held as a candidate:
    not shown, but available for "Is this you?"."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.58)])  # past strong, inside maybe
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    assert bands(db, guest) == {photo.id: "maybe"}
    assert shown(db, guest) == []


def test_confirmed_match_survives_a_recompute_that_would_drop_it(db):
    """"Me" is the guest's own answer and outranks anything computed -- including a
    later recompute that would have given the face to someone else."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.50)])
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()

    match = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo.id))
    match.confirmed = True
    db.commit()

    # Someone far nearer turns up and would normally take the face outright.
    add_guest(db, event, v(0.50))
    db.commit()
    matching.rematch_event(db, event.id)
    db.commit()

    assert shown(db, guest) == [photo.id]


def test_delete_my_data_removes_guest_vectors(db):
    """CLAUDE.md privacy rule 3: "Delete my data" has to take the face vectors with
    it, and those now live in guest_vectors, not just guests.embedding."""
    make_organiser(db)
    event = make_event(db)
    guest = add_guest(db, event, v(0.00))
    matching.add_guest_vector(db, guest.id, "negative", v(0.9))
    db.commit()
    guest_id = guest.id
    assert db.scalars(select(GuestVector).where(GuestVector.guest_id == guest_id)).all()

    db.delete(guest)
    db.commit()

    assert db.scalars(select(GuestVector).where(GuestVector.guest_id == guest_id)).all() == []


def test_purge_removes_guest_vectors(db):
    """Same for the retention purge, which bulk-deletes rather than cascading."""
    from datetime import timedelta

    from app.db import utcnow
    make_organiser(db)
    event = make_event(db, retention_days=1)
    guest = add_guest(db, event, v(0.00))
    db.commit()
    guest_id = guest.id
    # Age the event past its retention window.
    event.created_at = utcnow() - timedelta(days=5)
    db.commit()

    matching.purge_expired(db, only_event_id=event.id, confirmed=True)

    assert db.scalars(select(GuestVector).where(GuestVector.guest_id == guest_id)).all() == []


def test_rules_hold_with_many_faces_and_guests(db):
    """Guards the vectorised matcher (5 Dec): the rules are now worked out with
    matrix operations over every face and guest at once, which is ~20x faster but
    much easier to get subtly wrong than the old per-face loop. A single face in a
    crowd scene must still go to exactly one guest, and only when it is clearly
    theirs."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    # 12 guests spread far apart, so each is unambiguous...
    guests = [add_guest(db, event, v(i * 2.0)) for i in range(12)]
    # ...and one photo with a face right on top of each of them, plus two faces
    # sitting exactly between guests 0 and 1, which nobody should win outright.
    photo = add_photo(db, event, [v(i * 2.0) for i in range(12)] + [v(1.0), v(1.0)])
    db.commit()

    matching.rematch_event(db, event.id)
    db.commit()

    for i, guest in enumerate(guests):
        assert shown(db, guest) == [photo.id], f"guest {i} should get the photo exactly once"
        rows = db.scalars(select(Match).where(Match.guest_id == guest.id,
                                              Match.photo_id == photo.id)).all()
        assert len(rows) == 1, "one row per guest per photo, however many faces match"
        assert rows[0].distance == pytest.approx(0.0, abs=1e-6)
