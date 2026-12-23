"""Follow the whole public chain the way a phone does, and say pass or fail.

    python scripts/live/check_public.py --event PUBLIC_ID [--count 20 --interval 15]
           [--relay URL] [--log FILE]

See app/publiccheck.py for what is checked. Requests start on this Mac, so this is not
an outside check: scripts/live/check_outside.py is. Each check is one JSON line in --log.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.publiccheck import DEFAULT_RELAY, _ctx, check_once  # noqa: E402,F401

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--event", required=True)
    ap.add_argument("--relay", default=DEFAULT_RELAY)
    ap.add_argument("--count", type=int, default=1)
    ap.add_argument("--interval", type=float, default=15)
    ap.add_argument("--log")
    args = ap.parse_args(argv)
    fails = 0
    for i in range(args.count):
        r = check_once(args.relay.rstrip("/"), args.event)
        line = json.dumps(r)
        if args.log:
            with open(args.log, "a") as fh:
                fh.write(line + "\n")
        print(f"{i + 1:>3} {'PASS' if r['ok'] else 'FAIL'} {r['time']} "
              f"{r.get('total_ms', '')}ms {r.get('reason', '')} assets={r['steps'].get('assets', {}).get('count', '-')}",
              flush=True)
        fails += not r["ok"]
        if i + 1 < args.count:
            time.sleep(args.interval)
    print(f"{args.count - fails} of {args.count} passed")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
