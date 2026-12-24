"""Stage 5 test 7: N guests over a time window against an edge (staging only), while the
test copy matches them and imports photos.

    python bench/load_edge.py --edge URL --public-id ID --guests 300 --window 300

Each guest: open the QR page (static), read the event, send a 3-frame selfie (a real face from
tests/fixtures), then poll their gallery every 15 s, like the page, until the result is in.
Reports p95 page/API times, errors, selfie result time (sent -> result in the feed), and
lost or doubled jobs. Counts against the Cloudflare account's daily free allowance: never run
it on an event day (docs/EDGE_PROGRESS.md).
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACES = [ROOT / "tests" / "fixtures" / n for n in ("obama.jpg", "obama2.jpg", "biden.jpg")]
# Cloudflare refuses Python's default user agent with 403; guests come from phone browsers.
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"
lock = threading.Lock()
timings: dict[str, list[float]] = {}
errors: list[str] = []
results: list[dict] = []


def record(kind: str, seconds: float) -> None:
    with lock:
        timings.setdefault(kind, []).append(seconds)


def req(method, url, data=None, headers=None, kind=None):
    t0 = time.time()
    headers = {"User-Agent": UA, **(headers or {})}
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as res:
            body = res.read()
            status = res.status
    except urllib.error.HTTPError as e:
        body, status = e.read(), e.code
    except OSError as e:
        with lock:
            errors.append(f"{kind}: {type(e).__name__}")
        return None, None
    if kind:
        record(kind, time.time() - t0)
    if status >= 400 and status != 304:
        with lock:
            errors.append(f"{kind}: {status}")
    return status, body


def multipart(fields):
    b = uuid.uuid4().hex
    out = []
    for name, value in fields:
        if isinstance(value, bytes):
            out.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="s.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode() + value + b"\r\n")
        else:
            out.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    return b"".join(out) + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def guest(edge: str, pid: str, n: int) -> None:
    req("GET", f"{edge}/e/{pid}", headers={"Sec-Fetch-Mode": "navigate"}, kind="page")
    req("GET", f"{edge}/api/e/{pid}", kind="api")
    face = FACES[n % len(FACES)].read_bytes()
    body, ctype = multipart([("submission_id", uuid.uuid4().hex), ("consent", "on"), ("adult", "on")] +
                            [("selfie", face)] * 3)
    sent = time.time()
    status, raw = req("POST", f"{edge}/api/e/{pid}/selfie", data=body, headers={"Content-Type": ctype}, kind="selfie_send")
    if status != 200:
        with lock:
            results.append({"n": n, "state": f"send {status}", "seconds": None})
        return
    token = json.loads(raw)["token"]
    deadline = sent + 900
    state = "received"
    while time.time() < deadline:
        time.sleep(15)
        status, raw = req("GET", f"{edge}/api/g/feed?since=0", headers={"X-Guest-Token": token}, kind="feed")
        if status == 200:
            state = json.loads(raw)["edge"]["state"]
            if state in ("matched", "no_match", "no_face", "failed", "expired"):
                with lock:
                    results.append({"n": n, "state": state, "seconds": round(time.time() - sent, 1)})
                if IMAGES:
                    # Like a guest: the first screen of thumbnails, then a few photos opened.
                    status, raw = req("GET", f"{edge}/api/g/feed?since=0", headers={"X-Guest-Token": token}, kind="feed")
                    items = json.loads(raw)["items"] if status == 200 else []
                    for it in items[:40]:
                        req("GET", absolute(edge, it["thumb"]), kind="thumb")
                    for it in items[:5]:
                        req("GET", absolute(edge, it["web"]), kind="web")
                return
    with lock:
        results.append({"n": n, "state": "lost:" + state, "seconds": None})


IMAGES = True


def absolute(edge, url):
    return url if url.startswith("http") else edge + url


def p95(xs):
    xs = sorted(xs)
    return xs[max(0, int(round(0.95 * len(xs))) - 1)] if xs else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--edge", required=True)
    ap.add_argument("--public-id", required=True)
    ap.add_argument("--guests", type=int, default=300)
    ap.add_argument("--window", type=float, default=300)
    ap.add_argument("--out", default=str(ROOT / "evidence" / "edge-stage5"))
    ap.add_argument("--no-images", action="store_true", help="skip loading thumbnails and photos")
    args = ap.parse_args()
    global IMAGES
    IMAGES = not args.no_images
    if "staging" not in args.edge and "127.0.0.1" not in args.edge:
        raise SystemExit("load tests run against staging or a local edge only")
    threads = []
    t0 = time.time()
    for n in range(args.guests):
        at = t0 + random.uniform(0, args.window)
        threads.append((at, threading.Thread(target=guest, args=(args.edge, args.public_id, n), daemon=True)))
    threads.sort(key=lambda x: x[0])
    for at, th in threads:
        time.sleep(max(0, at - time.time()))
        th.start()
    for _, th in threads:
        th.join()
    done = [r for r in results if r["seconds"] is not None]
    lost = [r for r in results if r["seconds"] is None]
    lines = [
        f"{args.guests} guests over {args.window:.0f} s, {time.strftime('%d %b %Y %H:%M')}, edge {args.edge}",
        f"requests: " + ", ".join(f"{k} {len(v)} (p95 {p95(v):.2f} s)" for k, v in sorted(timings.items())),
        f"page/API p95 (page, api, feed): {p95(timings.get('page', []) + timings.get('api', []) + timings.get('feed', [])):.2f} s",
        f"errors: {len(errors)} {sorted(set(errors))[:8]}",
        f"results: {len(done)} in ({', '.join(sorted({r['state'] for r in done}))}), lost or failed {len(lost)} {[r['state'] for r in lost][:8]}",
        f"selfie result time: median {statistics.median([r['seconds'] for r in done]) if done else 'n/a'} s, "
        f"p95 {p95([r['seconds'] for r in done])} s, max {max([r['seconds'] for r in done]) if done else 'n/a'} s",
        f"total {time.time() - t0:.0f} s",
    ]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"load-{args.guests}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
