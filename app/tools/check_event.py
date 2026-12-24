"""Check my event: the whole guest path on the edge, from the public internet, in plain words.

    python -m app.tools.check_event            # every live event, plus the full-path selfie test
    python -m app.tools.check_event --no-selfie

For each live event: the QR address opens the guest page, and the event's details come back
with this laptop shown as online. Then a test selfie goes to the event named
"Check (test only)" (never a real event) and the check waits for this laptop's answer to come
back through the edge. Prints PASS or FAIL lines and ends with READY TO SCAN or NOT READY.
Reads the database only. The test selfie is a public test photo from tests/fixtures.
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from sqlalchemy import select

from ..config import settings
from ..db import Event, SessionLocal

CHECK_EVENT_NAME = "Check (test only)"
FACE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "obama2.jpg"
UA = "Mozilla/5.0 (SnapMatch check) AppleWebKit/537.36 (KHTML, like Gecko) Mobile Safari/537.36"


def _get(url: str, headers: dict | None = None, timeout: float = 20) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _post_selfie(url: str, data: bytes) -> tuple[int, dict]:
    boundary = uuid.uuid4().hex
    fields = [("submission_id", uuid.uuid4().hex), ("consent", "on"), ("adult", "on")]
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields)
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="selfie"; filename="check.jpg"\r\n'
             "Content-Type: image/jpeg\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"User-Agent": UA, "Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except ValueError:
            return e.code, {}


def check(edge_url: str, selfie: bool = True, wait_seconds: float = 120) -> list[tuple[bool, str, str]]:
    """[(passed, what, what to do)]"""
    out: list[tuple[bool, str, str]] = []
    with SessionLocal() as db:
        events = [(e.public_id, e.name) for e in db.scalars(select(Event).where(Event.status == "live")).all()]
    if not edge_url:
        return [(False, "no guest page address is set", "set SNAP_EDGE_URL (docs/RUNBOOK.md)")]
    if not events:
        out.append((False, "no event is live", "set your event to Live in the dashboard"))
    for pid, name in events:
        t0 = time.time()
        try:
            status, body = _get(f"{edge_url}/e/{pid}", {"Sec-Fetch-Mode": "navigate"})
            page_ok = status == 200 and b"edge-boot.js" in body
            status, raw = _get(f"{edge_url}/api/e/{pid}")
            info = json.loads(raw) if status == 200 else {}
        except (OSError, ValueError) as e:
            out.append((False, f"'{name}': the guest page did not open ({type(e).__name__})", "check this laptop's internet, then run this again"))
            continue
        ms = int((time.time() - t0) * 1000)
        out.append((page_ok, f"'{name}': QR address opens the guest page ({ms} ms)", "redeploy the edge site (docs/RUNBOOK.md)"))
        out.append((info.get("name") == name, f"'{name}': the page shows the event's own name", "wait a minute for this laptop to send it, then run this again"))
        out.append((bool(info.get("laptop_online")), f"'{name}': guests see this laptop as online", "keep SnapMatch running and the laptop online"))
        out.append((bool(info.get("guests_open")), f"'{name}': open to new guests", "turn on guest selfies in the event's settings"))
    if selfie:
        check_pid = next((pid for pid, name in events if name == CHECK_EVENT_NAME), None)
        if not check_pid:
            out.append((False, "full path: no live event named 'Check (test only)'", "create it once and set it to Live; it is only for this check"))
        else:
            status, body = _post_selfie(f"{edge_url}/api/e/{check_pid}/selfie", FACE.read_bytes())
            if status != 200:
                out.append((False, f"full path: test selfie refused ({status} {body.get('error', '')})", "see the message above, then run this again"))
            else:
                token, t0, state = body["token"], time.time(), "received"
                while time.time() - t0 < wait_seconds:
                    time.sleep(3)
                    st, raw = _get(f"{edge_url}/api/g/feed?since=0", {"X-Guest-Token": token})
                    if st == 200:
                        state = json.loads(raw)["edge"]["state"]
                        if state not in ("received", "checking"):
                            break
                took = round(time.time() - t0)
                ok = state in ("matched", "no_match")
                out.append((ok, f"full path: test selfie went out, was matched on this laptop and came back ({state}, {took} s)",
                            "keep SnapMatch running; if this keeps failing, see docs/RUNBOOK.md"))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-selfie", action="store_true")
    args = ap.parse_args(argv)
    results = check(settings.edge_url, selfie=not args.no_selfie)
    for ok, what, todo in results:
        print(f"{'PASS' if ok else 'FAIL'}  {what}")
        if not ok:
            print(f"      -> {todo}")
    failed = sum(1 for ok, _, _ in results if not ok)
    print()
    print("READY TO SCAN: every check passed." if not failed else f"NOT READY: {failed} check(s) failed.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
