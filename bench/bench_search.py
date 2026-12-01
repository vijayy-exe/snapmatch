#!/usr/bin/env python3
"""B2 Search speed (docs/16). Pure NumPy distance search, no face engine needed --
D3 is 100,000 synthetic random unit vectors of 128 floats, generated here.

Usage:
    python bench/bench_search.py --sizes 1000,10000,50000,100000 --repeats 20
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.faces import distances  # noqa: E402
from bench.common import machine_info, print_summary, print_table, results_dir, write_csv  # noqa: E402


def random_unit_vectors(n: int, dim: int = 128, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    v = rng.standard_normal((n, dim)).astype(np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    return v


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sizes", default="1000,10000,50000,100000")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--label", default=None)
    args = parser.parse_args()

    sizes = [int(x) for x in args.sizes.split(",")]
    max_n = max(sizes)
    print_summary("Machine", list(machine_info().items()))

    pool = random_unit_vectors(max_n, seed=1)
    query = random_unit_vectors(1, seed=2)[0]

    rows = []
    for n in sizes:
        matrix = pool[:n]
        times = []
        for _ in range(args.repeats):
            t0 = time.perf_counter()
            distances(query, matrix)
            times.append((time.perf_counter() - t0) * 1000)
        rows.append([n, round(min(times), 3), round(sum(times) / len(times), 3), round(max(times), 3)])

    print_table(["faces", "min_ms", "avg_ms", "max_ms"], rows, title="One guest vector vs N face vectors")

    # "one photo with 10 faces against 1k guests": 10 queries, each against a
    # 1,000-vector guest pool -- same shape of work as above, just the other way
    # around (one guest matched against many photo faces at selfie time, one
    # photo's faces matched against many guests as it's indexed, docs/14).
    guests = random_unit_vectors(1000, seed=3)
    photo_faces = random_unit_vectors(10, seed=4)
    t0 = time.perf_counter()
    for face in photo_faces:
        distances(face, guests)
    photo_vs_guests_ms = (time.perf_counter() - t0) * 1000
    print_summary("One photo (10 faces) vs 1,000 guests", [("total_ms", round(photo_vs_guests_ms, 3))])

    out_dir = results_dir(args.label)
    write_csv(out_dir / "bench_search.csv",
             [dict(zip(["faces", "min_ms", "avg_ms", "max_ms"], r)) for r in rows])
    print(f"\nWrote {out_dir}")

    at_50k = next((r[1] for r in rows if r[0] == 50000), None)  # min_ms at 50k, docs/16 pass line
    print("\n== Pass check (docs/16 B2) ==")
    if at_50k is not None:
        print(f"  50k faces: {at_50k} ms -- {'PASS' if at_50k < 50 else 'FAIL (target < 50ms)'}")
    else:
        print("  (50,000 not in --sizes; add it to check the pass line)")


if __name__ == "__main__":
    main()
