"""Measure the restart gap on the test copy (bench/testcopy.py up first).

    python bench/restart_gap.py app 5       # kill -9 the app 5 times
    python bench/restart_gap.py tunnel 5    # kill -9 the main cloudflared 5 times

For each run: when the phone-like chain check (app.publiccheck through the local relay)
works again, whether the public address stayed the same, and for tunnel runs when the
tunnels process switched and when a new spare was ready. One JSON line per run in
evidence/step2/restart_gap.jsonl.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))
import testcopy  # noqa: E402

os.environ.update(testcopy.env())
from app import publiccheck  # noqa: E402

OUT = ROOT / "evidence" / "step2"
EVENT = (testcopy.TEST / "event_id").read_text().strip()


def chain_ok() -> tuple[bool, dict]:
    r = publiccheck.check_once(testcopy.RELAY, EVENT)
    return r["ok"], r


def wait_ready(timeout: float = 300) -> dict:
    """Both tunnels warm and the chain works."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = testcopy.status()
        if s.get("state") == "online" and s.get("spare") and chain_ok()[0]:
            return s
        time.sleep(2)
    raise SystemExit("test copy never became ready")


def time_until(pred, start: float, timeout: float, step: float = 0.5) -> float | None:
    while time.time() - start < timeout:
        if pred():
            return round(time.time() - start, 1)
        time.sleep(step)
    return None


def run_app() -> dict:
    s = wait_ready()
    url_before = s["main_url"]
    child = json.loads((testcopy.TEST / "data" / "run" / "app.supervisor.json").read_text())["child_pid"]
    t0 = time.time()
    os.kill(child, signal.SIGKILL)
    time.sleep(0.3)
    down_seen = not chain_ok()[0]
    back = time_until(lambda: chain_ok()[0], t0, 180, step=1)
    s2 = testcopy.status()
    return {"kind": "app", "killed_pid": child, "guest_back_s": back, "down_seen": down_seen,
            "same_address": s2.get("main_url") == url_before, "time": time.strftime("%H:%M:%S")}


def run_tunnel() -> dict:
    s = wait_ready()
    main = s["main"]
    pid = s["slots"][main]["pid"]
    url_before = s["main_url"]
    t0 = time.time()
    os.killpg(pid, signal.SIGKILL)
    first = {}

    def guest_ok():
        ok, r = chain_ok()
        if ok:
            first.setdefault("used", r.get("used"))
        return ok
    guest = time_until(guest_ok, t0, 120, step=1)
    switched = time_until(lambda: testcopy.status().get("main") not in (None, main), t0, 120)
    spare = time_until(lambda: bool(testcopy.status().get("spare")), t0, 600, step=2)
    s2 = testcopy.status()
    return {"kind": "tunnel", "guest_back_s": guest, "guest_used": first.get("used"),
            "switch_s": switched, "new_spare_ready_s": spare, "old_main": url_before,
            "new_main": s2.get("main_url"), "time": time.strftime("%H:%M:%S")}


def main() -> None:
    kind, n = sys.argv[1], int(sys.argv[2])
    OUT.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        r = run_app() if kind == "app" else run_tunnel()
        r["run"] = i + 1
        with open(OUT / "restart_gap.jsonl", "a") as fh:
            fh.write(json.dumps(r) + "\n")
        print(json.dumps(r), flush=True)
        time.sleep(20)


if __name__ == "__main__":
    main()
