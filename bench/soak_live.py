"""3-hour soak, run as its own process (step 8 of the wedding-ready brief).

    nohup .venv/bin/python bench/soak_live.py --hours 3 &      # detached; survives the terminal
    python bench/soak_live.py --summary                         # read the result afterwards

Two things at once:
- LIVE, read-only: every minute the phone-like check (DNS over HTTPS, Cloudflare, relay,
  guest page) for the TEST event only, plus open files and memory of the live app and
  tunnels processes and free disk. Catches leaks like the open-file one of 24 Dec 2026.
- TEST COPY, busy: every 10 minutes a wave of 30 simulated guests through the test copy's
  own tunnel and 20 new photos imported, so the same code runs under load for hours.

Writes evidence/step8/soak.jsonl (one line a minute) and soak-summary.txt at the end.
Never restarts or changes the live install.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

OUT = ROOT / "evidence" / "step8"
LIVE_DATA = Path.home() / "Library" / "Application Support" / "SnapMatch"
RELAY = "https://snapmatch-relay.vijay-snapmatch.workers.dev"
TEST_EVENT = (ROOT / "evidence" / "step1" / "test_event_id.txt").read_text().strip()


def tree(pid: int) -> dict:
    import psutil
    try:
        p = psutil.Process(pid)
        procs = [p] + p.children(recursive=True)
    except psutil.Error:
        return {"alive": False}
    rss = fds = 0
    for q in procs:
        try:
            rss += q.memory_info().rss
            fds += q.num_fds()
        except psutil.Error:
            pass
    return {"alive": True, "rss_mb": round(rss / 2 ** 20), "fds": fds, "procs": len(procs)}


def live_sample() -> dict:
    from app import publiccheck
    r = publiccheck.check_once(RELAY, TEST_EVENT)
    out = {"t": time.time(), "public_ok": r["ok"], "reason": r.get("reason"), "used": r.get("used"),
           "ms": r.get("ms")}
    for name in ("app", "tunnels"):
        try:
            st = json.loads((LIVE_DATA / "run" / f"{name}.supervisor.json").read_text())
            out[name] = tree(st["child_pid"]) | {"restarts": st.get("restarts")}
        except (OSError, ValueError, KeyError):
            out[name] = {"alive": False}
    try:
        t = json.loads((LIVE_DATA / "run" / "tunnels.json").read_text())
        out["tunnels_state"] = t.get("state")
        out["tunnels_age_s"] = round(time.time() - t.get("updated", 0))
        out["switches"] = len(t.get("switches") or [])
    except (OSError, ValueError):
        out["tunnels_state"] = None
    out["disk_free_gb"] = round(shutil.disk_usage(LIVE_DATA).free / 2 ** 30, 1)
    return out


def test_copy_wave(i: int) -> dict:
    import testcopy
    s = testcopy.status()
    url = s.get("main_url")
    if not url:
        return {"wave": i, "error": "test copy has no address"}
    t0 = time.time()
    p = subprocess.run([sys.executable, "bench/load_guests.py", "--base-url", url, "--public-id",
                        (testcopy.TEST / "event_id").read_text().strip(), "--guests", "30", "--window", "60",
                        "--label", "soak"], cwd=ROOT, capture_output=True, text=True, timeout=900)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith("Error rate")), "")
    p95 = next((ln for ln in p.stdout.splitlines() if ln.startswith("All requests")), "")
    # 20 more photos into the test event
    from crash_matrix import ADMIN, event_id, make_photos, start_import, wait_import
    with tempfile.TemporaryDirectory(prefix="snap-soak-") as tmp:
        make_photos(Path(tmp), 20, seed=int(time.time()))
        start_import(event_id(), Path(tmp))
        imp = wait_import(event_id(), timeout=600)
    return {"wave": i, "seconds": round(time.time() - t0), "errors": line, "p95": p95,
            "imported": imp.get("saved"), "import_error": imp.get("error") or None, "admin": ADMIN}


def summary() -> str:
    rows = [json.loads(ln) for ln in open(OUT / "soak.jsonl")]
    live = [r for r in rows if "public_ok" in r]
    waves = [r for r in rows if "wave" in r]
    ok = sum(1 for r in live if r["public_ok"])
    first, last = live[0], live[-1]

    def growth(name, key):
        a, b = first.get(name, {}).get(key), last.get(name, {}).get(key)
        peak = max((r.get(name, {}).get(key) or 0) for r in live)
        return f"{a} -> {b} (peak {peak})"
    lines = [
        f"Soak {time.strftime('%d %b %H:%M', time.localtime(first['t']))} to "
        f"{time.strftime('%H:%M', time.localtime(last['t']))} "
        f"({(last['t'] - first['t']) / 3600:.2f} h)",
        f"LIVE public check (test event): {ok} of {len(live)} passed "
        f"({100 * ok / max(1, len(live)):.1f}%)",
        f"LIVE app open files {growth('app', 'fds')}, memory MB {growth('app', 'rss_mb')}, "
        f"supervisor restarts {first.get('app', {}).get('restarts')} -> {last.get('app', {}).get('restarts')}",
        f"LIVE tunnels open files {growth('tunnels', 'fds')}, memory MB {growth('tunnels', 'rss_mb')}, "
        f"restarts {first.get('tunnels', {}).get('restarts')} -> {last.get('tunnels', {}).get('restarts')}, "
        f"switches {first.get('switches')} -> {last.get('switches')}",
        f"LIVE disk free GB {first.get('disk_free_gb')} -> {last.get('disk_free_gb')}",
        f"TEST COPY waves: {len(waves)} (30 guests + 20 photos each)",
    ]
    lines += [f"  wave {w['wave']}: {w.get('errors')} | {w.get('p95')} | imported {w.get('imported')}"
              for w in waves]
    fails = [r for r in live if not r["public_ok"]]
    if fails:
        lines.append("Failed live checks:")
        lines += [f"  {time.strftime('%H:%M:%S', time.localtime(r['t']))} {r.get('reason')}" for r in fails[:30]]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=3)
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if args.summary:
        print(summary())
        return
    import testcopy
    os.environ.update(testcopy.env())  # the test copy's settings for the wave helpers
    if not testcopy.status().get("main_url"):
        subprocess.run([sys.executable, "bench/testcopy.py", "up"], cwd=ROOT, check=True)
        time.sleep(60)
    end = time.time() + args.hours * 3600
    next_wave, wave = time.time() + 120, 0
    with open(OUT / "soak.jsonl", "a") as log:
        while time.time() < end:
            t0 = time.time()
            try:
                row = live_sample()
            except Exception as e:  # noqa: BLE001
                row = {"t": time.time(), "public_ok": False, "reason": f"soak error {type(e).__name__}: {e}"}
            log.write(json.dumps(row) + "\n")
            log.flush()
            if time.time() >= next_wave:
                wave += 1
                try:
                    w = test_copy_wave(wave)
                except Exception as e:  # noqa: BLE001
                    w = {"wave": wave, "error": f"{type(e).__name__}: {e}"}
                w["t"] = time.time()
                log.write(json.dumps(w) + "\n")
                log.flush()
                next_wave = time.time() + 600
            time.sleep(max(1, 60 - (time.time() - t0)))
    (OUT / "soak-summary.txt").write_text(summary() + "\n")
    print(summary())


if __name__ == "__main__":
    main()
