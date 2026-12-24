"""Matching between guest selfies and faces found in event photos, plus the background worker.

The worker uses the database as its queue (photos with status 'pending'), so nothing is lost on restart.
Production can move this to SQS or Celery with no change to the matching functions.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures.process import BrokenProcessPool
import time
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import importing, mailer, pool, rate, seq, storage
from .config import settings
from .db import Event, Face, Guest, GuestVector, Match, Photo, SessionLocal, utcnow
from .faces import distances, from_bytes

WATCH_FOLDER_INTERVAL = 10  # docs/13 O5 "Watch a folder... every 10s"

log = logging.getLogger("snapmatch.worker")

# Held while matches are worked out and saved. The worker (a new photo) and a guest (a new
# selfie, "Me", "Not me") both read the current matches, decide what they should be, and
# write the difference. Overlapping, each could insert the same guest and photo, and the
# loser failed on the unique constraint: a guest saw an error, or a photo was marked failed.
WRITE_LOCK = threading.RLock()


def _matchable(face: Face) -> bool:
    """Whether a stored face is good enough to carry an identity.

    A face is kept in the database either way -- dropping it would mean the photo
    gets re-detected on a rescan and the face silently reappears -- but a 20px,
    motion-blurred face at the back of a crowd is noise, and matching against it
    only produces false matches for whoever it happens to land nearest.

    height_px == 0 means "written before these columns existed": such a face is
    matched (the old behaviour) rather than silently dropped from every gallery
    until someone runs app.tools.rescan_faces.
    """
    if face.height_px and face.height_px < settings.min_face_px:
        return False
    if settings.min_det_score and face.det_score < settings.min_det_score:
        return False
    if settings.min_face_sharpness and face.sharpness and face.sharpness < settings.min_face_sharpness:
        return False
    return True


def _guest_vectors(db: Session, event_id: int) -> dict[int, dict[str, np.ndarray]]:
    """Per guest: the stack of vectors they are, and the stack they are not.

    Falls back to Guest.embedding for a guest with no `selfie` row yet, so a
    database that has not been through the phase 1 migration still matches.

    Queried straight from guest_vectors rather than through Guest.vectors on
    purpose: callers add a vector and immediately re-match (that is exactly what
    "Not me" does), and a relationship collection loaded earlier in the same
    session would still be the pre-insert one -- so the new negative would be
    silently ignored and the rematch would appear to do nothing.
    """
    guests = db.scalars(select(Guest).where(Guest.event_id == event_id)).all()
    if not guests:
        return {}
    by_guest: dict[int, dict[str, list[np.ndarray]]] = {
        g.id: {"positive": [], "negative": []} for g in guests}
    rows = db.execute(
        select(GuestVector.guest_id, GuestVector.kind, GuestVector.vector)
        .where(GuestVector.guest_id.in_(list(by_guest)))
    ).all()
    for guest_id, kind, vector in rows:
        bucket = "negative" if kind == "negative" else "positive"
        if kind in ("selfie", "confirmed", "negative"):
            by_guest[guest_id][bucket].append(from_bytes(vector))
    out: dict[int, dict[str, np.ndarray]] = {}
    for g in guests:
        positive = by_guest[g.id]["positive"]
        negative = by_guest[g.id]["negative"]
        if not positive and g.embedding:
            positive = [from_bytes(g.embedding)]
        if not positive:
            continue
        out[g.id] = {
            "positive": np.stack(positive),
            "negative": np.stack(negative) if negative else np.zeros((0, 128), dtype=np.float32),
        }
    return out


def _face_to_guest_distance(face_vec: np.ndarray, vecs: dict[str, np.ndarray]) -> float | None:
    """Distance from one face to one guest, or None if the guest has rejected it.

    The distance is to the *nearest* of the guest's own vectors, so a guest who has
    confirmed themselves in this venue's light matches other photos from the same
    event far better than their one selfie at the door would.

    A face nearer to something the guest said "Not me" to than to the guest
    themselves is rejected outright -- this is what stops a sibling's face
    reappearing every time matching re-runs.
    """
    own = float(distances(face_vec, vecs["positive"]).min())
    if vecs["negative"].size:
        if float(distances(face_vec, vecs["negative"]).min()) <= own:
            return None
    return own


FACE_CHUNK = 4096  # bounds the distance matrix to a few MB per chunk


def _stack_owned(blocks: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """One matrix of every guest's vectors, plus which guest owns each row."""
    rows, owners = [], []
    for index, block in enumerate(blocks):
        if block.size:
            rows.append(np.asarray(block, dtype=np.float64))
            owners.append(np.full(len(block), index, dtype=np.int32))
    if not rows:
        return np.zeros((0, 128)), np.zeros(0, dtype=np.int32)
    return np.concatenate(rows), np.concatenate(owners)


