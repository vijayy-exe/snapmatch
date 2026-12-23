"""Shared "bring a photo into an event" logic, used by the browser upload route,
"Import from folder", and "Watch a folder" (O5, docs/13) -- one place for the sha1
dedupe rule so all three paths behave identically.

Every photo is committed on its own. SQLite allows one writer at a time, and a folder
import used to stay one single write until its last file: for the minutes a few hundred
photos take, every guest signing up waited, then failed with "database is locked".
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import seq, storage
from .db import Event, Photo, SessionLocal

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}

log = logging.getLogger("snapmatch.import")


def import_photo_bytes(db: Session, event: Event, data: bytes, original_name: str,
                       source: str = "photographer", *, approval: str = "approved",
                       uploader_guest_id: int | None = None) -> str:
    """Returns "saved", "duplicate" (same sha1 already in this event) or "invalid"
    (not a readable image). Commits a saved photo straight away."""
    sha1 = storage.sha1_of(data)
    if sha1 and db.scalar(select(Photo.id).where(Photo.event_id == event.id, Photo.sha1 == sha1)):
        return "duplicate"
    try:
        key, w, h, sha1 = storage.save_photo(event.id, data)  # slow part, no lock held
    except ValueError:
        return "invalid"
    db.add(Photo(event_id=event.id, original_name=original_name[:300], storage_key=key, width=w, height=h,
                 source=source, sha1=sha1, seq=seq.next_photo_seq(db, event.id),
                 approval=approval, uploader_guest_id=uploader_guest_id))
    db.commit()
    return "saved"


def find_images(root: Path) -> list[Path]:
    # Hidden files are skipped: cards written by a Mac carry a "._IMG_1234.jpg" next to
    # every real photo, which only shows up as "could not be read".
    return [p for p in sorted(root.rglob("*"))
            if p.suffix.lower() in IMAGE_EXTENSIONS and not p.name.startswith(".") and p.is_file()]


# (event id, path) -> (size, modified time) of files the watched folder already dealt with,
# so a scan every 10 seconds does not read a whole memory card again each time.
_seen: dict[tuple[int, str], tuple[int, int]] = {}


def forget_seen(event_id: int) -> None:
    for key in [k for k in _seen if k[0] == event_id]:
        del _seen[key]


# Stop importing while less than this is free (24 Dec 2026): a full disk can corrupt the
# database and stops guests' selfies. Files not read yet are picked up on a later run.
IMPORT_MIN_FREE_BYTES = int(float(os.environ.get("SNAP_IMPORT_MIN_FREE_GB", "5")) * 1024 ** 3)


def disk_has_room() -> bool:
    from .config import settings
    try:
        return shutil.disk_usage(settings.data_dir).free >= IMPORT_MIN_FREE_BYTES
    except OSError:
        return True


def import_from_folder(db: Session, event: Event, folder: str, source: str = "photographer",
                       *, skip_seen: bool = False,
                       progress: Callable[[int, int, dict], None] | None = None) -> dict:
    """Recursive import (docs/13 O5 "Import from folder"), one file in memory at a time.

    With ``skip_seen``, a file whose size and modified time have not changed since the
    last scan is not opened again. A file still being copied fails to decode, and is
    picked up on a later scan because its size or time has moved on by then.
    """
    root = Path(folder).expanduser()
    counts = {"saved": 0, "duplicate": 0, "invalid": 0}
    if not root.is_dir():
        return {"error": "not_a_folder", **counts}
    paths = find_images(root)
    for done, path in enumerate(paths, 1):
        if not disk_has_room():
            log.warning("import paused for event %s: disk nearly full", event.id)
            return {"error": "disk_full", **counts}
        key = (event.id, str(path))
        try:
            stat = path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns)
            if skip_seen and _seen.get(key) == stamp:
                continue
            data = path.read_bytes()
        except OSError:
            counts["invalid"] += 1
            continue
        counts[import_photo_bytes(db, event, data, path.name, source=source)] += 1
        if skip_seen:
            _seen[key] = stamp
        if progress:
            progress(done, len(paths), counts)
    return counts


# ---------- background import (O5) ----------
@dataclass
class ImportJob:
    """What the photos page shows while a folder import runs."""
    running: bool = True
    done: int = 0
    total: int = 0
    saved: int = 0
    duplicate: int = 0
    invalid: int = 0
    error: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


_jobs: dict[int, ImportJob] = {}
_jobs_lock = threading.Lock()


def job_for(event_id: int) -> ImportJob | None:
    return _jobs.get(event_id)


def start_import(event_id: int, folder: str) -> ImportJob:
    """Import a folder on its own thread. One at a time per event: asking again while one
    runs returns the running one."""
    with _jobs_lock:
        current = _jobs.get(event_id)
        if current and current.running:
            return current
        job = _jobs[event_id] = ImportJob()

    def step(done: int, total: int, counts: dict) -> None:
        job.done, job.total = done, total
        job.saved, job.duplicate, job.invalid = counts["saved"], counts["duplicate"], counts["invalid"]

    def work() -> None:
        try:
            with SessionLocal() as db:
                event = db.get(Event, event_id)
                result = import_from_folder(db, event, folder, progress=step)
            job.saved, job.duplicate, job.invalid = result["saved"], result["duplicate"], result["invalid"]
            job.error = result.get("error", "")
        except Exception:  # noqa: BLE001
            log.exception("folder import failed for event %s", event_id)
            job.error = "failed"
        finally:
            job.running = False

    threading.Thread(target=work, name=f"snapmatch-import-{event_id}", daemon=True).start()
    return job
