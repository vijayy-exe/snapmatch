"""Shared "bring a photo into an event" logic, used by the browser upload route,
"Import from folder", and "Watch a folder" (O5, docs/13) -- one place for the sha1
dedupe rule so all three paths behave identically."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import seq, storage
from .db import Event, Photo

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def import_photo_bytes(db: Session, event: Event, data: bytes, original_name: str,
                       source: str = "photographer") -> str:
    """Returns "saved", "duplicate" (same sha1 already in this event) or "invalid"
    (not a readable image). Does not commit -- the caller batches many of these."""
    sha1 = storage.sha1_of(data)
    if sha1 and db.scalar(select(Photo.id).where(Photo.event_id == event.id, Photo.sha1 == sha1)):
        return "duplicate"
    try:
        key, w, h, sha1 = storage.save_photo(event.id, data)
    except ValueError:
        return "invalid"
    db.add(Photo(event_id=event.id, original_name=original_name[:300], storage_key=key, width=w, height=h,
                source=source, sha1=sha1, seq=seq.next_photo_seq(db, event.id)))
    return "saved"


def import_from_folder(db: Session, event: Event, folder: str, source: str = "photographer") -> dict:
    """Recursive import (docs/13 O5 "Import from folder"). Reads each file fully
    into memory one at a time -- fine for photo-sized files, and keeps this
    identical in behavior to the browser upload path, which does the same."""
    root = Path(folder)
    saved = duplicate = invalid = 0
    if not root.is_dir():
        return {"error": "not_a_folder", "saved": 0, "duplicate": 0, "invalid": 0}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            invalid += 1
            continue
        result = import_photo_bytes(db, event, data, path.name, source=source)
        if result == "saved":
            saved += 1
        elif result == "duplicate":
            duplicate += 1
        else:
            invalid += 1
    db.commit()
    return {"saved": saved, "duplicate": duplicate, "invalid": invalid}
