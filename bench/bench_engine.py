#!/usr/bin/env python3
"""B1 Engine speed (docs/16). Times the face engine itself, phase by phase, over
D2 (a folder of real photos, any content -- faces not required to be labelled).

Usage:
    python bench/bench_engine.py --input bench/data/volume --max-side 1280,1600,2000,2400 \
        --upsample 0,1 --procs 1,2,4,7 --limit 300

Writes bench/results/<machine>-<date>/bench_engine.csv and prints the two
summary tables docs/16 asks for: per-setting phase timings + faces found, and
photos-per-minute by process count at the chosen default setting.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import machine_info, percentile, print_summary, print_table, results_dir, write_csv  # noqa: E402

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _worker_init() -> None:
    from app.faces import get_engine
    get_engine()  # load dlib models once per worker, not once per photo


def _detect_one(args: tuple[str, int, int]) -> dict:
    path, max_side, upsample = args
    import numpy as np
    from PIL import Image, ImageOps

    from app.faces import get_engine

    engine = get_engine()
    t0 = time.perf_counter()
    img = Image.open(path)
    img = ImageOps.exif_transpose(img).convert("RGB")
    t1 = time.perf_counter()
    w, h = img.size
    megapixels = (w * h) / 1_000_000
    scale = min(1.0, max_side / max(w, h))
    work = img.resize((int(w * scale), int(h * scale))) if scale < 1 else img
    t2 = time.perf_counter()
    arr = np.asarray(work)
    rects = engine._detector(arr, upsample)  # noqa: SLF001 -- intentional, this is a profiler
    t3 = time.perf_counter()
    faces = 0
    for rect in rects:
        shape = engine._shape(arr, rect)  # noqa: SLF001
        engine._rec.compute_face_descriptor(arr, shape, 1)  # noqa: SLF001
        faces += 1
    t4 = time.perf_counter()
    return {
        "photo": os.path.basename(path), "max_side": max_side, "upsample": upsample,
        "megapixels": round(megapixels, 2), "faces": faces,
        "decode_ms": round((t1 - t0) * 1000, 1), "resize_ms": round((t2 - t1) * 1000, 1),
        "detect_ms": round((t3 - t2) * 1000, 1), "landmarks_embed_ms": round((t4 - t3) * 1000, 1),
        "total_ms": round((t4 - t0) * 1000, 1),
    }


def list_photos(input_dir: Path, limit: int) -> list[str]:
    paths = sorted(p for p in input_dir.rglob("*") if p.suffix.lower() in IMAGE_EXTENSIONS)
    if not paths:
        return []
    return [str(p) for p in paths[:limit]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", default="bench/data/volume", help="Folder of D2 photos (gitignored)")
    parser.add_argument("--max-side", default="1280,1600,2000,2400")
    parser.add_argument("--upsample", default="0,1")
    parser.add_argument("--procs", default=None, help="Comma list, default 1,N-1 (N = logical cores)")
    parser.add_argument("--limit", type=int, default=300, help="Photos per setting (D2 can be 5,000+)")
    parser.add_argument("--label", default=None, help="Results folder name override")
    args = parser.parse_args()

    input_dir = Path(args.input)
    photos = list_photos(input_dir, args.limit)
    if not photos:
        print(f"No photos found in {input_dir}. docs/16 D2: drop 2,000+ JPEGs there first "
              f"(any content, faces not required to be labelled for this benchmark).")
        sys.exit(1)

    max_sides = [int(x) for x in args.max_side.split(",")]
    upsamples = [int(x) for x in args.upsample.split(",")]
    cpu = os.cpu_count() or 2
    procs = [int(x) for x in args.procs.split(",")] if args.procs else sorted({1, max(1, cpu - 1)})

    info = machine_info()
    print_summary("Machine", list(info.items()))
    print(f"Photos available: {len(photos)} (from {input_dir})")

    all_rows: list[dict] = []
    phase_summary: list[list] = []
    for max_side in max_sides:
        for upsample in upsamples:
            jobs = [(p, max_side, upsample) for p in photos]
            with ProcessPoolExecutor(max_workers=1, initializer=_worker_init) as ex:
                results = list(ex.map(_detect_one, jobs))
            all_rows.extend(results)
            totals = [r["total_ms"] for r in results]
            faces_total = sum(r["faces"] for r in results)
            phase_summary.append([
                max_side, upsample,
                round(percentile(totals, 50), 1), round(percentile(totals, 95), 1), round(max(totals), 1),
                faces_total, round(faces_total / len(results), 2),
            ])

    print_table(["max_side", "upsample", "p50_ms", "p95_ms", "max_ms", "faces_total", "faces_per_photo"],
               phase_summary, title="Per-setting timing (1 process)")

    # Photos/min scaling by process count, at the last (highest-quality) max_side
    # and first upsample value -- sweeping every combination of settings x process
    # count would multiply runtime for little extra signal.
    default_side, default_upsample = max_sides[-1], upsamples[0]
    proc_rows: list[list] = []
    for n in procs:
        jobs = [(p, default_side, default_upsample) for p in photos]
        t0 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=n, initializer=_worker_init) as ex:
            list(ex.map(_detect_one, jobs))
        elapsed = time.perf_counter() - t0
        per_minute = len(photos) / elapsed * 60 if elapsed > 0 else 0
        proc_rows.append([n, len(photos), round(elapsed, 1), round(per_minute, 1)])

    print_table(["processes", "photos", "seconds", "photos_per_minute"], proc_rows,
               title=f"Throughput by process count (max_side={default_side}, upsample={default_upsample})")

    out_dir = results_dir(args.label)
    write_csv(out_dir / "bench_engine_per_photo.csv", all_rows)
    write_csv(out_dir / "bench_engine_by_processes.csv",
             [dict(zip(["processes", "photos", "seconds", "photos_per_minute"], r)) for r in proc_rows])
    print(f"\nWrote {out_dir}")

    # docs/16 B1 pass line: p95 under 1.5s at the chosen default on one core; at
    # least 60 photos/minute with N-1 processes.
    default_p95 = next((row[3] for row in phase_summary if row[0] == default_side and row[1] == default_upsample), None)
    best_proc_rate = max((row[3] for row in proc_rows), default=0)
    print("\n== Pass check (provisional targets, docs/16 B1) ==")
    if default_p95 is not None:
        print(f"  p95 at max_side={default_side}: {default_p95} ms -- {'PASS' if default_p95 < 1500 else 'FAIL (target < 1500ms)'}")
    print(f"  best photos/minute across process counts tried: {best_proc_rate} -- "
         f"{'PASS' if best_proc_rate >= 60 else 'FAIL (target >= 60/min with N-1 processes)'}")


if __name__ == "__main__":
    main()
