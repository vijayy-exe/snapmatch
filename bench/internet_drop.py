"""Internet drop test (step 3): turn this Mac's Wi-Fi off, then on, and time how long until
the phone-like public check (relay -> tunnel -> guest page, test event) works again.

    python bench/internet_drop.py --off 45

WARNING: guests cannot reach SnapMatch while Wi-Fi is off, and anything else on this Mac
loses its connection too. Run it only when no guests are using it. Wi-Fi is always turned
back on, also on Ctrl-C or an error. Needs no admin password (networksetup).
Writes one JSON line to evidence/step3/internet_drop.jsonl.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import publiccheck  # noqa: E402

RELAY = "https://snapmatch-relay.vijay-snapmatch.workers.dev"
EVENT = (ROOT / "evidence" / "step1" / "test_event_id.txt").read_text().strip()
STATUS = Path.home() / "Library" / "Application Support" / "SnapMatch" / "run" / "tunnels.json"


def wifi(on: bool, device: str) -> None:
    subprocess.run(["networksetup", "-setairportpower", device, "on" if on else "off"], check=True)


def tunnels_state() -> dict:
    try:
        s = json.loads(STATUS.read_text())
        return {"state": s.get("state"), "main_url": s.get("main_url"), "switches": len(s.get("switches") or [])}
    except (OSError, ValueError):
        return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--off", type=float, default=45)
    ap.add_argument("--device", default="en0")
    args = ap.parse_args()
    before = publiccheck.check_once(RELAY, EVENT)
    if not before["ok"]:
        raise SystemExit(f"not ready before the test: {before.get('reason')}")
    t_before = tunnels_state()
    seen_states = []
    wifi(False, args.device)
    t_off = time.time()
    try:
        while time.time() - t_off < args.off:
            s = tunnels_state().get("state")
            if s and (not seen_states or seen_states[-1] != s):
                seen_states.append(s)
            time.sleep(2)
    finally:
        wifi(True, args.device)
    t_on = time.time()
    back = None
    while time.time() - t_on < 600:
        s = tunnels_state().get("state")
        if s and seen_states[-1:] != [s]:
            seen_states.append(s)
        if publiccheck.check_once(RELAY, EVENT)["ok"]:
            back = round(time.time() - t_on, 1)
            break
        time.sleep(3)
    after = tunnels_state()
    row = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "wifi_off_s": args.off, "guest_back_after_wifi_on_s": back,
           "states_seen": seen_states, "same_address": after.get("main_url") == t_before.get("main_url"),
           "switches_during": after.get("switches", 0) - t_before.get("switches", 0),
           "pass": back is not None and back <= 120}
    out = ROOT / "evidence" / "step3"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "internet_drop.jsonl", "a") as fh:
        fh.write(json.dumps(row) + "\n")
    print(json.dumps(row))


if __name__ == "__main__":
    main()
