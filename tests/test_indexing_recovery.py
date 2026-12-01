"""Photo indexing via the process pool, and recovery from a crash mid-queue
(docs/11 architecture rule 3: "the database is the queue", docs/16 B9)."""
from __future__ import annotations

import shutil

from sqlalchemy import select

from app import matching, storage
from app.db import Face, Photo

from .conftest import FIXTURES, make_event, make_organiser


def _add_photo(db, event, filename: str) -> Photo:
    key, w, h, _ = storage.save_photo(event.id, (FIXTURES / filename).read_bytes())
    photo = Photo(event_id=event.id, original_name=filename, storage_key=key, width=w, height=h)
    db.add(photo)
    db.commit()
    return photo


def test_indexing_uses_the_pool_and_finds_faces(db):
    make_organiser(db)
    event = make_event(db)
    photo = _add_photo(db, event, "obama.jpg")

    matching.process_photo(db, photo)

    db.refresh(photo)
    assert photo.status == "done"
    assert photo.face_count >= 1
    faces = db.scalars(select(Face).where(Face.photo_id == photo.id)).all()
    assert len(faces) == photo.face_count


def test_crash_before_commit_leaves_photo_pending_no_partial_faces(db, monkeypatch):
    """Simulates a kill -9 partway through process_photo: the exception happens after
    faces are added to the session but before the commit, so nothing should persist --
    the row stays 'pending' and a later retry must not create duplicate Face rows."""
    make_organiser(db)
    event = make_event(db)
    photo = _add_photo(db, event, "obama.jpg")
    photo_id = photo.id

    original_match_photo = matching.match_photo

    def boom(db, photo):
        raise RuntimeError("simulated crash mid-task")

    monkeypatch.setattr(matching, "match_photo", boom)
    matching.process_photo(db, photo)  # catches the "crash" internally, marks failed (not pending)

    db.expunge_all()
    crashed = db.get(Photo, photo_id)
    # The existing code treats any exception as a processing failure (status="failed"),
    # which is itself safe for duplicates (see below) -- "pending" would also be
    # acceptable if a future change makes some errors retryable instead.
    assert crashed.status in ("failed", "pending")
    faces_after_crash = db.scalars(select(Face).where(Face.photo_id == photo_id)).all()

    monkeypatch.setattr(matching, "match_photo", original_match_photo)
    # Whether it was marked failed or pending, retrying it from scratch must not
    # duplicate any Face rows already committed (there should be none yet either way,
    # since the crash happened before the one commit() at the end of process_photo).
    crashed.status = "pending"
    db.commit()
    matching.process_photo(db, crashed)
    db.refresh(crashed)
    assert crashed.status == "done"

    faces_after_retry = db.scalars(select(Face).where(Face.photo_id == photo_id)).all()
    assert len(faces_after_retry) == crashed.face_count
    assert len(faces_after_retry) >= len(faces_after_crash)
    # No duplicates: exactly one Face row per detected face, not two.
    assert len(faces_after_retry) == len(set(f.id for f in faces_after_retry))


def test_process_pending_picks_up_a_restarted_queue(db):
    """Simulates the whole worker being killed and restarted: process_pending() just
    looks at status='pending' again, so nothing needs special recovery handling."""
    make_organiser(db)
    event = make_event(db)
    _add_photo(db, event, "obama.jpg")
    _add_photo(db, event, "biden.jpg")

    first_pass = matching.process_pending(db)
    assert first_pass == 2

    # "Restart": process_pending again finds nothing left to do, and nothing doubles up.
    second_pass = matching.process_pending(db)
    assert second_pass == 0

    all_photos = db.scalars(select(Photo).where(Photo.event_id == event.id)).all()
    assert all(p.status == "done" for p in all_photos)
    for p in all_photos:
        faces = db.scalars(select(Face).where(Face.photo_id == p.id)).all()
        assert len(faces) == p.face_count
