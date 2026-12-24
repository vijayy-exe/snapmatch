"""Show which events are past their keep-until date, and delete one only when asked.

    python -m app.tools.purge                       # list, deletes nothing
    python -m app.tools.purge --delete ID --yes     # delete that one expired event

Nothing deletes events by itself, and no setting can make it. This is the organiser's
only way to do it, on purpose, after a backup.
"""
from __future__ import annotations

import argparse
import sys

from sqlalchemy import func, select

from ..db import Event, Guest, Photo, SessionLocal, utcnow
from ..matching import purge_expired


def expiry_report(db) -> list[dict]:
    now = utcnow()
    rows = []
    for event in db.scalars(select(Event).order_by(Event.id)).all():
        rows.append({
            "id": event.id, "name": event.name, "status": event.status,
            "event_date": event.event_date or "", "expires_at": event.expires_at,
            "expired": event.expires_at <= now,
            "days_left": (event.expires_at - now).total_seconds() / 86400,
            "photos": db.scalar(select(func.count()).select_from(Photo).where(Photo.event_id == event.id)),
            "guests": db.scalar(select(func.count()).select_from(Guest).where(Guest.event_id == event.id)),
        })
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--delete", type=int, help="id of one expired event to delete")
    ap.add_argument("--yes", action="store_true", help="really delete it")
    args = ap.parse_args(argv)
    with SessionLocal() as db:
        rows = expiry_report(db)
        for r in rows:
            state = "EXPIRED" if r["expired"] else f"{r['days_left']:.1f} days left"
            print(f"event {r['id']} {r['name']!r} ({r['status']}, date {r['event_date'] or 'none'}): "
                  f"keep until {r['expires_at']:%Y-%m-%d %H:%M} UTC, {state}; "
                  f"{r['photos']} photos, {r['guests']} guests")
        if args.delete is None:
            return 0
        target = next((r for r in rows if r["id"] == args.delete), None)
        if target is None or not target["expired"]:
            print("That event is not past its keep-until date. Nothing deleted.")
            return 1
        if not args.yes:
            print("Add --yes to delete it, photos and guests included. This cannot be undone.")
            return 1
        removed = purge_expired(db, only_event_id=args.delete, confirmed=True)
        print(f"deleted {removed} event")
        return 0


if __name__ == "__main__":
    sys.exit(main())
