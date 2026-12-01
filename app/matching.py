"""Matching between guest selfies and faces found in event photos, plus the background worker.

The worker uses the database as its queue (photos with status 'pending'), so nothing is lost on restart.
Production can move this to SQS or Celery with no change to the matching functions.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import importing, mailer, pool, rate, seq, storage
from .config import settings
from .db import Event, Face, Guest, Match, Photo, SessionLocal, utcnow
from .faces import distances, from_bytes

WATCH_FOLDER_INTERVAL = 10  # docs/13 O5 "Watch a folder... every 10s"

log = logging.getLogger("snapmatch.worker")


def match_guest(db: Session, guest: Guest) -> int:
    """Compare a guest against every face already indexed in the event. Returns number of new matches."""
    event = db.get(Event, guest.event_id)
    rows = db.execute(select(Face.photo_id, Face.embedding).where(Face.event_id == guest.event_id)).all()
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
    """Compare faces of a newly indexed photo against every guest of the event."""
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
    if best:
        event_id = db.get(Guest, guest_id).event_id
    for photo_id, dist in best.items():
        if photo_id not in existing:
            db.add(Match(guest_id=guest_id, photo_id=photo_id, distance=dist,
                         seq=seq.next_match_seq(db, event_id)))
            added += 1
    return added


def _apply_detection_result(db: Session, photo: Photo, found: list) -> None:
    for f in found:
        db.add(Face(photo_id=photo.id, event_id=photo.event_id, embedding=f.embedding,
                    box=",".join(map(str, f.box))))
    photo.face_count = len(found)
    photo.status = "done"
    db.flush()
    db.refresh(photo)
    match_photo(db, photo)
    rate.record_completion()


def _mark_failed(db: Session, photo: Photo, exc: Exception) -> None:
    log.exception("photo %s failed", photo.id)
    # Undo this attempt's own Face inserts (flushed, not yet committed) before
    # recording the failure -- otherwise a later retry of a "failed" photo detects
    # faces again and adds a second, duplicate set on top of the first (docs/16 B9).
    db.rollback()
    photo.status = "failed"
    photo.error = str(exc)[:500]
    db.commit()


def process_photo(db: Session, photo: Photo) -> None:
    """One photo, blocking. For tests and single retries -- see process_pending for the
    batch path that actually uses every photo-pool worker at once."""
    try:
        path = storage.photo_path(photo.event_id, photo.storage_key, "original")
        found = pool.detect_photo_sync(str(path))  # runs in the face process pool
        _apply_detection_result(db, photo, found)
        db.commit()
    except Exception as exc:  # noqa: BLE001
        _mark_failed(db, photo, exc)


def process_pending(db: Session, limit: int = 20) -> int:
    """Submits every pending photo to the pool *before* waiting on any of them, so a
    backlog is spread across all photo workers at once (docs/11 architecture rule 2) --
    submitting and blocking one at a time would only ever use one core, no matter how
    many workers the pool has."""
    photos = db.scalars(select(Photo).where(Photo.status == "pending").order_by(Photo.id).limit(limit)).all()
    if not photos:
        return 0
    jobs = [(p, pool.submit_photo(str(storage.photo_path(p.event_id, p.storage_key, "original")))) for p in photos]
    for p, future in jobs:
        try:
            found = future.result()
            _apply_detection_result(db, p, found)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            _mark_failed(db, p, exc)
    return len(photos)


def notify_guests(db: Session) -> int:
    """Email verified guests about matches they have not been told about, at most
    once per debounce window, and a one-off reminder 3 days before an event's
    gallery closes (docs/14). Both respect mailer's daily send cap -- when it's
    reached, matches are simply left unmarked (not "notified"), so the next
    worker tick that has cap headroom again picks them right back up: the
    "queue the rest for next day" behavior, with no separate queue table."""
    sent = 0
    now = utcnow()
    window = timedelta(seconds=settings.notify_debounce_seconds)
    guests = db.scalars(select(Guest).where(Guest.verified_at.is_not(None))).all()
    for g in guests:
        # Email is now an optional extra (docs/14): no email, no opt-in, or the event not
        # having email delivery on all mean there is nothing to send here.
        if not g.email or not g.email_opt_in or not g.event.delivery_email:
            continue
        fresh = [m for m in g.matches if not m.notified and not m.hidden]
        if not fresh:
            continue
        if g.last_notified_at and now - g.last_notified_at < window:
            continue
        if not mailer.send_new_photos(db, g, len(fresh)):
            continue  # daily cap reached -- leave unmarked, retried on a later tick
        for m in fresh:
            m.notified = True
        g.last_notified_at = now
        sent += 1
    db.commit()
    sent += _send_closing_reminders(db)
    return sent


def _send_closing_reminders(db: Session) -> int:
    sent = 0
    today = utcnow().date()
    events = db.scalars(select(Event).where(Event.guest_view_until != "", Event.delivery_email.is_(True))).all()
    for event in events:
        try:
            close_date = datetime.strptime(event.guest_view_until, "%Y-%m-%d").date()
        except ValueError:
            continue
        days_left = (close_date - today).days
        if not (0 <= days_left <= 3):
            continue
        for g in db.scalars(select(Guest).where(Guest.event_id == event.id, Guest.email.is_not(None),
                                                Guest.email_opt_in.is_(True))).all():
            if mailer.already_sent(db, g.id, "reminder"):
                continue
            if mailer.send_reminder(db, g):
                sent += 1
    db.commit()
    return sent


def scan_watch_folders(db: Session) -> int:
    """O5 "Watch a folder": every event with a non-empty watch_folder gets rescanned
    -- import_from_folder's sha1 dedupe means a file already imported on a previous
    scan is silently skipped, so this is safe to call repeatedly on the same folder."""
    imported = 0
    events = db.scalars(select(Event).where(Event.watch_folder != "")).all()
    for event in events:
        result = importing.import_from_folder(db, event, event.watch_folder, source="watch_folder")
        imported += result.get("saved", 0)
    return imported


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
        self._last_watch_scan = 0.0

    def run(self) -> None:
        while not self._stop_event.is_set():
            try:
                run_once()
                if time.time() - self._last_watch_scan > WATCH_FOLDER_INTERVAL:
                    with SessionLocal() as db:
                        scan_watch_folders(db)
                    self._last_watch_scan = time.time()
                if time.time() - self._last_purge > 3600:
                    with SessionLocal() as db:
                        purge_expired(db)
                    self._last_purge = time.time()
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
            self._stop_event.wait(settings.worker_interval)

    def stop(self) -> None:
        self._stop_event.set()
