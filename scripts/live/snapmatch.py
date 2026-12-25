"""One command for the event: start everything, check everything, say pass or fail.

    scripts/live/start.sh      start (safe to run twice: never a second copy), then check
    scripts/live/status.sh     check only
    scripts/live/stop.sh       stop the app and the tunnels
    scripts/live/backup.sh     back up the database and photos now

Each check prints PASS or FAIL and, on FAIL, what to do. Exit code 0 only if all pass.
Runs the live copy in ~/SnapMatchLive/current (deploy.sh puts code there). Prints no
secret, token or admin address beyond 127.0.0.1.
"""
from __future__ import annotations

from contextlib import closing

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import launchd  # noqa: E402

HOME = Path.home()
LIVE = launchd.LIVE
DATA = launchd.DATA
DB = DATA / "snapmatch.db"
BACKUPS = Path(os.environ.get("SNAP_BACKUP_DIR", HOME / "SnapMatchBackups"))
RELAY = os.environ.get("SNAP_RELAY_URL", "https://snapmatch-relay.vijay-snapmatch.workers.dev")
GUEST = f"http://127.0.0.1:{launchd.GUEST_PORT}"
ADMIN = f"http://127.0.0.1:{launchd.ADMIN_PORT}"
BACKUP_MAX_AGE_H = 24
MIN_FREE_GB = 10          # below this: not ready (imports stop at 5 GB)
COMFORT_FREE_GB = 20      # below this: a warning, guests are not affected yet

results: list[tuple[bool, str, str]] = []


def check(ok: bool, what: str, fix: str = "") -> bool:
    results.append((ok, what, fix))
    print(f"{'PASS' if ok else 'FAIL'}  {what}" + ("" if ok or not fix else f"\n      -> {fix}"), flush=True)
    return ok


def warn(what: str, fix: str) -> None:
    """Worth fixing soon, but guests can still scan: does not make the check fail."""
    print(f"WARN  {what}\n      -> {fix}", flush=True)


def get(url: str, timeout: float = 5) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:  # noqa: BLE001
        return 0, b""


def ro_db() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=5)


# ---------- backup ----------
def latest_backup() -> Path | None:
    if not BACKUPS.exists():
        return None
    done = sorted(p for p in BACKUPS.iterdir() if (p / "VERIFIED").exists())
    return done[-1] if done else None


def backup() -> bool:
    """Database through SQLite's online backup (safe while the app runs), photos mirrored
    with rsync into one folder that is never pruned. Verified before it counts."""
    need = sum(f.stat().st_size for f in (DATA / "photos").rglob("*") if f.is_file()) if (DATA / "photos").exists() else 0
    free = shutil.disk_usage(HOME).free
    mirror = BACKUPS / "photos-mirror"
    have = sum(f.stat().st_size for f in mirror.rglob("*") if f.is_file()) if mirror.exists() else 0
    if free < (need - have) + 2 * 1024 ** 3:
        return check(False, "backup", f"not enough disk: need {(need - have) / 1e9:.1f} GB more plus 2 GB spare")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = BACKUPS / stamp
    dest.mkdir(parents=True)
    src = sqlite3.connect(str(DB), timeout=30)
    out = sqlite3.connect(str(dest / "snapmatch.db"))
    with out:
        src.backup(out)
    src.close()
    ok = out.execute("pragma integrity_check").fetchone()[0] == "ok"
    counts = {}
    with closing(ro_db()) as live:
        for t in ("events", "photos", "faces", "guests", "matches"):
            counts[t] = (live.execute(f"select count(*) from {t}").fetchone()[0],
                         out.execute(f"select count(*) from {t}").fetchone()[0])
    out.close()
    subprocess.run(["rsync", "-a", f"{DATA / 'photos'}/", f"{mirror}/"], check=True)
    live_files = sum(1 for f in (DATA / "photos").rglob("*") if f.is_file())
    mirror_files = sum(1 for f in mirror.rglob("*") if f.is_file())
    # Counts are read just after the copy, so a guest joining in between may add a row or two.
    # The mirror keeps photos the live copy no longer has, so it can only be bigger.
    ok = ok and all(0 <= live - copy <= 5 for live, copy in counts.values()) and mirror_files >= live_files
    (dest / "report.json").write_text(json.dumps({"counts": counts, "live_files": live_files,
                                                  "mirror_files": mirror_files, "integrity": ok}))
    if ok:
        (dest / "VERIFIED").write_text(stamp)
    # Keep the newest 20 database copies (5 MB each); the photo mirror is never pruned.
    for old in sorted(p for p in BACKUPS.iterdir() if p.name[:2] == "20")[:-20]:
        shutil.rmtree(old, ignore_errors=True)
    return check(ok, f"backup made and verified: {dest.name} ({counts['photos'][1]} photos, "
                     f"{counts['guests'][1]} guests, {mirror_files} files in the mirror)",
                 "the backup did not verify: do not change data until this passes")


