"""Merge guest rows that are the same person signing up more than once.

    python -m app.tools.merge_duplicate_guests [--event ID] [--distance 0.45] [--apply]

Dry-run by default; nothing changes until ``--apply``.

**Why duplicates are not merely untidy.** Matching awards each face to its single
nearest guest, and only when that guest beats the runner-up by
``settings.match_margin`` (``app/matching.py``, ``_desired_matches``). Two rows for the
same person are each other's runner-up at a distance of nearly zero, so neither clears
the margin, neither gets a ``strong`` band, and **both galleries come back empty**. The
second signup does not just fail to help -- it silently empties the first one.

Observed on the development database on 2026-12-18: one person registered as guests 4, 5
and 10 (pairwise distances 0.22-0.23, against 0.62-0.75 to everyone else). 189 faces sat
under the event's match threshold and were discarded by the tie-break, and five of ten
guests saw zero photos.

``app/guest/app.py`` now refuses to create such a row in the first place. This tool is
for databases that already contain them.

**What merging does.** The oldest row of a group is kept, because its token is the one
already shared, bookmarked or emailed. Every vector, match decision and confirmation
belonging to the others is moved onto it, and the now-empty rows are deleted. Guest
decisions are preserved rather than recomputed: a "Not me" is a fact the guest told us,
and losing it would bring a dismissed lookalike straight back.
"""
from __future__ import annotations

import argparse
from collections import defaultdict

import numpy as np
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from ..config import settings
from ..db import Event, Guest, GuestVector, Match, SessionLocal
from ..faces import from_bytes

DEFAULT_DISTANCE = 0.45


def _guest_reference_vectors(db: Session, event_id: int) -> dict[int, list[np.ndarray]]:
    """Every positive vector per guest: the selfie plus anything they confirmed."""
    rows = db.execute(
        select(GuestVector.guest_id, GuestVector.vector)
        .join(Guest, Guest.id == GuestVector.guest_id)
        .where(Guest.event_id == event_id, GuestVector.kind.in_(("selfie", "confirmed")))
    ).all()
    out: dict[int, list[np.ndarray]] = defaultdict(list)
    for guest_id, vector in rows:
        out[guest_id].append(from_bytes(vector))
    return out


def _closest(a: list[np.ndarray], b: list[np.ndarray]) -> float:
    """Nearest distance between any vector of one guest and any of the other.

    Nearest rather than mean: a guest with several confirmed faces has vectors spread
    across angles and lighting, and an average of those is not a face anyone has. Two
    people are the same person if *some* pair of their looks coincides.
    """
    return min(float(np.linalg.norm(x - y)) for x in a for y in b)


def find_groups(db: Session, event_id: int, distance: float) -> list[list[int]]:
    """Groups of guest ids that are the same person, each sorted oldest first."""
    vectors = _guest_reference_vectors(db, event_id)
    ids = sorted(vectors)
    parent = {i: i for i in ids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, left in enumerate(ids):
        for right in ids[i + 1:]:
            if _closest(vectors[left], vectors[right]) <= distance:
                parent[find(right)] = find(left)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in ids:
        groups[find(i)].append(i)
    return [sorted(g) for g in groups.values() if len(g) > 1]


def merge(db: Session, keep: int, drop: list[int]) -> None:
    """Move everything belonging to ``drop`` onto ``keep`` and delete the empty rows."""
    for guest_id in drop:
        db.execute(update(GuestVector).where(GuestVector.guest_id == guest_id)
                   .values(guest_id=keep))
        # A match the kept guest already has wins: it may carry the guest's own
        # decision (confirmed / hidden), which a blind re-point would overwrite.
        existing = set(db.scalars(select(Match.photo_id).where(Match.guest_id == keep)).all())
        for match in db.scalars(select(Match).where(Match.guest_id == guest_id)).all():
            if match.photo_id in existing:
                db.delete(match)
            else:
                match.guest_id = keep
        db.flush()
        db.execute(delete(Guest).where(Guest.id == guest_id))
    db.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--event", type=int, help="only this event id")
    parser.add_argument("--distance", type=float, default=DEFAULT_DISTANCE,
                        help=f"same-person distance (default {DEFAULT_DISTANCE})")
    parser.add_argument("--apply", action="store_true", help="actually merge")
    args = parser.parse_args()

    from .. import matching

    db = SessionLocal()
    try:
        events = ([db.get(Event, args.event)] if args.event
                  else list(db.scalars(select(Event)).all()))
        total = 0
        for event in events:
            if event is None:
                continue
            groups = find_groups(db, event.id, args.distance)
            if not groups:
                continue
            print(f"event {event.id} ({event.name}):")
            for group in groups:
                keep, *drop = group
                print(f"  same person: guests {group} -> keep {keep}, merge {drop}")
                total += len(drop)
                if args.apply:
                    merge(db, keep, drop)
            if args.apply:
                # Rebuild this event's matches: with the duplicates gone the margin
                # tie-break no longer discards the faces they were fighting over.
                matching.rematch_event(db, event.id)
                db.commit()
        if not total:
            print("no duplicate guests found")
        elif args.apply:
            print(f"\nmerged {total} duplicate guest row(s) and rebuilt matches")
        else:
            print(f"\n{total} duplicate guest row(s) would be merged. Re-run with --apply")
    finally:
        db.close()


if __name__ == "__main__":
    main()
