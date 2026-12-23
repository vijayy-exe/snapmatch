"""Per-event increasing cursors for Photo.seq and Match.seq (docs/14 feed API:
"Photos added after cursor"). One writer process (docs/11 rule 4), so an in-memory
counter per event, lazily seeded from the current max in the database, is enough --
no migration or extra table needed, and it survives a restart because the seed
query re-reads the real max every time the counter is first touched after start."""
from __future__ import annotations

import threading

from sqlalchemy import func, select
from sqlalchemy.orm import Session

_counters: dict[tuple[str, int], int] = {}
# Uploads, the worker and guest sign-ups run on different threads; two of them reading the
# same counter at once would hand out the same number twice.
_lock = threading.Lock()


def _next(db: Session, table: str, event_id: int, model, column) -> int:
    key = (table, event_id)
    with _lock:
        if key not in _counters:
            _counters[key] = db.scalar(select(func.max(column)).where(model.event_id == event_id)) or 0
        _counters[key] += 1
        return _counters[key]


def next_photo_seq(db: Session, event_id: int) -> int:
    from .db import Photo
    return _next(db, "photos", event_id, Photo, Photo.seq)


def next_match_seq(db: Session, event_id: int) -> int:
    from .db import Match, Guest
    # Match has no event_id column -- join through Guest for the max, but the
    # counter cache key only needs the event id, not the join expression.
    from sqlalchemy import select as _select
    key = ("matches", event_id)
    with _lock:
        if key not in _counters:
            _counters[key] = db.scalar(
                _select(func.max(Match.seq)).join(Guest).where(Guest.event_id == event_id)) or 0
        _counters[key] += 1
        return _counters[key]


def reset() -> None:
    """Test-only: forget cached counters so a fresh in-memory test database is read again."""
    _counters.clear()
