"""Simulate many guests submitting selfies within a short window, against a running server.

Usage:
    python scripts/load_test.py --event-code <code> --guests 50 --window 120 \
        --base-url http://localhost:8000

The event must already exist (create it in the dashboard) and have guests_open=True.
Each simulated guest reuses one of a few real selfie photos from tests/fixtures
(download them once with pytest, or point --selfie at your own JPEG).
"""
from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SELFIES = [
    ROOT / "tests" / "fixtures" / "obama2.jpg",
    ROOT / "tests" / "fixtures" / "biden.jpg",
    ROOT / "tests" / "fixtures" / "rose_leslie.jpg",
]


async def one_guest(client: httpx.AsyncClient, event_code: str, index: int, delay: float,
                    selfie_path: Path) -> tuple[bool, float, str]:
    await asyncio.sleep(delay)
    email = f"loadtest-{index}-{random.randint(0, 999999)}@example.com"
    start = time.monotonic()
    try:
        resp = await client.post(
            f"/e/{event_code}",
            data={"email": email, "consent": "on", "adult": "on"},
            files={"selfie": (f"selfie-{index}.jpg", selfie_path.read_bytes(), "image/jpeg")},
            timeout=30,
        )
        elapsed = time.monotonic() - start
        return resp.status_code == 200, elapsed, f"status {resp.status_code}"
    except httpx.HTTPError as exc:
        return False, time.monotonic() - start, str(exc)


async def main_async(args: argparse.Namespace) -> None:
    selfies = [Path(p) for p in args.selfie] if args.selfie else DEFAULT_SELFIES
    missing = [p for p in selfies if not p.exists()]
    if missing:
        print(f"Missing selfie files (run `pytest -q` once to download test fixtures): {missing}")
        return

    async with httpx.AsyncClient(base_url=args.base_url) as client:
        tasks = []
        for i in range(args.guests):
            delay = random.uniform(0, args.window)
            selfie = selfies[i % len(selfies)]
            tasks.append(one_guest(client, args.event_code, i, delay, selfie))
        results = await asyncio.gather(*tasks)

    failures = [(elapsed, msg) for ok, elapsed, msg in results if not ok]
    times = [elapsed for _, elapsed, _ in results]
    slow = [t for t in times if t > 10]

    print(f"{len(results)} guests, window {args.window}s")
    print(f"  succeeded: {len(results) - len(failures)}")
    print(f"  failed: {len(failures)}")
    for elapsed, msg in failures[:10]:
        print(f"    - {elapsed:.1f}s: {msg}")
    print(f"  response time: min {min(times):.2f}s, median {statistics.median(times):.2f}s, "
          f"max {max(times):.2f}s")
    print(f"  slower than 10s: {len(slow)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--event-code", required=True, help="the event's /e/<code> value")
    parser.add_argument("--guests", type=int, default=50)
    parser.add_argument("--window", type=float, default=120, help="seconds over which guests arrive")
    parser.add_argument("--selfie", action="append", help="path to a JPEG with a face; repeatable")
    args = parser.parse_args()
    asyncio.run(main_async(args))


if __name__ == "__main__":
    main()
