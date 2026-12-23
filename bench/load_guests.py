#!/usr/bin/env python3
"""B4 Guest load (docs/16). Async httpx script simulating guests against a real
running guest app -- start it yourself first (python -m app.run, or just the
guest app), create one event, then point this at it.

Each simulated guest: open welcome, post a selfie, load the feed, load up to 24
thumbs and 5 web images from whatever the feed returns, then poll the feed every
10s for the rest of the run; 20% also download a phone-size zip.

Usage:
    python bench/load_guests.py --base-url http://127.0.0.1:8000 --public-id abc123 --profile S
    python bench/load_guests.py --base-url https://your-quick-tunnel.trycloudflare.com --public-id abc123 --profile M

Profiles (docs/16): S=50 guests/2min, M=150/5min, L=300/10min, Burst=60/60s.
"""
from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import machine_info, percentile, print_summary, print_table, results_dir, write_csv  # noqa: E402

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
SELFIE_POOL = ["obama.jpg", "obama2.jpg", "biden.jpg"]  # single-face fixtures; cycled across guests

PROFILES = {
    "S": (50, 120), "M": (150, 300), "L": (300, 600), "Burst": (60, 60),
}


class Recorder:
    def __init__(self) -> None:
        self.events: list[dict] = []

    def record(self, kind: str, status: int, ms: float) -> None:
        self.events.append({"kind": kind, "status": status, "ms": round(ms, 1)})


async def _timed(recorder: Recorder, kind: str, coro) -> httpx.Response | None:
    t0 = time.perf_counter()
    try:
        resp = await coro
        recorder.record(kind, resp.status_code, (time.perf_counter() - t0) * 1000)
        return resp
    except httpx.HTTPError as exc:
        recorder.record(kind, -1, (time.perf_counter() - t0) * 1000)
        print(f"  [{kind}] network error: {exc}", file=sys.stderr)
        return None


async def simulate_guest(client: httpx.AsyncClient, public_id: str, recorder: Recorder,
                         run_until: float, guest_index: int) -> None:
    welcome = await _timed(recorder, "welcome", client.get(f"/e/{public_id}"))
    if welcome is None:
        return

    selfie_path = FIXTURES / SELFIE_POOL[guest_index % len(SELFIE_POOL)]
    data = selfie_path.read_bytes()
    resp = await _timed(recorder, "selfie", client.post(
        f"/api/e/{public_id}/selfie",
        files={"selfie": ("s.jpg", data, "image/jpeg")},
        data={"consent": "on", "adult": "on"},
    ))
    if resp is None or resp.status_code != 200:
        return
    token = resp.json()["token"]
    headers = {"X-Guest-Token": token}

    feed_resp = await _timed(recorder, "feed", client.get("/api/g/feed", headers=headers))
    items = feed_resp.json().get("items", []) if feed_resp and feed_resp.status_code == 200 else []

    for item in items[:24]:
        await _timed(recorder, "thumb", client.get(item["thumb"]))
    for item in items[:5]:
        await _timed(recorder, "web", client.get(item["web"]))

    if random.random() < 0.20:
        await _timed(recorder, "zip", client.get("/api/g/zip?size=web", headers=headers))

    while time.time() < run_until:
        await asyncio.sleep(10)
        if time.time() >= run_until:
            break
        await _timed(recorder, "poll", client.get("/api/g/feed", headers=headers))


async def sample_system(recorder: Recorder, stop: asyncio.Event) -> None:
    try:
        import psutil
    except ImportError:
        return
    samples = []
    while not stop.is_set():
        samples.append((psutil.cpu_percent(interval=None), psutil.virtual_memory().percent))
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass
    recorder.events.append({"kind": "_system_samples", "status": 0, "ms": 0,
                           "cpu_samples": [s[0] for s in samples], "mem_samples": [s[1] for s in samples]})


async def run_load(base_url: str, public_id: str, profile: str) -> Recorder:
    n_guests, window_s = PROFILES[profile]
    recorder = Recorder()
    stop_sampling = asyncio.Event()
    sampler = asyncio.create_task(sample_system(recorder, stop_sampling))

    run_until = time.time() + window_s + 30  # +30s so the last-arriving guest still gets to poll once
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as client:
        tasks = []
        for i in range(n_guests):
            delay = random.uniform(0, window_s)
            tasks.append(asyncio.create_task(_delayed_guest(client, public_id, recorder, run_until, i, delay)))
        await asyncio.gather(*tasks, return_exceptions=True)

    stop_sampling.set()
    await sampler
    return recorder


