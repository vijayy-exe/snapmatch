#!/usr/bin/env python3
"""B3 Selfie latency (docs/16). Runs real selfie images through the real face pool
and matching code (not mocked) against an event preloaded with 3k and 30k faces,
idle and while 1,000 photos are indexing -- checks the selfie pool's priority
actually holds up under load.

The preloaded faces are synthetic random embeddings (matching speed at that scale
was already measured for real in bench_search.py/B2) -- what's real here is the
selfie side: decode, face check, embed (all inside app.pool.detect_selfie, which
runs in the real selfie-reserved process pool) and the match/db-write that follow.

Usage:
    python bench/bench_selfie.py --selfies bench/data/faces/selfies --faces 3000,30000
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _setup_env() -> None:
    os.environ.setdefault("SNAP_DATA_DIR", tempfile.mkdtemp(prefix="snapmatch-bench-"))
    os.environ.setdefault("SNAP_START_WORKER", "0")


_setup_env()

from app import pool  # noqa: E402
from app.db import Event, Face, Guest, Organiser, Photo, SessionLocal, init_db  # noqa: E402
from app.faces import to_bytes  # noqa: E402
from app.matching import match_guest  # noqa: E402
from bench.common import machine_info, percentile, print_summary, print_table, results_dir, write_csv  # noqa: E402

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def _seed_event(n_faces: int) -> int:
    import numpy as np

    init_db()
    with SessionLocal() as db:
        if not db.get(Organiser, 1):
            db.add(Organiser(id=1, name="Bench"))
        event = Event(name=f"Bench {n_faces} faces")
        db.add(event)
        db.commit()
        photo = Photo(event_id=event.id, original_name="synthetic.jpg", storage_key="synthetic", status="done")
        db.add(photo)
        db.commit()
        rng = np.random.default_rng(n_faces)
        batch = [Face(photo_id=photo.id, event_id=event.id, embedding=to_bytes(rng.standard_normal(128).astype("float32")),
                      box="0,0,100,100") for _ in range(n_faces)]
        db.bulk_save_objects(batch)
        db.commit()
        return event.id


def _dummy_photo_files(n: int) -> list[str]:
    """1,000 copies of a real fixture image on disk, for the background indexing
    load -- content doesn't matter, only that the pool has real decode+detect work
    queued while a selfie comes in."""
    src = (FIXTURES / "obama.jpg").read_bytes()
    tmp = Path(tempfile.mkdtemp(prefix="snapmatch-bench-photos-"))
    paths = []
    for i in range(n):
        p = tmp / f"p{i}.jpg"
        p.write_bytes(src)
        paths.append(str(p))
    return paths


async def _run_one_selfie(event_id: int, selfie_bytes: bytes) -> dict:
    t0 = time.perf_counter()
    result = await pool.detect_selfie(selfie_bytes)
    t1 = time.perf_counter()
    if result.faces_found != 1:
        return {"ok": False, "reason": f"{result.faces_found} faces found, expected 1"}
    with SessionLocal() as db:
        guest = Guest(event_id=event_id, embedding=result.embedding, consent_text_version="bench")
        db.add(guest)
        db.flush()
        t2 = time.perf_counter()
        match_guest(db, guest)
        t3 = time.perf_counter()
        db.commit()
        t4 = time.perf_counter()
    return {
        "ok": True,
        "detect_embed_ms": round((t1 - t0) * 1000, 1),
        "match_ms": round((t3 - t2) * 1000, 1),
        "db_write_ms": round((t4 - t3) * 1000, 1),
        "total_ms": round((t4 - t0) * 1000, 1),
    }


async def _run_batch(event_id: int, selfie_files: list[Path], busy: bool, indexing_photos: int) -> list[dict]:
    background_futures = []
    if busy:
        for path in _dummy_photo_files(indexing_photos):
            background_futures.append(pool.submit_photo(path))
    results = []
    for f in selfie_files:
        results.append(await _run_one_selfie(event_id, f.read_bytes()))
    if busy:
        # Don't wait for the full 1,000 to finish -- the point is they're queued
        # and competing for the *photo* pool while selfies use their own reserved
        # process; let them drain in the background so the process can exit.
        for fut in background_futures:
            fut.cancel()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selfies", default="bench/data/faces/selfies", help="Folder of D1 selfie photos")
    parser.add_argument("--faces", default="3000,30000")
    parser.add_argument("--indexing-photos", type=int, default=1000, help="Background queue depth for the 'busy' run (docs/16: 1,000)")
    parser.add_argument("--label", default=None)
    args = parser.parse_args()

    selfie_dir = Path(args.selfies)
    selfie_files = sorted(p for p in selfie_dir.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")) if selfie_dir.exists() else []
    if not selfie_files:
        print(f"No selfies found in {selfie_dir} -- docs/16 D1: 2 selfies each for 15-25 consenting people.")
        print("Falling back to tests/fixtures/obama2.jpg x5 so the script and pipeline can still be verified end to end;")
        print("this is NOT representative of real selfie latency variety and must be re-run with real D1 data.")
        selfie_files = [FIXTURES / "obama2.jpg"] * 5

    print_summary("Machine", list(machine_info().items()))
    face_counts = [int(x) for x in args.faces.split(",")]

    all_rows = []
    summary_rows = []
    for n_faces in face_counts:
        event_id = _seed_event(n_faces)
        for busy in (False, True):
            results = asyncio.run(_run_batch(event_id, selfie_files, busy, args.indexing_photos))
            ok = [r for r in results if r["ok"]]
            failed = len(results) - len(ok)
            totals = [r["total_ms"] for r in ok]
            for r in ok:
                r["faces_preloaded"] = n_faces
                r["busy"] = busy
                all_rows.append(r)
            summary_rows.append([
                n_faces, "busy" if busy else "idle", len(ok), failed,
                round(percentile(totals, 50), 1) if totals else None,
                round(percentile(totals, 95), 1) if totals else None,
            ])

    print_table(["faces_preloaded", "state", "ok", "failed", "p50_ms", "p95_ms"], summary_rows,
               title="Selfie total latency (detect+embed, match, db write)")

    out_dir = results_dir(args.label)
    write_csv(out_dir / "bench_selfie.csv", all_rows)
    print(f"\nWrote {out_dir}")

    print("\n== Pass check (docs/16 B3) ==")
    for row in summary_rows:
        n_faces, state, ok_count, failed, p50, p95 = row
        if p95 is None:
            continue
        target = 2000 if state == "idle" else 4000
        print(f"  {n_faces} faces, {state}: p95={p95}ms -- {'PASS' if p95 < target else f'FAIL (target < {target}ms)'}")

    pool.shutdown()


if __name__ == "__main__":
    main()
