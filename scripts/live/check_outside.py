"""Check the public chain from outside this Mac's network, using check-host.net.

    python scripts/live/check_outside.py --event TEST_PUBLIC_ID [--count 20 --interval 15]

check-host.net is free and needs no account. Its servers in other countries fetch the
relay page and the laptop's guest page and report the status code. Its reports are
PUBLIC, so only ever pass the test event here (evidence/step1/test_event_id.txt), never
the real wedding QR, a guest link or an admin address.

check-host only reports status codes, not page content, so every round also runs the
full content check from this Mac (check_public.py) at the same moment. A round passes
only when the outside servers got 200 for every address and the content check passed.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_public  # noqa: E402  (re-exports app.publiccheck)

API = "https://check-host.net"
# Fixed servers in countries without heavy internet filtering. With random nodes, a server
# in Iran timed out on its own network (24 Dec), which says nothing about SnapMatch.
NODES = ["in1", "sg1", "de1"]  # Mumbai, Singapore, Frankfurt


class CheckerLimited(Exception):
    pass


def _api(path: str) -> dict:
    req = urllib.request.Request(API + path, headers={"Accept": "application/json",
                                                       "User-Agent": "SnapMatchCheck/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20, context=check_public._ctx()) as r:
            return json.loads(r.read())
    except (OSError, ValueError) as e:
        # This Mac could not talk to check-host itself (24 Dec 2026: its API timed out while a
        # load test filled the connection). That says nothing about SnapMatch: not counted.
        raise CheckerLimited(f"checker unreachable: {type(e).__name__}: {e}") from e


def outside_status(url: str) -> dict:
    """{node: status or error} for one URL from NODES outside servers."""
    q = urllib.parse.urlencode([("host", url)] + [("node", f"{n}.node.check-host.net") for n in NODES])
    # check-host limits how often one address may ask. A refusal is the checker's limit, not
    # a SnapMatch failure: wait and ask again (up to about 3 minutes), never count it.
    for wait in (0, 15, 30, 45, 60, 60):
        time.sleep(wait)
        start = _api(f"/check-http?{q}")
        if "request_id" in start:
            break
    else:
        raise CheckerLimited(json.dumps(start)[:200])
    rid, nodes = start["request_id"], start["nodes"]
    result: dict = {}
    for _ in range(15):
        time.sleep(2)
        data = _api(f"/check-result/{rid}")
        if all(data.get(n) is not None for n in nodes):
            break
    for n, info in nodes.items():
        r = (data.get(n) or [[None]])[0]
        where = f"{info[1]} ({n.split('.')[0]})"
        if r is None or r == [None]:
            result[where] = "no answer"
        else:
            result[where] = str(r[3]) if len(r) > 3 and r[3] else str(r[2] or "error")
    return result


def round_once(relay: str, event: str) -> dict:
    local = check_public.check_once(relay, event)
    res = {"time": local["time"], "local_ok": local["ok"], "local_reason": local.get("reason"),
           "outside": {}}
    host = local.get("tunnel_host")
    urls = [f"{relay}/e/{event}"]
    if host:
        urls += [f"https://{host}/e/{event}", f"https://{host}/static/js/guest-entry.js"]
    try:
        for u in urls:
            label = "relay" if u.startswith(relay) else ("guest_page" if "/e/" in u else "script")
            res["outside"][label] = outside_status(u)
    except CheckerLimited as e:
        res["checker_limited"] = str(e)
    except Exception as e:  # noqa: BLE001
        res["outside_error"] = f"{type(e).__name__}: {e}"
    statuses = [s for per in res["outside"].values() for s in per.values()]
    res["outside_ok"] = bool(host) and len(res["outside"]) == 3 and bool(statuses) and \
        all(s == "200" for s in statuses)
    res["ok"] = res["local_ok"] and res["outside_ok"]
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--event", required=True)
    ap.add_argument("--relay", default=check_public.DEFAULT_RELAY)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--interval", type=float, default=15)
    ap.add_argument("--log")
    args = ap.parse_args(argv)
    passed = streak = best = 0
    first = time.time()
    i = 0
    skipped = 0
    while i < args.count:
        r = round_once(args.relay.rstrip("/"), args.event)
        if r.get("checker_limited"):
            # Not a result either way: the outside checker refused. Do not count the round.
            skipped += 1
            print(f"    checker refused ({r['checker_limited'][:80]}); round not counted", flush=True)
            if skipped > 20:
                print("check-host kept refusing: outside check NOT done")
                return 2
            time.sleep(60)
            continue
        if args.log:
            with open(args.log, "a") as fh:
                fh.write(json.dumps(r) + "\n")
        streak = streak + 1 if r["ok"] else 0
        best = max(best, streak)
        passed += r["ok"]
        where = ", ".join(sorted({w for per in r["outside"].values() for w in per}))
        print(f"{i + 1:>3} {'PASS' if r['ok'] else 'FAIL'} {r['time']} local={'ok' if r['local_ok'] else r['local_reason']} "
              f"outside={'ok' if r['outside_ok'] else json.dumps(r['outside'])} from {where}", flush=True)
        i += 1
        if i < args.count:
            time.sleep(args.interval)
    span = time.time() - first
    print(f"{passed} of {args.count} passed, longest run {best} in a row, over {span / 60:.1f} minutes")
    return 0 if passed == args.count else 1


if __name__ == "__main__":
    sys.exit(main())