def _min_distance_per_guest(faces: np.ndarray, vecs: np.ndarray, owners: np.ndarray,
                            guest_count: int) -> np.ndarray:
    """(len(faces), guest_count) -- each face's distance to each guest's nearest vector.

    One matmul for the whole block instead of a Python loop with a NumPy call per
    (face, guest) pair. Uses ||a-b||^2 = |a|^2 + |b|^2 - 2a.b, in float64: in
    float32 that identity loses enough precision (these distances sit around
    0.3-1.0) to flip a decision sitting right on a threshold.
    """
    out = np.full((len(faces), guest_count), np.inf)
    if not len(vecs) or not len(faces):
        return out
    gram = faces @ vecs.T
    d2 = (faces * faces).sum(1)[:, None] + (vecs * vecs).sum(1)[None, :] - 2.0 * gram
    np.maximum(d2, 0.0, out=d2)
    dist = np.sqrt(d2)
    for guest_index in range(guest_count):
        columns = owners == guest_index
        if columns.any():
            out[:, guest_index] = dist[:, columns].min(axis=1)
    return out


def _desired_matches(db: Session, event: Event, photos: list[Photo]) -> dict[tuple[int, int], tuple[float, str]]:
    """Work out what the matches for these photos *should* be, from scratch.

    Deliberately resolved across all guests at once rather than one guest at a
    time, because "one face, one guest" needs the runner-up: a face only becomes a
    strong match if its best guest is clearly better than the second best. Two
    siblings who are near-equidistant from one face therefore get a `maybe` each
    and an "Is this you?" prompt, instead of the photo appearing in both galleries.

    Returns {(guest_id, photo_id): (distance, band)}.
    """
    vectors = _guest_vectors(db, event.id)
    desired: dict[tuple[int, int], tuple[float, str]] = {}
    if not vectors:
        return desired

    guest_ids = list(vectors)
    positives, positive_owners = _stack_owned([vectors[g]["positive"] for g in guest_ids])
    negatives, negative_owners = _stack_owned([vectors[g]["negative"] for g in guest_ids])

    # Flatten every matchable face in the event into one list, so the distance
    # work is a handful of large matrix operations rather than one per face per
    # guest. Measured 5 Dec: 4,000 photos x 150 guests went from 14.7s to well
    # under a second, which is what makes an event this size usable at all --
    # this runs on every guest signup and every "Me"/"Not me" tap.
    flat_faces: list[np.ndarray] = []
    owners_photo: list[int] = []
    for photo in photos:
        for face in photo.faces:
            if _matchable(face):
                flat_faces.append(from_bytes(face.embedding))
                owners_photo.append(photo.id)
    if not flat_faces:
        return desired

    # photo -> {guest_id: (distance, band)}, enforcing "one face per guest per
    # photo" by keeping only that guest's nearest face in each photo.
    best: dict[int, dict[int, tuple[float, str]]] = defaultdict(dict)
    margin = settings.match_margin
    for start in range(0, len(flat_faces), FACE_CHUNK):
        block = np.stack(flat_faces[start:start + FACE_CHUNK]).astype(np.float64)
        photo_ids = owners_photo[start:start + FACE_CHUNK]
        own = _min_distance_per_guest(block, positives, positive_owners, len(guest_ids))
        if len(negatives):
            against = _min_distance_per_guest(block, negatives, negative_owners, len(guest_ids))
            # Rejected: nearer to something this guest said "Not me" to than to
            # the guest themselves. inf takes it out of the ranking entirely.
            own = np.where(against <= own, np.inf, own)

        order = np.argsort(own, axis=1)
        nearest_index = order[:, 0]
        nearest = own[np.arange(len(block)), nearest_index]
        if own.shape[1] > 1:
            runner_up = own[np.arange(len(block)), order[:, 1]]
        else:
            runner_up = np.full(len(block), np.inf)

        # The gap to the runner-up, left at inf wherever there isn't a finite one
        # (only one guest, or every other guest rejected this face). Computed with
        # `where=` rather than letting inf - inf produce a nan and a warning; the
        # outcome was already right, the nan was just noise.
        gap = np.full(len(block), np.inf)
        np.subtract(runner_up, nearest, out=gap,
                    where=np.isfinite(runner_up) & np.isfinite(nearest))
        clear = gap >= margin
        strong = (nearest <= event.match_threshold) & clear
        maybe = ~strong & (nearest <= event.maybe_threshold)

        for row in np.flatnonzero(strong | maybe):
            distance = float(nearest[row])
            guest_id = guest_ids[int(nearest_index[row])]
            band = "strong" if strong[row] else "maybe"
            photo_id = photo_ids[row]
            previous = best[photo_id].get(guest_id)
            if previous is None or distance < previous[0]:
                best[photo_id][guest_id] = (distance, band)

    for photo_id, per_guest in best.items():
        for guest_id, value in per_guest.items():
            desired[(guest_id, photo_id)] = value
    return desired