def check_backup_age() -> bool:
    b = latest_backup()
    if not b:
        return check(False, "a verified backup exists", "run scripts/live/backup.sh")
    age = (time.time() - (b / "VERIFIED").stat().st_mtime) / 3600
    return check(age < BACKUP_MAX_AGE_H, f"latest verified backup is {age:.1f} hours old ({b.name})",
                 "run scripts/live/backup.sh")


# ---------- checks ----------
def check_expiry() -> bool:
    py = str(LIVE / ".venv" / "bin" / "python")
    r = subprocess.run([py, "-m", "app.tools.purge"], cwd=LIVE, capture_output=True, text=True,
                       env=dict(os.environ, SNAP_DATA_DIR=str(DATA), SNAP_START_WORKER="0"))
    lines = [l for l in r.stdout.splitlines() if l.startswith("event ")]
    expired = [l for l in lines if "EXPIRED" in l]
    soon = [l for l in lines if "days left" in l and float(l.split(" days left")[0].rsplit(" ", 1)[-1]) < 40]
    auto = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/com.snapmatch.app"],
                          capture_output=True, text=True).stdout
    check("SNAP_AUTO_PURGE => 1" not in auto, "automatic deletion of events is off",
          "remove SNAP_AUTO_PURGE from the launchd job")
    for l in expired + soon:
        print(f"      note: {l}")
    return check(r.returncode == 0, f"expiry dates read: {len(lines)} events, {len(expired)} past their "
                 f"keep-until date (nothing is deleted by itself)", "run python -m app.tools.purge to see why")


def check_processes() -> bool:
    ok = True
    for name in ("app", "tunnels"):
        out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/com.snapmatch.{name}"],
                             capture_output=True, text=True).stdout
        running = "state = running" in out
        ok &= check(running, f"{name} job is running under launchd", "run scripts/live/start.sh")
    loaded = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/com.snapmatch.backup"],
                            capture_output=True, text=True).returncode == 0
    ok &= check(loaded, "automatic backup every 6 hours is set up", "run scripts/live/start.sh")
    st, body = get(GUEST + "/healthz")
    fix = "wait a minute (it restarts by itself), then see ~/Library/Logs/SnapMatch/app.log"
    if st and st != 200:
        fix = (f"another program is using port {launchd.GUEST_PORT}. Close it, or set another "
               "SNAP_GUEST_PORT in .env and run scripts/live/deploy.sh and start.sh")
    ok &= check(st == 200, f"guest app answers on 127.0.0.1:{launchd.GUEST_PORT}", fix)
    st, _ = get(ADMIN + "/dashboard")
    ok &= check(st in (200, 303), f"organiser dashboard answers on 127.0.0.1:{launchd.ADMIN_PORT}", "see app.log")
    return ok


def tunnels_status() -> dict:
    try:
        return json.loads((DATA / "run" / "tunnels.json").read_text())
    except (OSError, ValueError):
        return {}


def check_tunnels() -> bool:
    s = tunnels_status()
    fresh = s and time.time() - s.get("updated", 0) < 30
    check(bool(fresh), "tunnel checker reported in the last 30 s", "run scripts/live/start.sh")
    check(s.get("internet", False), "this laptop is on the internet",
          "connect to Wi-Fi or a phone hotspot; guests can use the Wi-Fi QR meanwhile")
    main_ok = s.get("state") == "online" and time.time() - (s.get("last_public_ok") or 0) < 30
    check(main_ok, "main internet address answers through public DNS and Cloudflare",
          s.get("words") or "wait 2 minutes after a start; if it stays red, restart the tunnels job")
    check(bool(s.get("spare")), "a spare internet address is ready",
          "not urgent: a new spare takes about a minute after a start or a switch")
    check(bool(s.get("relay_last_ok")) and not s.get("relay_last_error"), "the relay knows the laptop's address",
          s.get("relay_last_error") or "check the internet connection")
    return main_ok


