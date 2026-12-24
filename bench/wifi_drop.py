"""Stage 5: the laptop loses Wi-Fi for a while, then gets it back (test copy only).

    SNAP_TEST_EDGE=<staging url> python bench/wifi_drop.py --public-id ID --off 90

1. Checks the edge sees the test laptop online.
2. Turns Wi-Fi off for --off seconds. Wi-Fi is turned back on by itself in a `finally`
   block and by signal handlers, so an error or Ctrl-C cannot leave it off; a last check
   runs at exit as well.
3. With Wi-Fi back: waits for the edge to see the laptop online again with no touch,
   sends a selfie and waits for it to be matched.
Prints each step with the time. Never run it on an event day or against the live app.
"""
from __future__ import annotations

import argparse
import atexit
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

DEVICE = "en0"
ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
T0 = time.time()


def say(msg: str) -> None:
    print(f"[{time.time() - T0:6.1f} s] {msg}", flush=True)


def wifi(on: bool) -> None:
    subprocess.run(["networksetup", "-setairportpower", DEVICE, "on" if on else "off"], check=False)


def wifi_is_on() -> bool:
    out = subprocess.run(["networksetup", "-getairportpower", DEVICE], capture_output=True, text=True).stdout
    return out.strip().endswith("On")


def restore(*_):
    if not wifi_is_on():
        wifi(True)
        say("Wi-Fi turned back on (safety net)")
    if _:
        sys.exit(1)


def get(url, headers=None, data=None, method="GET"):
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, {}
    except OSError:
        return None, {}


def wait_for(what, check, timeout):
    t = time.time()
    while time.time() - t < timeout:
        if check():
            say(f"{what}: yes after {time.time() - t:.0f} s")
            return True
        time.sleep(3)
    say(f"{what}: NO within {timeout} s")
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--public-id", required=True)
    ap.add_argument("--off", type=float, default=90)
    args = ap.parse_args()
    edge = os.environ["SNAP_TEST_EDGE"].rstrip("/")
    if "staging" not in edge:
        raise SystemExit("staging only")
    atexit.register(restore)
    signal.signal(signal.SIGINT, restore)
    signal.signal(signal.SIGTERM, restore)
    online = lambda: get(f"{edge}/api/e/{args.public_id}")[1].get("laptop_online") is True  # noqa: E731
    ok = wait_for("edge sees the laptop online before the test", online, 60)
    try:
        say(f"Wi-Fi OFF for {args.off:.0f} s")
        wifi(False)
        time.sleep(args.off)
    finally:
        wifi(True)
        say("Wi-Fi ON")
    wait_for("network back", lambda: get(f"{edge}/api/health")[0] == 200, 120)
    say("edge says laptop online right after: %s" % online())
    ok &= wait_for("edge sees the laptop online again, no touch", online, 120)
    from bench.load_edge import multipart  # same selfie as the load test
    body, ctype = multipart([("submission_id", uuid.uuid4().hex), ("consent", "on"), ("adult", "on")] +
                            [("selfie", (ROOT / "tests/fixtures/obama2.jpg").read_bytes())] * 3)
    status, first = get(f"{edge}/api/e/{args.public_id}/selfie", {"Content-Type": ctype}, body, "POST")
    say(f"selfie sent: {status}")
    token = first.get("token")
    ok &= bool(token) and wait_for(
        "selfie matched after the drop",
        lambda: get(f"{edge}/api/g/feed?since=0", {"X-Guest-Token": token})[1].get("edge", {}).get("state") == "matched", 180)
    say("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
