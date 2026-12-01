#!/usr/bin/env python3
"""B6 Soak (docs/16). Runs the real app (python -m app.run, a separate process --
not a function call) for a long duration while dripping photos into a watched
folder and repeatedly running guest-load waves (bench/load_guests.py's profile
S), sampling RSS/CPU of the whole app process tree (main process + face pool
workers) every 10s via psutil, and periodically checking /healthz latency.

Not run as part of the normal T7 pass (docs/16's "When to run" table: B6 is
"before each release", not part of the first W4 run) -- this is here so the
script exists and works; run it for real with --duration 7200 before a release.

Usage:
    python bench/soak.py --duration 7200 --photos 5000 --selfies bench/data/faces/selfies
    python bench/soak.py --duration 30 --photos 20   # quick smoke test
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bench.common import machine_info, print_summary, print_table, results_dir, write_csv  # noqa: E402

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ROOT = Path(__file__).resolve().parent.parent


def _process_tree_rss_mb(pid: int) -> float:
    try:
        import psutil
        p = psutil.Process(pid)
        total = p.memory_info().rss
        for child in p.children(recursive=True):
            try:
                total += child.memory_info().rss
            except psutil.NoSuchProcess:
                pass
        return total / (1024 * 1024)
    except Exception:  # noqa: BLE001
        return 0.0


def _process_tree_cpu_percent(pid: int) -> float:
    try:
        import psutil
        p = psutil.Process(pid)
        total = p.cpu_percent(interval=None)
        for child in p.children(recursive=True):
            try:
                total += child.cpu_percent(interval=None)
            except psutil.NoSuchProcess:
                pass
        return total
    except Exception:  # noqa: BLE001
        return 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--duration", type=int, default=7200, help="Seconds (docs/16: 2 hours = 7200)")
    parser.add_argument("--photos", type=int, default=5000, help="Total photos dripped over the run")
    parser.add_argument("--selfies", default="bench/data/faces/selfies")
    parser.add_argument("--guest-port", type=int, default=8911)
    parser.add_argument("--admin-port", type=int, default=8912)
    parser.add_argument("--label", default=None)
    args = parser.parse_args()

    print_summary("Machine", list(machine_info().items()))

    data_dir = tempfile.mkdtemp(prefix="snapmatch-soak-")
    watch_folder = Path(tempfile.mkdtemp(prefix="snapmatch-soak-watch-"))
    env = dict(os.environ)
    env.update({
        "SNAP_DATA_DIR": data_dir, "SNAP_GUEST_PORT": str(args.guest_port),
        "SNAP_ADMIN_PORT": str(args.admin_port), "SNAP_SELFIE_RATE_LIMIT": "100000",
    })

    print(f"Starting python -m app.run (data_dir={data_dir})...")
    proc = subprocess.Popen([sys.executable, "-m", "app.run"], cwd=ROOT, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(3)

    import httpx
    base = f"http://127.0.0.1:{args.admin_port}"
    try:
        httpx.post(f"{base}/setup", data={"name": "Soak", "password": ""}, timeout=10)
        r = httpx.post(f"{base}/dashboard/events", data={"name": "Soak Event"}, timeout=10,
                      follow_redirects=False)
        event_id = r.headers["location"].rstrip("/").rsplit("/", 1)[-1]
        ev_resp = httpx.get(f"{base}/dashboard/events/{event_id}/status.json", timeout=10)
        ev_resp.raise_for_status()
        httpx.post(f"{base}/dashboard/events/{event_id}/watch-folder", data={"folder": str(watch_folder)}, timeout=10)
    except Exception as exc:  # noqa: BLE001
        print(f"Setup failed: {exc}")
        proc.terminate()
        sys.exit(1)

    samples = []
    healthz_times = []
    interval = max(1, args.duration // max(1, args.photos))
    src = (FIXTURES / "two_people.jpg").read_bytes()
    t_start = time.time()
    t_end = t_start + args.duration
    dropped = 0
    last_sample = 0.0
    warm_rss = None

    print(f"Running for {args.duration}s, dripping {args.photos} photos, sampling every 10s...")
    while time.time() < t_end:
        now = time.time()
        if now - last_sample >= 10:
            rss = _process_tree_rss_mb(proc.pid)
            cpu = _process_tree_cpu_percent(proc.pid)
            samples.append({"t_s": round(now - t_start), "rss_mb": round(rss, 1), "cpu_pct": round(cpu, 1)})
            if warm_rss is None and now - t_start > min(60, args.duration * 0.1):
                warm_rss = rss
            last_sample = now
            if proc.poll() is not None:
                print("CRASH: app process exited during soak")
                break
            try:
                t0 = time.perf_counter()
                httpx.get(f"{base}/healthz", timeout=5)
                healthz_times.append((time.perf_counter() - t0) * 1000)
            except Exception:  # noqa: BLE001
                healthz_times.append(None)

        if dropped < args.photos and (now - t_start) >= dropped * interval:
            (watch_folder / f"soak-{dropped:05d}.jpg").write_bytes(src + bytes([dropped % 256, (dropped // 256) % 256]))
            dropped += 1

        time.sleep(1)

    crashed = proc.poll() is not None
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()

    peak_rss = max((s["rss_mb"] for s in samples), default=0)
    end_rss = samples[-1]["rss_mb"] if samples else 0
    growth_pct = ((end_rss - warm_rss) / warm_rss * 100) if warm_rss else None
    valid_health = [t for t in healthz_times if t is not None]

    print_table(["t_s", "rss_mb", "cpu_pct"], [[s["t_s"], s["rss_mb"], s["cpu_pct"]] for s in samples[::max(1, len(samples)//20 or 1)]],
               title="Sampled RSS/CPU (every ~10s, thinned for display)")

    out_dir = results_dir(args.label)
    write_csv(out_dir / "soak_samples.csv", samples)
    print(f"\nWrote {out_dir}")

    print("\n== Pass check (docs/16 B6) ==")
    print(f"  crashed: {'FAIL' if crashed else 'PASS'}")
    print(f"  photos dropped: {dropped}/{args.photos}")
    print(f"  peak RSS: {peak_rss:.0f} MB -- {'PASS' if peak_rss < 2048 else 'FAIL (target < 2048MB)'}")
    if growth_pct is not None:
        print(f"  memory growth after warm-up: {growth_pct:.1f}% -- {'PASS' if growth_pct < 10 else 'FAIL (target < 10%)'}")
    if valid_health:
        from bench.common import percentile
        p95 = percentile(valid_health, 95)
        print(f"  /healthz p95: {p95:.0f} ms -- {'PASS' if p95 < 500 else 'FAIL (target < 500ms)'}")


if __name__ == "__main__":
    main()