def _reconcile(db: Session, event: Event, photos: list[Photo],
               desired: dict[tuple[int, int], tuple[float, str]]) -> int:
    """Make the stored matches for these photos equal `desired`, preserving the
    things that are the guest's own decisions or already-sent state.

    Rows the guest has decided on themselves are never deleted: `confirmed` ("Me")
    because they have told us the truth about it, and `hidden` ("Not me") because
    G8's "Not me list" offers restoring it and needs the row to still exist --
    "Not me" also adds a negative vector, which would otherwise make the very next
    recompute delete the row the guest might want back. `notified` survives on
    rows that stay, so nobody is emailed twice about the same photo.
    """
    photo_ids = {p.id for p in photos}
    if not photo_ids:
        return 0
    existing = db.scalars(select(Match).where(Match.photo_id.in_(photo_ids))).all()
    by_key = {(m.guest_id, m.photo_id): m for m in existing}
    added = 0
    for key, match in by_key.items():
        if match.confirmed or match.hidden:
            continue  # the guest's own answer wins over anything computed
        if key not in desired:
            db.delete(match)
    for key, (dist, band) in desired.items():
        match = by_key.get(key)
        if match is None:
            guest_id, photo_id = key
            db.add(Match(guest_id=guest_id, photo_id=photo_id, distance=dist, band=band,
                         seq=seq.next_match_seq(db, event.id)))
            added += 1
        elif not match.confirmed:
            match.distance = dist
            match.band = band
    return added


def match_photo(db: Session, photo: Photo) -> int:
    """Recompute matches for one newly indexed photo. Returns new matches added."""
    event = photo.event
    if event is None:
        return 0
    desired = _desired_matches(db, event, [photo])
    return _reconcile(db, event, [photo], desired)


def _photos_with_faces(db: Session, event_id: int) -> list[Photo]:
    return db.scalars(
        select(Photo).where(Photo.event_id == event_id, Photo.face_count > 0,
                            Photo.approval == "approved").order_by(Photo.id)
    ).all()


def rematch_event(db: Session, event_id: int) -> int:
    """Recompute every match in one event from scratch.

    Event-wide rather than per-guest on purpose: "one face, one guest" means one
    guest's answer legitimately changes other guests' matches. If A confirms a
    face, B -- who was a `maybe` on that same face -- should lose it. A per-guest
    recompute could not see that.

    Cheap enough to do outright at wedding scale: a few thousand faces against a
    few dozen guests is a NumPy distance matrix of well under a million floats.
    """
    event = db.get(Event, event_id)
    if event is None:
        return 0
    photos = _photos_with_faces(db, event_id)
    desired = _desired_matches(db, event, photos)
    return _reconcile(db, event, photos, desired)