def check_public_qr() -> bool:
    from app.publiccheck import check_once  # live copy's own code
    with closing(ro_db()) as db:
        events = db.execute("select public_id, name from events where status = 'live'").fetchall()
    ok = True
    for public_id, name in events:
        r = check_once(RELAY, public_id)
        ok &= check(r["ok"], f"public QR for '{name}' opens the real guest page"
                    + (f" ({r.get('total_ms')} ms)" if r["ok"] else ""), r.get("reason", ""))
    if not events:
        check(False, "at least one event is live", "set the event to Live in the dashboard")
    return ok


def check_admin_blocked() -> bool:
    """Every organiser path must be missing (404) on both public addresses."""
    from app.publiccheck import _dns_cache, get as pget, healthz_public
    s = tunnels_status()
    ok = True
    for url in filter(None, [s.get("main_url"), s.get("spare_url")]):
        healthz_public(url)
        ip = _dns_cache.get(url.removeprefix("https://"), (0, None))[1]
        for path in ("/dashboard", "/dashboard/settings", "/setup", "/login", "/dashboard/events/1",
                     "//dashboard", "/%64ashboard"):
            try:
                status = pget(url + path, ip)[0]
            except Exception:  # noqa: BLE001
                status = 0
            if status in (200, 301, 302, 303, 307, 308):
                ok = check(False, f"organiser page {path} answers {status} from the internet",
                           "STOP: stop SnapMatch (scripts/live/stop.sh) and tell Vijay")
    return check(ok, "organiser pages are not reachable through either internet address")


def check_machine() -> None:
    du = shutil.disk_usage(DATA)
    free = du.free / 1024 ** 3
    if check(free >= MIN_FREE_GB, f"{free:.0f} GB free on the disk",
             f"free up space to at least {COMFORT_FREE_GB} GB now (imports stop at 5 GB)") \
            and free < COMFORT_FREE_GB:
        # Measured 24 Dec 2026: 923 photos take 3.9 GB here (about 4.3 MB each with their
        # smaller copies), and the backup mirror keeps a second copy of each.
        warn(f"only {free:.0f} GB free: about {int(free * 1024 / 4.3 / 2):,} more photos fit "
             "with their backup copy",
             f"free up space before a big event: 3,000 photos need about 26 GB with backups")
    batt = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    check("AC Power" in batt, "laptop is on the charger", "plug in the charger: on battery the Mac can sleep")
    pm = subprocess.run(["pmset", "-g"], capture_output=True, text=True).stdout
    check("caffeinate" in pm or "sleep                0" in pm, "sleep is held off while SnapMatch runs",
          "start SnapMatch; keep the lid OPEN (closing it sleeps the Mac whatever is running)")


def start() -> None:
    if not latest_backup() or (time.time() - (latest_backup() / "VERIFIED").stat().st_mtime) / 3600 >= BACKUP_MAX_AGE_H:
        print("Making a backup first (needed before starting)...")
        if not backup():
            print("\nNot started: the backup failed.")
            sys.exit(1)
    loaded = []
    for name in ("app", "tunnels"):
        out = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/com.snapmatch.{name}"],
                             capture_output=True, text=True).stdout
        if "state = running" in out:
            loaded.append(name)
    missing = [n for n in ("app", "tunnels") if n not in loaded]
    if missing:
        launchd.install(missing)
    else:
        print("Already running: not starting a second copy.")
    if subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/com.snapmatch.backup"],
                      capture_output=True).returncode != 0:
        launchd.install(["backup"])
    print("Waiting for the app and the internet address (up to 3 minutes)...")
    deadline = time.time() + 180
    while time.time() < deadline:
        s = tunnels_status()
        if get(GUEST + "/healthz")[0] == 200 and s.get("state") == "online" and s.get("relay_last_ok"):
            break
        time.sleep(3)


def status() -> int:
    sys.path.insert(0, str(LIVE))
    os.environ.setdefault("SNAP_DATA_DIR", str(DATA))
    os.environ.setdefault("SNAP_SKIP_DOTENV", "1")
    print(f"SnapMatch check, {datetime.now():%d %b %Y %H:%M:%S}\n")
    check_backup_age()
    check_expiry()
    check_processes()
    check_tunnels()
    check_public_qr()
    check_admin_blocked()
    check_machine()
    fails = [r for r in results if not r[0]]
    print()
    if fails:
        print(f"NOT READY: {len(fails)} check(s) failed (see -> lines above).")
        return 1
    print("READY TO SCAN: every check passed.")
    return 0


def stop() -> None:
    launchd.uninstall(["tunnels", "app"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        start()
        sys.exit(status())
    if cmd == "stop":
        stop()
    elif cmd == "backup":
        sys.exit(0 if backup() else 1)
    else:
        sys.exit(status())
