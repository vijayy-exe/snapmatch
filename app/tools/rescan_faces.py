"""Fill in the face quality columns for photos indexed before they existed.

    python -m app.tools.rescan_faces [--event ID] [--limit N] [--dry-run]

Phase 1 part 1 added height_px/det_score/sharpness to `faces`. Rows written
before that have 0 in all three, which matching treats as "not measured" and
matches anyway -- so nothing breaks, but the quality gates do nothing for old
photos until this has run.

It re-detects each photo and matches the results back onto the *existing* face
rows by box overlap, rather than deleting and re-inserting them. That matters:
face ids are referenced by guest_vectors (what a guest confirmed or rejected),
so replacing the rows would throw away every decision a guest has made.

Boxes can shift by a pixel or two between runs (the detector is deterministic
for the same input, but a photo re-saved or re-imported at a different size is
not), so the pairing is by best IoU above a floor, not by exact equality. A
face that cannot be paired is left untouched and reported.
"""
from __future__ import annotations

import argparse

from sqlalchemy import select

from .. import pool, storage
from ..db import Face, Photo, SessionLocal

MIN_IOU = 0.5


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if not inter:
        return 0.0
    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    union = area_a + area_b - inter
    return inter / union if union else 0.0


def _parse_box(text: str) -> tuple[int, int, int, int]:
    left, top, right, bottom = (int(v) for v in text.split(","))
    return left, top, right, bottom


def rescan(event_id: int | None = None, limit: int | None = None, dry_run: bool = False) -> dict:
    stats = {"photos": 0, "faces_updated": 0, "faces_unpaired": 0, "photos_failed": 0}
    with SessionLocal() as db:
        q = select(Photo).where(Photo.face_count > 0).order_by(Photo.id)
        if event_id is not None:
            q = q.where(Photo.event_id == event_id)
        photos = db.scalars(q).all()
        for photo in photos:
            stored = [f for f in photo.faces if not f.height_px]  # already measured = skip
            if not stored:
                continue
            if limit is not None and stats["photos"] >= limit:
                break
            path = storage.photo_path(photo.event_id, photo.storage_key, "original")
            try:
                found = pool.detect_photo_sync(str(path))
            except Exception as exc:  # noqa: BLE001
                print(f"photo {photo.id}: detection failed ({exc})")
                stats["photos_failed"] += 1
                continue
            stats["photos"] += 1
            taken: set[int] = set()
            for face in stored:
                box = _parse_box(face.box)
                best_i, best_iou = None, 0.0
                for i, cand in enumerate(found):
                    if i in taken:
                        continue
                    score = _iou(box, tuple(cand.box))
                    if score > best_iou:
                        best_i, best_iou = i, score
                if best_i is None or best_iou < MIN_IOU:
                    stats["faces_unpaired"] += 1
                    continue
                taken.add(best_i)
                cand = found[best_i]
                if not dry_run:
                    face.height_px = cand.height_px
                    face.det_score = cand.det_score
                    face.sharpness = cand.sharpness
                stats["faces_updated"] += 1
            if not dry_run:
                db.commit()
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--event", type=int, default=None, help="only this event id")
    ap.add_argument("--limit", type=int, default=None, help="stop after this many photos")
    ap.add_argument("--dry-run", action="store_true", help="report without writing")
    args = ap.parse_args()
    stats = rescan(event_id=args.event, limit=args.limit, dry_run=args.dry_run)
    print(f"photos scanned:  {stats['photos']}")
    print(f"faces updated:   {stats['faces_updated']}{' (dry run, nothing written)' if args.dry_run else ''}")
    print(f"faces unpaired:  {stats['faces_unpaired']}  (left untouched)")
    print(f"photos failed:   {stats['photos_failed']}")
    if stats["faces_unpaired"]:
        print("\nUnpaired faces keep height_px=0, which matching treats as "
              "'not measured' and still matches -- nothing is lost, the quality "
              "gates just do not apply to them.")
    pool.shutdown()


if __name__ == "__main__":
    main()