def rematch_guest(db: Session, guest_id: int) -> int:
    """Recompute after one guest's vectors change (new selfie, Me, Not me).

    Delegates to the whole event for the reason explained in rematch_event.
    """
    guest = db.get(Guest, guest_id)
    if guest is None:
        return 0
    return rematch_event(db, guest.event_id)


def nearest_face(db: Session, guest: Guest, photo_id: int) -> Face | None:
    """The face in this photo that this guest best matches.

    Matches record a photo, not a face, so this recovers which face a decision like
    "Not me" is actually about. Skips faces the guest has already rejected, so
    dismissing one lookalike in a photo points at the next one rather than the same
    one forever.
    """
    vectors = _guest_vectors(db, guest.event_id)
    vecs = vectors.get(guest.id)
    if vecs is None:
        return None
    faces = db.scalars(select(Face).where(Face.photo_id == photo_id)).all()
    best: tuple[float, Face] | None = None
    for face in faces:
        if not _matchable(face):
            continue
        dist = _face_to_guest_distance(from_bytes(face.embedding), vecs)
        if dist is None:
            continue
        if best is None or dist < best[0]:
            best = (dist, face)
    return best[1] if best else None


def add_guest_vector(db: Session, guest_id: int, kind: str, vector: bytes,
                     source_face_id: int | None = None) -> None:
    """Record one more thing a guest does (`confirmed`) or does not (`negative`)
    look like. Idempotent per source face, so tapping twice does not stack rows."""
    if source_face_id is not None:
        existing = db.scalar(select(GuestVector).where(
            GuestVector.guest_id == guest_id, GuestVector.kind == kind,
            GuestVector.source_face_id == source_face_id))
        if existing is not None:
            return
    db.add(GuestVector(guest_id=guest_id, kind=kind, vector=vector, source_face_id=source_face_id))


def drop_guest_vectors(db: Session, guest_id: int, kind: str, source_face_id: int) -> None:
    """Undo one add_guest_vector -- used when a guest restores a photo they had
    dismissed, so the negative that dismissal created stops rejecting that face."""
    db.query(GuestVector).filter(
        GuestVector.guest_id == guest_id, GuestVector.kind == kind,
        GuestVector.source_face_id == source_face_id).delete(synchronize_session=False)


def match_guest(db: Session, guest: Guest) -> int:
    """Match a guest who has just signed up against everything already indexed.

    Returns the number of photos now visible to *this* guest, not the number of
    rows written across the event -- it is shown to the guest as "N photos found".
    """
    rematch_event(db, guest.event_id)
    db.flush()
    return db.scalar(
        select(func.count()).select_from(Match)
        .where(Match.guest_id == guest.id, Match.hidden.is_(False),
               (Match.band == "strong") | (Match.confirmed.is_(True)))
    ) or 0


def _apply_detection_result(db: Session, photo: Photo, found: list) -> None:
    for f in found:
        db.add(Face(photo_id=photo.id, event_id=photo.event_id, embedding=f.embedding,
                    box=",".join(map(str, f.box)),
                    height_px=getattr(f, "height_px", 0), det_score=getattr(f, "det_score", 0.0),
                    sharpness=getattr(f, "sharpness", 0.0)))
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
        with WRITE_LOCK:
            _apply_detection_result(db, photo, found)
            db.commit()
    except Exception as exc:  # noqa: BLE001
        _mark_failed(db, photo, exc)


# A photo that kills a face worker (out of memory, a crash in dlib) breaks the whole pool,
# so every photo in that batch fails with BrokenProcessPool, guilty or not. Those stay
# pending and are retried one at a time; one that breaks a worker twice is set aside.
_pool_deaths: dict[int, int] = {}
_isolate_until = 0.0
SET_ASIDE_AFTER = 2


def _selfies_waiting() -> bool:
    """Selfies queued on the edge (docs/20-edge.md); on the tunnel path selfies already
    jump the queue through their own pool."""
    from . import edge
    link = edge.active()
    return bool(link and link.state.queue > 0)


