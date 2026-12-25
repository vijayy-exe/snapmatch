"""Install, remove or show SnapMatch's launchd jobs (macOS), for the live copy.

    python scripts/live/launchd.py install [JOB...]    write plists and start them
    python scripts/live/launchd.py uninstall [JOB...]  stop them and remove the plists
    python scripts/live/launchd.py status
    python scripts/live/launchd.py print JOB           show the plist, start nothing

Jobs run from the live copy (~/SnapMatchLive/current, see deploy.sh), never from
~/Documents: macOS can deny launchd jobs access to Documents, Desktop and Downloads.
launchd loads no shell profile, so every path is absolute and the environment is set here.
Each job runs app.supervise, which keeps one copy, restarts with growing delays and
rotates the logs in ~/Library/Logs/SnapMatch/.
"""
from __future__ import annotations

import os
import plistlib
import subprocess
import time
import sys
from pathlib import Path

HOME = Path.home()
LIVE = Path(os.environ.get("SNAP_LIVE_DIR", HOME / "SnapMatchLive" / "current"))
AGENTS = HOME / "Library" / "LaunchAgents"
LOGS = HOME / "Library" / "Logs" / "SnapMatch"
DATA = Path(os.environ.get("SNAP_DATA_DIR", HOME / "Library" / "Application Support" / "SnapMatch"))
PY = str(LIVE / ".venv" / "bin" / "python")


def setting(name: str, default: str) -> str:
    """A setting the way the live app itself sees it: the environment, then the live .env."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in (LIVE / ".env").read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return value.strip().strip("\"'")
    except OSError:
        pass
    return default


GUEST_PORT = setting("SNAP_GUEST_PORT", "8000")
ADMIN_PORT = setting("SNAP_ADMIN_PORT", "8001")

PREFIX = "com.snapmatch."


def jobs() -> dict[str, list[str]]:
    sup = [PY, "-m", "app.supervise"]
    return {
        "app": sup + ["--name", "app", "--health", f"http://127.0.0.1:{GUEST_PORT}/healthz",
                      "--", PY, "-m", "app.run"],
        "tunnels": sup + ["--name", "tunnels", "--", PY, "-m", "app.tunnels"],
        # A verified backup every 6 hours (status.sh wants one under 24 hours old). Runs at the
        # next wake if the Mac was asleep. Safe while the app runs: sqlite's backup API.
        "backup": [PY, str(LIVE / "scripts" / "live" / "snapmatch.py"), "backup"],
    }


BACKUP_TIMES = [{"Hour": h, "Minute": 30} for h in (3, 9, 15, 21)]


def plist_for(name: str, args: list[str]) -> dict:
    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": str(HOME),
        "LANG": "en_US.UTF-8",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "SNAP_DATA_DIR": str(DATA),
        "SNAP_LOG_DIR": str(LOGS),
        "SNAP_OPEN_BROWSER": "0",
        # The app must keep its port: the tunnels point at it and do not follow a change.
        "SNAP_STRICT_PORTS": "1",
    }
    if name == "app":
        # Tunnels run in their own job, so an app restart keeps the same public address.
        env["SNAP_START_TUNNEL"] = os.environ.get("SNAP_APP_START_TUNNEL", "0")
        if env["SNAP_START_TUNNEL"] == "0":
            env["SNAP_EXTERNAL_TUNNELS"] = "1"
    if name == "backup":
        return {
            "Label": PREFIX + name,
            "ProgramArguments": args,
            "WorkingDirectory": str(LIVE),
            "EnvironmentVariables": env,
            "RunAtLoad": False,
            "StartCalendarInterval": BACKUP_TIMES,
            "ProcessType": "Background",
            "StandardOutPath": str(LOGS / "backup.log"),
            "StandardErrorPath": str(LOGS / "backup.log"),
        }
    return {
        "Label": PREFIX + name,
        "ProgramArguments": args,
        "WorkingDirectory": str(LIVE),
        "EnvironmentVariables": env,
        "RunAtLoad": True,
        # Restart only if the supervisor itself dies; it exits 0 on a deliberate stop.
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10,
        "ProcessType": "Interactive",
        # Only the supervisor's own last words land here; the app log is rotated by it.
        "StandardOutPath": str(LOGS / f"launchd-{name}.log"),
        "StandardErrorPath": str(LOGS / f"launchd-{name}.log"),
    }


def _uid() -> str:
    return str(os.getuid())


def _launchctl(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=check)


def install(names: list[str]) -> None:
    if not Path(PY).exists():
        sys.exit(f"{PY} not found: run scripts/live/deploy.sh first")
    AGENTS.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    for name in names:
        label = PREFIX + name
        path = AGENTS / f"{label}.plist"
        with open(path, "wb") as fh:
            plistlib.dump(plist_for(name, jobs()[name]), fh)
        _launchctl("bootout", f"gui/{_uid()}/{label}")
        # bootout returns before the old job has finished stopping; bootstrapping then
        # fails with "5: Input/output error" (seen 24 Dec 2026, it left the app down).
        # Wait for the old one to be gone, then retry a few times.
        _wait_gone(label)
        for attempt in range(5):
            r = _launchctl("bootstrap", f"gui/{_uid()}", str(path))
            if r.returncode == 0:
                break
            time.sleep(2 + 2 * attempt)
        print(f"{label}: {'started' if r.returncode == 0 else 'FAILED ' + r.stderr.strip()}")


def _wait_gone(label: str, seconds: float = 30) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if _launchctl("print", f"gui/{_uid()}/{label}").returncode != 0:
            return
        time.sleep(0.5)


def uninstall(names: list[str]) -> None:
    for name in names:
        label = PREFIX + name
        _launchctl("bootout", f"gui/{_uid()}/{label}")
        (AGENTS / f"{label}.plist").unlink(missing_ok=True)
        print(f"{label}: stopped and removed")


def status() -> None:
    for name in jobs():
        label = PREFIX + name
        r = _launchctl("print", f"gui/{_uid()}/{label}")
        if r.returncode != 0:
            print(f"{label}: not loaded")
            continue
        fields = {}
        for line in r.stdout.splitlines():
            line = line.strip()
            for key in ("state = ", "pid = ", "last exit code = ", "runs = "):
                if line.startswith(key):
                    fields.setdefault(key.split(" =")[0], line.split("= ", 1)[1])
        print(f"{label}: " + ", ".join(f"{k} {v}" for k, v in fields.items()))


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    cmd, names = argv[0], argv[1:] or list(jobs())
    unknown = set(names) - set(jobs())
    if unknown and cmd != "print":
        sys.exit(f"unknown job(s): {', '.join(sorted(unknown))}")
    if cmd == "install":
        install(names)
    elif cmd == "uninstall":
        uninstall(names)
    elif cmd == "status":
        status()
    elif cmd == "print":
        sys.stdout.write(plistlib.dumps(plist_for(names[0], jobs()[names[0]])).decode())
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
