"""Crash test matrix on the TEST COPY only (bench/testcopy.py up first). Step 3 of the
wedding-ready brief: break things the way a real day can, then count what survived.

    python bench/crash_matrix.py import-kill     # kill -9 the app in the middle of an import
    python bench/crash_matrix.py worker-kill     # kill a face worker while photos are processed
    python bench/crash_matrix.py tunnels-both    # kill both cloudflared at once
    python bench/crash_matrix.py disk-full       # import into a small disk image until it is full
    python bench/crash_matrix.py all

Each scenario prints one JSON line (also appended to evidence/step3/crash_matrix.jsonl) with
counts and checks: rows vs files, duplicates, database integrity, photos left unprocessed.
Never touches the live copy: refuses to run unless the test copy's ports answer and the
data folder is ~/SnapMatchTest.
"""
from __future__ import annotations

from contextlib import closing

import hashlib
import io
import json
import os
import random
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))
import testcopy  # noqa: E402

os.environ.update(testcopy.env())
from app import publiccheck  # noqa: E402

DATA = testcopy.TEST / "data"
DB = DATA / "snapmatch.db"
ADMIN = f"http://127.0.0.1:{testcopy.ADMIN_PORT}"
GUEST = f"http://127.0.0.1:{testcopy.GUEST_PORT}"
OUT = ROOT / "evidence" / "step3"
FIXTURES = ROOT / "tests" / "fixtures"
EVENT_PUBLIC = (testcopy.TEST / "event_id").read_text().strip()


def guard() -> None:
    assert str(DATA).startswith(str(Path.home() / "SnapMatchTest")), DATA
    assert testcopy.GUEST_PORT != 8000 and testcopy.ADMIN_PORT != 8001
    if http(GUEST + "/healthz")[0] != 200:
        raise SystemExit("test copy is not up: python bench/testcopy.py up")


def http(url: str, data: dict | None = None, accept: str = "", timeout: float = 30) -> tuple[int, bytes]:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers={"Accept": accept} if accept else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:  # noqa: BLE001
        return 0, b""


def ro() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=10)


def event_id() -> int:
    with closing(ro()) as c:
        return c.execute("select id from events where public_id=?", (EVENT_PUBLIC,)).fetchone()[0]


def counts(eid: int) -> dict:
    with closing(ro()) as c:
        rows = c.execute("select storage_key, status, sha1 from photos where event_id=?", (eid,)).fetchall()
        integrity = c.execute("pragma integrity_check").fetchone()[0]
    keys = {r[0] for r in rows}
    folder = DATA / "photos" / str(eid)
    dirs = {p.name for p in folder.iterdir() if p.is_dir()} if folder.exists() else set()
    missing = [k for k in keys if not (folder / k / "original.jpg").exists()]
    tmp_left = [str(p) for p in folder.rglob(".*.tmp")] if folder.exists() else []
    sha = [r[2] for r in rows if r[2]]
    by_status: dict[str, int] = {}
    for r in rows:
        by_status[r[1]] = by_status.get(r[1], 0) + 1
    return {"rows": len(rows), "by_status": by_status, "files_dirs": len(dirs),
            "rows_without_file": len(missing), "dirs_without_row": len(dirs - keys),
            "duplicate_sha1": len(sha) - len(set(sha)), "tmp_files_left": len(tmp_left),
            "integrity": integrity}