async def _delayed_guest(client, public_id, recorder, run_until, i, delay) -> None:
    await asyncio.sleep(delay)
    await simulate_guest(client, public_id, recorder, run_until, i)


def summarize(recorder: Recorder) -> tuple[list[list], dict]:
    by_kind: dict[str, list[dict]] = {}
    for e in recorder.events:
        if e["kind"].startswith("_"):
            continue
        by_kind.setdefault(e["kind"], []).append(e)

    rows = []
    status_counts: dict[int, int] = {}
    for kind, events in by_kind.items():
        times = [e["ms"] for e in events]
        errors = [e for e in events if e["status"] >= 400 or e["status"] == -1]
        for e in events:
            status_counts[e["status"]] = status_counts.get(e["status"], 0) + 1
        rows.append([kind, len(events), len(errors),
                    round(percentile(times, 50), 1), round(percentile(times, 95), 1)])
    return rows, status_counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--public-id", required=True, help="Event public_id to load-test against")
    parser.add_argument("--profile", default="S", help="S, M, L or Burst")
    parser.add_argument("--label", default=None)
    parser.add_argument("--guests", type=int, help="custom profile: this many guests ...")
    parser.add_argument("--window", type=int, default=120, help="... arriving over this many seconds")
    args = parser.parse_args()
    if args.guests:
        args.profile = f"{args.guests}g"
        PROFILES[args.profile] = (args.guests, args.window)

    print_summary("Machine", list(machine_info().items()))
    n_guests, window_s = PROFILES[args.profile]
    print(f"Profile {args.profile}: {n_guests} guests arriving over {window_s}s, against {args.base_url}")

    recorder = asyncio.run(run_load(args.base_url, args.public_id, args.profile))
    rows, status_counts = summarize(recorder)
    print_table(["request", "count", "errors", "p50_ms", "p95_ms"], rows, title="Request latency by type")

    total = sum(c for s, c in status_counts.items())
    rate_4xx_5xx = sum(c for s, c in status_counts.items() if s >= 400 or s == -1) / total * 100 if total else 0
    count_429 = status_counts.get(429, 0)
    print_summary("Status codes", sorted(status_counts.items()))
    print(f"\nError rate (4xx/5xx/network): {rate_4xx_5xx:.2f}%  |  429s: {count_429}")
    page_times = [e["ms"] for e in recorder.events if not e["kind"].startswith("_") and e["kind"] != "zip"]
    if page_times:
        print(f"All requests except zip downloads: {len(page_times)}, p95 {percentile(page_times, 95):.0f} ms, "
              f"p99 {percentile(page_times, 99):.0f} ms")

    out_dir = results_dir(args.label)
    write_csv(out_dir / f"load_guests_{args.profile}.csv",
             [dict(zip(["request", "count", "errors", "p50_ms", "p95_ms"], r)) for r in rows])
    print(f"\nWrote {out_dir}")

    print("\n== Pass check (docs/16 B4, profile M through tunnel) ==")
    selfie_p95 = next((r[4] for r in rows if r[0] == "selfie"), None)
    feed_p95 = next((r[4] for r in rows if r[0] == "feed"), None)
    thumb_p95 = next((r[4] for r in rows if r[0] == "thumb"), None)
    print(f"  errors < 0.5%: {'PASS' if rate_4xx_5xx < 0.5 else 'FAIL'} ({rate_4xx_5xx:.2f}%)")
    print(f"  no 429s: {'PASS' if count_429 == 0 else f'FAIL ({count_429} rate-limited)'}")
    if selfie_p95 is not None:
        print(f"  selfie p95 < 8000ms: {'PASS' if selfie_p95 < 8000 else 'FAIL'} ({selfie_p95}ms)")
    if feed_p95 is not None:
        print(f"  feed p95 < 1500ms: {'PASS' if feed_p95 < 1500 else 'FAIL'} ({feed_p95}ms)")
    if thumb_p95 is not None:
        print(f"  thumb p95 < 1000ms: {'PASS' if thumb_p95 < 1000 else 'FAIL'} ({thumb_p95}ms)")


if __name__ == "__main__":
    main()
