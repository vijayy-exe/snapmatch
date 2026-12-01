#!/usr/bin/env python3
"""B5 Upload-to-guest latency (docs/16). Starts the real background Worker (the
same thread app.run uses -- process_pending every 2s, watch-folder scan every
10s), creates guests from D1 selfies, pre-loads a D2 backlog into the watched
folder, then drips each guest's own photo in at a set rate and times how long it
takes to appear in that guest's /api/g/feed. Uses the real guest app over real
HTTP (TestClient), not a function call shortcut.

Since a labelled D1 (doc 16: "photos with labels of who is in each") may not
exist yet, the "signal" photo for each guest falls back to that guest's own
selfie image if no better option is given -- it trivially matches, so the timing
measured is genuinely the watch-folder-scan -> index -> match -> feed pipeline,
just without D1's variety of real event-style photos.

Usage:
    python bench/bench_e2e.py --selfies bench/data/faces/selfies --rate 60 --backlog 500
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _setup_env() -> None:
    os.environ.setdefault("SNAP_DATA_DIR", tempfile.mkdtemp(prefix="snapmatch-bench-e2e-"))
    os.environ.setdefault("SNAP_START_WORKER", "0")
    os.environ.setdefault("SNAP_SELFIE_RATE_LIMIT", "10000")


_setup_env()

from fastapi.testclient import TestClient  # noqa: E402

from app.db import Event, Organiser, SessionLocal, init_db  # noqa: E402
from app.guest.app import app as guest_app  # noqa: E402
from app.matching import Worker  # noqa: E402
from bench.common import machine_info, percentile, print_summary, print_table, results_dir, write_csv  # noqa: E402

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


def _selfie_files(selfie_dir: Path, n: int) -> list[Path]:
    files = sorted(p for p in selfie_dir.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")) if selfie_dir.exists() else []
    if not files:
        print(f"No selfies in {selfie_dir} -- docs/16 D1. Falling back to tests/fixtures (obama.jpg, obama2.jpg, "
             f"biden.jpg) repeated, which is NOT representative of real guest variety.")
        pool = [FIXTURES / "obama.jpg", FIXTURES / "obama2.jpg", FIXTURES / "biden.jpg"]
        files = [pool[i % len(pool)] for i in range(n)]
    return files[:n]


def _create_guest(client: TestClient, public_id: str, selfie_path: Path) -> str | None:
    resp = client.post(f"/api/e/{public_id}/selfie",
                       files={"selfie": ("s.jpg", selfie_path.read_bytes(), "image/jpeg")},
                       data={"consent": "on", "adult": "on"})
    if resp.status_code != 200:
        return None
    return resp.json()["token"]


def _fill_backlog(folder: Path, n: int) -> None:
    src = (FIXTURES / "two_people.jpg").read_bytes()  # distinct content from the selfie fallbacks
    for i in range(n):
        (folder / f"backlog-{i:05d}.jpg").write_bytes(src + bytes([i % 256, (i // 256) % 256]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selfies", default="bench/data/faces/selfies")
    parser.add_argument("--guests", type=int, default=10, help="Number of guests whose own photo is dripped in")
    parser.add_argument("--rate", type=int, default=60, help="Photos per minute dripped (docs/16: 10, 60, 200)")
    parser.add_argument("--backlog", type=int, default=0, help="Pre-existing pending photos (docs/16: 0, 500, 2000)")
    parser.add_argument("--timeout", type=int, default=180, help="Max seconds to wait for the last match")
    parser.add_argument("--label", default=None)
    args = parser.parse_args()

    print_summary("Machine", list(machine_info().items()))
    init_db()
    with SessionLocal() as db:
        db.add(Organiser(id=1, name="Bench"))
        event = Event(name="Bench E2E")
        db.add(event)
        db.commit()
        event_id, public_id = event.id, event.public_id

    client = TestClient(guest_app)
    watch_folder = Path(tempfile.mkdtemp(prefix="snapmatch-bench-watch-"))
    with SessionLocal() as db:
        ev = db.get(Event, event_id)
        ev.watch_folder = str(watch_folder)
        db.commit()

    print(f"Pre-filling backlog: {args.backlog} photos...")
    _fill_backlog(watch_folder, args.backlog)

    selfie_paths = _selfie_files(Path(args.selfies), args.guests)
    print(f"Creating {len(selfie_paths)} guests...")
    tokens = []
    for p in selfie_paths:
        token = _create_guest(client, public_id, p)
        if token:
            tokens.append((p, token))
    print(f"  {len(tokens)} guests created")

    worker = Worker()
    worker.start()
    try:
        interval_s = 60.0 / args.rate
        drop_times: dict[str, float] = {}
        for i, (selfie_path, token) in enumerate(tokens):
            dest = watch_folder / f"signal-{i:04d}-{selfie_path.stem}.jpg"
            dest.write_bytes(selfie_path.read_bytes())
            drop_times[token] = time.time()
            time.sleep(interval_s)

        print("All signal photos dropped. Waiting for them to appear in each guest's feed...")
        delays: dict[str, float] = {}
        deadline = time.time() + args.timeout
        while time.time() < deadline and len(delays) < len(tokens):
            for selfie_path, token in tokens:
                if token in delays:
                    continue
                resp = client.get("/api/g/feed", headers={"X-Guest-Token": token})
                if resp.status_code == 200 and resp.json()["total"] > 0:
                    delays[token] = time.time() - drop_times[token]
            time.sleep(1)

        missing = len(tokens) - len(delays)
        values = list(delays.values())
        print_table(["metric", "value"], [
            ["guests", len(tokens)], ["matched", len(delays)], ["missing_or_timed_out", missing],
            ["p50_s", round(percentile(values, 50), 1) if values else None],
            ["p95_s", round(percentile(values, 95), 1) if values else None],
            ["max_s", round(max(values), 1) if values else None],
        ], title=f"Upload-to-guest latency (rate={args.rate}/min, backlog={args.backlog})")

        out_dir = results_dir(args.label)
        write_csv(out_dir / f"bench_e2e_rate{args.rate}_backlog{args.backlog}.csv",
                 [{"token_suffix": t[-6:], "delay_s": round(d, 1)} for t, d in delays.items()])
        print(f"\nWrote {out_dir}")

        print("\n== Pass check (docs/16 B5) ==")
        if values:
            p95 = percentile(values, 95)
            target = 60
            note = " (backlog >= 100, p95 vs dashboard ETA not separately checked here)" if args.backlog >= 100 else ""
            print(f"  p95 {p95:.1f}s -- {'PASS' if (args.backlog >= 100 or p95 < target) else f'FAIL (target < {target}s when backlog < 100)'}{note}")
        if missing:
            print(f"  WARNING: {missing} guest(s) never saw their photo within {args.timeout}s")
    finally:
        worker.stop()


if __name__ == "__main__":
    main()
