"""Show how many photos each guest would be shown at a range of match thresholds,
using the real matching logic (app.matching._desired_matches) against a live
event's actual faces and guest vectors -- not a simulation.

    python -m scripts.threshold_sweep --event ID [--thresholds 0.55,0.50,0.45,0.42,0.40,0.35]

A guest whose count stays flat as the threshold tightens has a stable, real match
set. A guest whose count collapses toward 0 was being shown photos only because
the threshold was loose, not because they are actually in them. Use this before
changing an event's match_threshold, not instead of asking the organiser who is
actually in the photos -- this script only shows which guests are *unstable*, it
cannot tell you who is right.
"""
from __future__ import annotations

import argparse
import copy
from collections import Counter

from app.db import Event, Photo, SessionLocal
from app.matching import _desired_matches, _photos_with_faces


def sweep(event_id: int, thresholds: list[float]) -> None:
    with SessionLocal() as db:
        event = db.get(Event, event_id)
        if event is None:
            raise SystemExit(f"no event with id {event_id}")
        # Guest has no display name (docs/17 rule 7: never show a guest's email) --
        # identify rows by id only, which is enough to cross-reference against the
        # admin guests page if a follow-up question needs a real identity.
        guests = {g.id: f"guest {g.id}" for g in event.guests}
        photos = _photos_with_faces(db, event_id)

        rows: dict[float, Counter] = {}
        for threshold in thresholds:
            probe = copy.copy(event)
            probe.match_threshold = threshold
            probe.maybe_threshold = threshold  # only "strong" counts for this sweep
            desired = _desired_matches(db, probe, photos)
            counts = Counter()
            for (guest_id, _photo_id), (_distance, band) in desired.items():
                if band == "strong":
                    counts[guest_id] += 1
            rows[threshold] = counts

        guest_ids = sorted(guests, key=lambda g: -rows[thresholds[0]].get(g, 0))
        header = "threshold | " + " | ".join(f"g{g}" for g in guest_ids) + " | total"
        print(f"{len(photos)} photos, {len(guest_ids)} guests")
        print(header)
        for threshold in thresholds:
            counts = rows[threshold]
            cells = " | ".join(f"{counts.get(g, 0):3d}" for g in guest_ids)
            print(f"{threshold:9.2f} | {cells} | {sum(counts.values()):5d}")
        print()
        for g in guest_ids:
            print(f"g{g} = {guests[g]!r}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", type=int, required=True)
    parser.add_argument("--thresholds", default="0.55,0.50,0.45,0.42,0.40,0.35")
    args = parser.parse_args()
    sweep(args.event, [float(t) for t in args.thresholds.split(",")])
