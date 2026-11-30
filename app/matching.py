"""Matching between guest selfies and faces found in event photos, plus the background worker.

The worker uses the database as its queue (photos with status 'pending'), so nothing is lost on restart.
Production can move this to SQS or Celery with no change to the matching functions.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import timedelta

import numpy as np
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import mailer, storage
from .config import settings
from .db import Event, Face, Guest, Match, Photo, SessionLocal, utcnow
from .faces import distances, from_bytes, get_engine, to_bytes

log = logging.getLogger("snapmatch.worker")


def event_stats(db: Session, event: Event) -> dict:
    by_status = dict(db.execute(select(Photo.status, func.count()).where(Photo.event_id == event.id)
                                .group_by(Photo.status)).all())
    return {
        "photos": sum(by_status.values()),
        "pending": by_status.get("pending", 0),
        "failed": by_status.get("failed", 0),
        "faces": db.scalar(select(func.count()).select_from(Face).where(Face.event_id == event.id)) or 0,
        "guests": db.scalar(select(func.count()).select_from(Guest).where(Guest.event_id == event.id)) or 0,
        "verified": db.scalar(select(func.count()).select_from(Guest)
                              .where(Guest.event_id == event.id, Guest.verified_at.is_not(None))) or 0,
        "matches": db.scalar(select(func.count()).select_from(Match).join(Guest)
                             .where(Guest.event_id == event.id)) or 0,
    }


def match_guest(db: Session, guest: Guest) -> int:
    """Compare a guest against every approved, non-reported face already indexed in the event."""
    event = db.get(Event, guest.event_id)
    rows = db.execute(select(Face.photo_id, Face.embedding).join(Photo, Photo.id == Face.photo_id)
                      .where(Face.event_id == guest.event_id, Photo.approved.is_(True),
                             Photo.reported.is_(False))).all()
    if not rows:
        return 0
    matrix = np.stack([from_bytes(r.embedding) for r in rows])
    d = distances(from_bytes(guest.embedding), matrix)
    best: dict[int, float] = {}
    for (photo_id, _), dist in zip(rows, d):
        if dist <= event.match_threshold and dist < best.get(photo_id, 9):
            best[photo_id] = float(dist)
    return _add_matches(db, guest.id, best)


def match_photo(db: Session, photo: Photo) -> int:
    """Compare faces of a newly indexed photo against every guest of the event.

    Skips unapproved or reported photos (see docs/09-guest-uploads.md); call this again
    once a photo is approved, or after a report is cleared, to catch it up.
    """
    if not photo.approved or photo.reported:
        return 0
    event = photo.event
    guests = db.scalars(select(Guest).where(Guest.event_id == photo.event_id)).all()
    if not guests or not photo.faces:
        return 0
    faces = np.stack([from_bytes(f.embedding) for f in photo.faces])
    total = 0
    for g in guests:
        d = distances(from_bytes(g.embedding), faces)
        dist = float(d.min())
        if dist <= event.match_threshold:
            total += _add_matches(db, g.id, {photo.id: dist})
    return total


def _add_matches(db: Session, guest_id: int, best: dict[int, float]) -> int:
    existing = set(db.scalars(select(Match.photo_id).where(Match.guest_id == guest_id)).all())
    added = 0
    for photo_id, dist in best.items():
        if photo_id not in existing:
            db.add(Match(guest_id=guest_id, photo_id=photo_id, distance=dist))
            added += 1
    return added


def process_photo(db: Session, photo: Photo) -> None:
    try:
        path = storage.photo_path(photo.event_id, photo.storage_key, "original")
        found = get_engine().detect(Image.open(path))
        for f in found:
            db.add(Face(photo_id=photo.id, event_id=photo.event_id, embedding=to_bytes(f.embedding),
                        box=",".join(map(str, f.box))))
        photo.face_count = len(found)
        photo.status = "done"
        db.flush()
        db.refresh(photo)
        match_photo(db, photo)
    except Exception as exc:  # noqa: BLE001
        log.exception("photo %s failed", photo.id)
        photo.status = "failed"
        photo.error = str(exc)[:500]
    db.commit()


def process_pending(db: Session, limit: int = 20) -> int:
    photos = db.scalars(select(Photo).where(Photo.status == "pending").order_by(Photo.id).limit(limit)).all()
    for p in photos:
        process_photo(db, p)
    return len(photos)


def notify_guests(db: Session) -> int:
    """Email verified guests about matches they have not been told about, at most once per debounce window.

    If the daily send cap is reached, stop here: the remaining matches stay un-notified
    (queued) and are picked up again on the next call, once the cap resets.
    """
    sent = 0
    now = utcnow()
    window = timedelta(seconds=settings.notify_debounce_seconds)
    guests = db.scalars(select(Guest).where(Guest.verified_at.is_not(None))).all()
    for g in guests:
        fresh = [m for m in g.matches if not m.notified and not m.hidden]
        if not fresh:
            continue
        if g.last_notified_at and now - g.last_notified_at < window:
            continue
        try:
            mailer.send_new_photos(g.email, g.event.name, g.token, len(fresh), db=db)
        except mailer.MailCapReached:
            log.warning("daily mail cap reached, leaving remaining notifications queued")
            break
        for m in fresh:
            m.notified = True
        g.last_notified_at = now
        sent += 1
    db.commit()
    return sent


def purge_expired(db: Session) -> int:
    """Delete events past their retention period, with all photos, faces and guest data."""
    now = utcnow()
    removed = 0
    for event in db.scalars(select(Event)).all():
        if event.expires_at <= now:
            storage.delete_event(event.id)
            db.query(Face).filter(Face.event_id == event.id).delete()
            db.delete(event)
            removed += 1
    db.commit()
    return removed


def run_once() -> None:
    with SessionLocal() as db:
        process_pending(db)
        notify_guests(db)


class Worker(threading.Thread):
    daemon = True

    def __init__(self) -> None:
        super().__init__(name="snapmatch-worker")
        self._stop_event = threading.Event()
        self._last_purge = 0.0

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                run_once()
                if time.time() - self._last_purge > 3600:
                    with SessionLocal() as db:
                        purge_expired(db)
                    self._last_purge = time.time()
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
            self._stop_event.wait(settings.worker_interval)

    def stop(self) -> None:
        self._stop_event.set()