def process_pending(db: Session, limit: int = 20) -> int:
    """Submits every pending photo to the pool *before* waiting on any of them, so a
    backlog is spread across all photo workers at once (docs/11 architecture rule 2) --
    submitting and blocking one at a time would only ever use one core, no matter how
    many workers the pool has."""
    # A guest's photo waits for the organiser's approval before anyone's face is looked for.
    global _isolate_until
    if time.time() < _isolate_until:
        limit = 1  # find which photo breaks the worker
    elif _selfies_waiting():
        limit = min(limit, 2)  # guests are waiting: leave most cores to their selfies
    photos = db.scalars(select(Photo).where(Photo.status == "pending", Photo.approval == "approved")
                        .order_by(Photo.id).limit(limit)).all()
    if not photos:
        return 0
    jobs = [(p, pool.submit_photo(str(storage.photo_path(p.event_id, p.storage_key, "original")))) for p in photos]
    for p, future in jobs:
        try:
            try:
                found = future.result()
            except BrokenProcessPool:
                _isolate_until = time.time() + 600
                deaths = _pool_deaths[p.id] = _pool_deaths.get(p.id, 0) + 1
                if len(jobs) == 1 and deaths >= SET_ASIDE_AFTER:
                    raise RuntimeError("This photo stopped the face search twice, so it was set aside. "
                                       "Try opening and re-saving it, then add it again.") from None
                log.warning("face worker died during a batch; photo %s will be retried on its own", p.id)
                db.rollback()
                continue
            with WRITE_LOCK:
                if db.scalar(select(Photo.id).where(Photo.id == p.id)) is None:
                    db.expunge(p)  # deleted while it was being searched for faces
                    continue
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
        if g.event.gallery_closed:
            continue
        # Only photos the guest will actually find in the gallery: not the "maybe" ones,
        # and not ones the organiser has hidden.
        fresh = [m for m in g.matches if not m.notified and not m.hidden
                 and (m.band == "strong" or m.confirmed) and not m.photo.hidden]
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
        result = importing.import_from_folder(db, event, event.watch_folder, source="watch_folder",
                                              skip_seen=True)
        imported += result.get("saved", 0)
    return imported


def purge_expired(db: Session, only_event_id: int, *, confirmed: bool = False) -> int:
    """Delete ONE expired event the organiser named, with all photos, faces and guest data.

    Never runs by itself (decided 24 Dec 2026): no start, restart or running app can delete
    an event. Only app.tools.purge calls it, with the event id and --yes. There is no
    "all expired events" mode and no setting that turns an automatic purge back on."""
    if not confirmed:
        raise PermissionError("deleting an event needs the organiser's confirmation")
    now = utcnow()
    removed = 0
    query = select(Event).where(Event.id == only_event_id)
    for event in db.scalars(query).all():
        if event.expires_at <= now:
            log.info("event %s is past its retention date, deleting it", event.id)
            storage.delete_event(event.id)
            # guest_vectors before faces: its rows reference faces.id, and this is a
            # bulk delete, so nothing else would clear them. They hold face vectors
            # derived from guests, so the retention purge has to take them too.
            guest_ids = select(Guest.id).where(Guest.event_id == event.id)
            db.query(GuestVector).filter(GuestVector.guest_id.in_(guest_ids)).delete(synchronize_session=False)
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
        self._watcher = threading.Thread(target=self._watch_folders, name="snapmatch-watch", daemon=True)

    def _watch_folders(self) -> None:
        """On its own thread: copying in a full memory card takes minutes, and the photos
        already in should be searched for faces meanwhile, not after the last one."""
        while not self._stop_event.is_set():
            try:
                with SessionLocal() as db:
                    scan_watch_folders(db)
            except Exception:  # noqa: BLE001
                log.exception("watch folder error")
            self._stop_event.wait(WATCH_FOLDER_INTERVAL)

    def run(self) -> None:
        self._watcher.start()
        while not self._stop_event.is_set():
            try:
                run_once()
            except Exception:  # noqa: BLE001
                log.exception("worker loop error")
            self._stop_event.wait(settings.worker_interval)

    def stop(self) -> None:
        self._stop_event.set()
