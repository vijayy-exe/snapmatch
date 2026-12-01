"""One-off command: re-derive every photo's web/thumb variant from its stored
original at the current app.storage.SIZES (docs/14 image sizes table changed from
2048/480 to 1600/400 in T5 -- existing installs need their files redone once).

Usage:
    python scripts/regenerate_variants.py [--event-id ID]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-id", type=int, default=None, help="Limit to one event (default: all)")
    args = parser.parse_args()

    from app.db import Photo, SessionLocal, init_db
    from app.storage import regenerate_variants

    init_db()
    with SessionLocal() as db:
        query = db.query(Photo)
        if args.event_id is not None:
            query = query.filter(Photo.event_id == args.event_id)
        photos = query.all()
        done, failed = 0, 0
        for p in photos:
            try:
                regenerate_variants(p.event_id, p.storage_key)
                done += 1
            except Exception as exc:  # noqa: BLE001
                print(f"  FAILED photo {p.id}: {exc}", file=sys.stderr)
                failed += 1
        print(f"Regenerated {done} photo(s), {failed} failure(s).")


if __name__ == "__main__":
    main()