def make_photos(folder: Path, n: int, seed: int) -> None:
    """n different photos with real faces: fixture photos, cropped, scaled and tinted."""
    from PIL import Image, ImageEnhance
    rnd = random.Random(seed)
    sources = [Image.open(p).convert("RGB") for p in sorted(FIXTURES.glob("*.jpg"))]
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        img = rnd.choice(sources)
        w, h = img.size
        dx, dy = rnd.randint(0, w // 12), rnd.randint(0, h // 12)
        crop = img.crop((dx, dy, w - rnd.randint(0, w // 12), h - rnd.randint(0, h // 12)))
        scale = rnd.uniform(1.2, 2.2)
        crop = crop.resize((int(crop.width * scale), int(crop.height * scale)))
        crop = ImageEnhance.Brightness(crop).enhance(rnd.uniform(0.85, 1.15))
        crop.save(folder / f"crash_{seed}_{i:04d}.jpg", "JPEG", quality=rnd.randint(80, 95))


def app_child() -> int:
    return json.loads((DATA / "run" / "app.supervisor.json").read_text())["child_pid"]


def wait_health(timeout: float = 180) -> float | None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        if http(GUEST + "/healthz", timeout=3)[0] == 200 and http(ADMIN + "/healthz", timeout=3)[0] == 200:
            return round(time.time() - t0, 1)
        time.sleep(1)
    return None


def import_status(eid: int) -> dict:
    code, body = http(f"{ADMIN}/dashboard/events/{eid}/photos/import-status.json", timeout=5)
    return json.loads(body) if code == 200 else {}


def start_import(eid: int, folder: Path) -> dict:
    code, body = http(f"{ADMIN}/dashboard/events/{eid}/photos/import-folder", {"folder": str(folder)},
                      accept="application/json")
    return json.loads(body) if code == 200 else {"http": code}


def wait_import(eid: int, timeout: float = 900) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = import_status(eid)
        if s and not s.get("running"):
            return s
        time.sleep(1)
    return {"timeout": True}


def wait_processed(eid: int, timeout: float = 1200) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = counts(eid)
        if not c["by_status"].get("pending") and not c["by_status"].get("processing"):
            c["processed_after_s"] = round(time.time() - t0, 1)
            return c
        time.sleep(3)
    c = counts(eid)
    c["processed_timeout"] = True
    return c


def record(result: dict) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    result["time"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(OUT / "crash_matrix.jsonl", "a") as fh:
        fh.write(json.dumps(result) + "\n")
    print(json.dumps(result), flush=True)
    return result


def healthy_counts(c: dict, expect_rows: int | None = None) -> bool:
    ok = (c["integrity"] == "ok" and c["rows_without_file"] == 0 and c["duplicate_sha1"] == 0
          and c["tmp_files_left"] == 0 and not c["by_status"].get("pending")
          and not c["by_status"].get("processing"))
    return ok and (expect_rows is None or c["rows"] == expect_rows)


# ---------- scenarios ----------
def import_kill(n: int = 120) -> dict:
    eid = event_id()
    before = counts(eid)["rows"]
    with tempfile.TemporaryDirectory(prefix="snap-crash-") as tmp:
        folder = Path(tmp)
        make_photos(folder, n, seed=int(time.time()))
        start_import(eid, folder)
        t0 = time.time()
        while time.time() - t0 < 300 and import_status(eid).get("done", 0) < n // 4:
            time.sleep(0.3)
        done_at_kill = import_status(eid).get("done", 0)
        pid = app_child()
        os.kill(pid, signal.SIGKILL)
        back = wait_health()
        # What the organiser does after a crash: press "Import" on the same folder again.
        again = start_import(eid, folder)
        final = wait_import(eid)
        c = wait_processed(eid)
    new_rows = c["rows"] - before
    return record({"scenario": "import-kill", "photos_in_folder": n, "done_when_killed": done_at_kill,
                   "app_back_s": back, "second_import": {k: final.get(k) for k in ("saved", "duplicate", "invalid", "error")},
                   "new_rows": new_rows, **c,
                   "pass": healthy_counts(c) and new_rows == n and back is not None})


def _pool_children(parent: int) -> list[int]:
    out = subprocess.run(["pgrep", "-P", str(parent)], capture_output=True, text=True).stdout.split()
    kids = []
    for pid in map(int, out):
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        if "multiprocessing" in cmd or "spawn_main" in cmd:
            kids.append(pid)
    return kids


def worker_kill(n: int = 80, kills: int = 3) -> dict:
    eid = event_id()
    before = counts(eid)["rows"]
    with tempfile.TemporaryDirectory(prefix="snap-crash-") as tmp:
        folder = Path(tmp)
        make_photos(folder, n, seed=int(time.time()) + 7)
        start_import(eid, folder)
        killed = []
        t0 = time.time()
        while len(killed) < kills and time.time() - t0 < 300:
            kids = _pool_children(app_child())
            if kids and counts(eid)["by_status"].get("pending"):
                victim = kids[0]
                try:
                    os.kill(victim, signal.SIGKILL)
                    killed.append(victim)
                except ProcessLookupError:
                    pass
                time.sleep(4)
            else:
                time.sleep(0.5)
        wait_import(eid)
        c = wait_processed(eid)
    new_rows = c["rows"] - before
    failed = c["by_status"].get("failed", 0)
    return record({"scenario": "worker-kill", "photos": n, "workers_killed": len(killed), "new_rows": new_rows,
                   **c, "note": "failed = photos set aside after stopping the face search twice",
                   "pass": healthy_counts(c) and new_rows == n and len(killed) == kills})


def tunnels_both() -> dict:
    s = testcopy.status()
    pids = [slot["pid"] for slot in s.get("slots", {}).values() if slot.get("pid")]
    t0 = time.time()
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    back = None
    while time.time() - t0 < 300:
        if publiccheck.check_once(testcopy.RELAY, EVENT_PUBLIC)["ok"]:
            back = round(time.time() - t0, 1)
            break
        time.sleep(1)
    return record({"scenario": "tunnels-both", "killed": len(pids), "guest_back_s": back,
                   "pass": back is not None and back <= 120})


def disk_full(n: int = 300) -> dict:
    """Own data folder on a 120 MB disk image, import in-process with the guard at 40 MB.
    Stored photos are capped (original_max_side), about 0.5 MB each here, so 300 overfill it."""
    with tempfile.TemporaryDirectory(prefix="snap-disk-") as tmp:
        img = Path(tmp) / "small.dmg"
        subprocess.run(["hdiutil", "create", "-size", "120m", "-fs", "APFS", "-volname", "SnapSmall", str(img)],
                       check=True, capture_output=True)
        mount = Path(tmp) / "mnt"
        mount.mkdir()
        subprocess.run(["hdiutil", "attach", str(img), "-mountpoint", str(mount), "-nobrowse"], check=True,
                       capture_output=True)
        try:
            photos = Path(tmp) / "in"
            make_photos(photos, n, seed=99)
            code = f"""
import json, os, sys
sys.path.insert(0, {str(ROOT)!r})
from app.db import SessionLocal, Event, init_db
from app import importing
init_db()
db = SessionLocal()
ev = Event(name="disk test", status="live", retention_days=365); db.add(ev); db.commit()
r = importing.import_from_folder(db, ev, {str(photos)!r})
print(json.dumps({{"result": r}}))
"""
            env = {**os.environ, "SNAP_DATA_DIR": str(mount / "data"), "SNAP_SKIP_DOTENV": "1",
                   "SNAP_IMPORT_MIN_FREE_GB": "0.04"}
            out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=600)
            line = [ln for ln in out.stdout.splitlines() if ln.startswith("{")]
            result = json.loads(line[-1])["result"] if line else {"stderr": out.stderr[-500:]}
            db = mount / "data" / "snapmatch.db"
            with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as c:
                integrity = c.execute("pragma integrity_check").fetchone()[0]
                rows = c.execute("select count(*) from photos").fetchone()[0]
                keys = [r[0] for r in c.execute("select storage_key from photos")]
            missing = sum(1 for k in keys if not any((mount / "data" / "photos").glob(f"*/{k}/original.jpg")))
            tmp_left = len(list((mount / "data").rglob(".*.tmp")))
            free_mb = round(os.statvfs(mount).f_bavail * os.statvfs(mount).f_frsize / 2 ** 20, 1)
        finally:
            subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True)
    stopped = result.get("error") == "disk_full"
    return record({"scenario": "disk-full", "photos_offered": n, "rows": rows, "import_error": result.get("error"),
                   "saved": result.get("saved"), "rows_without_file": missing, "tmp_files_left": tmp_left,
                   "integrity": integrity, "free_mb_at_end": free_mb,
                   "pass": stopped and integrity == "ok" and missing == 0 and tmp_left == 0})


SCENARIOS = {"import-kill": import_kill, "worker-kill": worker_kill, "tunnels-both": tunnels_both,
             "disk-full": disk_full}


def main(argv: list[str]) -> None:
    names = list(SCENARIOS) if not argv or argv[0] == "all" else argv
    if any(n != "disk-full" for n in names):
        guard()
    for name in names:
        SCENARIOS[name]()


if __name__ == "__main__":
    main(sys.argv[1:])
