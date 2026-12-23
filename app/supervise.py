"""Keep one SnapMatch process running: launchd starts this, this starts the real process.

    python -m app.supervise --name app [--health URL] -- python -m app.run

What launchd alone does not do (added 24 Dec 2026 for the wedding):
- one copy only: an flock on <data_dir>/run/<name>.lock. The kernel drops it when this
  process dies, however it dies, so a crash never blocks the next start.
- growing delays between restarts (2 s doubling to 5 min) while the child keeps dying
  within 30 s of starting, so a broken build cannot restart in a tight loop.
- a hung child (process alive, --health URL not answering for HANG_SECONDS) is killed
  and restarted.
- logs go to ~/Library/Logs/SnapMatch/<name>.log, rotated at 10 MB, 5 old files kept,
  so they cannot fill the disk.
- <data_dir>/run/<name>.json says what is happening, for the dashboard and status command.

SIGTERM (launchctl bootout / stop command) stops the child cleanly and exits 0.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import resource
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from logging.handlers import RotatingFileHandler
from pathlib import Path

BACKOFF_START = 2.0
BACKOFF_MAX = 300.0
# A child that ran this long was not crash looping: the next restart is quick again.
# (Was 600 s: measured 24 Dec, five kills 40 s apart gave 5, 10, 20... s waits, and
# guests waited longer every time.)
HEALTHY_RUN_RESETS_BACKOFF = 30.0
HEALTH_INTERVAL = 10.0
HANG_SECONDS = 90.0
STARTUP_GRACE = 120.0  # migrations, model loading
LOG_BYTES = 10 * 1024 * 1024
LOG_BACKUPS = 5


def data_dir() -> Path:
    # Same default as app.config, without importing the app (this must start even if
    # the app itself is broken).
    env = os.environ.get("SNAP_DATA_DIR")
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "SnapMatch"


def run_dir() -> Path:
    d = data_dir() / "run"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_path(name: str) -> Path:
    """<name>.supervisor.json. Not <name>.json: the tunnels process writes run/tunnels.json
    itself, and the two overwrote each other (found 24 Dec 2026)."""
    return run_dir() / f"{name}.supervisor.json"


def log_dir() -> Path:
    d = Path(os.environ.get("SNAP_LOG_DIR", str(Path.home() / "Library" / "Logs" / "SnapMatch")))
    d.mkdir(parents=True, exist_ok=True)
    return d


class Lock:
    def __init__(self, name: str) -> None:
        self.path = run_dir() / f"{name}.lock"
        self.fh = None

    def acquire(self) -> bool:
        self.fh = open(self.path, "a+")
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fh.close()
            self.fh = None
            return False
        self.fh.seek(0)
        self.fh.truncate()
        self.fh.write(str(os.getpid()))
        self.fh.flush()
        return True


def is_locked(name: str) -> bool:
    """True while some supervisor holds <name>.lock (used by status and tests)."""
    path = run_dir() / f"{name}.lock"
    if not path.exists():
        return False
    with open(path, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
        return False


def next_backoff(current: float, ran_for: float) -> float:
    if ran_for >= HEALTHY_RUN_RESETS_BACKOFF:
        return BACKOFF_START
    return min(BACKOFF_MAX, max(BACKOFF_START, current * 2))


def health_ok(url: str, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


class Supervisor:
    def __init__(self, name: str, cmd: list[str], health: str | None) -> None:
        self.name = name
        self.cmd = cmd
        self.health = health
        self.stopping = threading.Event()
        self.child: subprocess.Popen | None = None
        self.restarts = 0
        self.last_exit: str | None = None
        self.started_at = time.time()
        handler = RotatingFileHandler(log_dir() / f"{name}.log", maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS)
        self.log_handler = handler
        self._log_lock = threading.Lock()

    # -- logging ------------------------------------------------------------------
    def log(self, line: str) -> None:
        import logging
        rec = logging.LogRecord(self.name, logging.INFO, "", 0, line, None, None)
        with self._log_lock:
            self.log_handler.emit(rec)

    def note(self, msg: str) -> None:
        self.log(time.strftime("%Y-%m-%d %H:%M:%S ") + f"[supervise] {msg}")

    def write_state(self, state: str, **extra) -> None:
        data = {"name": self.name, "state": state, "supervisor_pid": os.getpid(),
                "child_pid": self.child.pid if self.child and self.child.poll() is None else None,
                "restarts": self.restarts, "last_exit": self.last_exit,
                "supervisor_started": self.started_at, "updated": time.time(), **extra}
        path = state_path(self.name)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)

    # -- child --------------------------------------------------------------------
    def _pump(self, child: subprocess.Popen) -> None:
        for raw in child.stdout:  # type: ignore[union-attr]
            self.log(raw.rstrip("\n"))

    def _stop_child(self) -> None:
        c = self.child
        if not c or c.poll() is not None:
            return
        try:
            os.killpg(c.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            c.wait(20)
        except subprocess.TimeoutExpired:
            self.note("child did not stop in 20 s, killing it")
            try:
                os.killpg(c.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            c.wait(5)

    def run_once(self) -> float:
        """Start the child and watch it; returns how long it ran."""
        start = time.time()
        self.child = subprocess.Popen(
            self.cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
            start_new_session=True, env=os.environ.copy())
        pump = threading.Thread(target=self._pump, args=(self.child,), daemon=True)
        pump.start()
        self.note(f"started pid {self.child.pid}: {' '.join(self.cmd)}")
        self.write_state("running", child_started=start)
        last_ok = time.time()
        while not self.stopping.is_set():
            if self.child.poll() is not None:
                break
            if self.health:
                if health_ok(self.health):
                    last_ok = time.time()
                    self.write_state("running", child_started=start, last_health_ok=last_ok)
                elif time.time() - start > STARTUP_GRACE and time.time() - last_ok > HANG_SECONDS:
                    self.note(f"no answer from {self.health} for {HANG_SECONDS:.0f} s: restarting it")
                    self.last_exit = "hung"
                    self._stop_child()
                    break
            self.stopping.wait(HEALTH_INTERVAL)
        if self.stopping.is_set():
            self._stop_child()
        code = self.child.wait()
        pump.join(timeout=2)
        if self.last_exit != "hung":
            self.last_exit = f"exit code {code}"
        self.note(f"child ended ({self.last_exit}) after {time.time() - start:.0f} s")
        return time.time() - start

    def kill_leftover_child(self) -> None:
        """A supervisor killed with SIGKILL leaves its child running (own session) and
        holding the ports. The lock is ours now, so any child the last one recorded is
        an orphan: stop it before starting a new one."""
        path = state_path(self.name)
        try:
            pid = int(json.loads(path.read_text()).get("child_pid") or 0)
        except (OSError, ValueError):
            return
        if pid <= 1:
            return
        try:
            out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True,
                                 text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return
        if not out.strip() or self.cmd[-1] not in out:
            return  # gone, or the pid now belongs to something else
        self.note(f"stopping leftover child pid {pid} from an earlier supervisor")
        for sig, wait in ((signal.SIGTERM, 20), (signal.SIGKILL, 5)):
            try:
                os.killpg(pid, sig)
            except ProcessLookupError:
                return
            except PermissionError:
                return
            deadline = time.time() + wait
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return
                time.sleep(0.2)

    def loop(self) -> int:
        self.kill_leftover_child()
        backoff = BACKOFF_START
        while not self.stopping.is_set():
            ran = self.run_once()
            if self.stopping.is_set():
                break
            self.restarts += 1
            backoff = BACKOFF_START if self.restarts == 1 else next_backoff(backoff, ran)
            if ran >= HEALTHY_RUN_RESETS_BACKOFF:
                backoff = BACKOFF_START
            self.write_state("waiting", restart_in=backoff)
            self.note(f"restarting in {backoff:.0f} s (restart {self.restarts})")
            self.stopping.wait(backoff)
            self.last_exit = None
        self.write_state("stopped")
        self.note("stopped")
        return 0


WANT_OPEN_FILES = 8192


def raise_open_files_limit(want: int = WANT_OPEN_FILES) -> int:
    """launchd starts jobs with a soft limit of 256 open files. Every guest connection,
    photo being sent and database file counts, so a crowd of phones would hit it
    ("Too many open files"). Children inherit what is set here."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = want if hard == resource.RLIM_INFINITY else min(want, hard)
    if soft < target:
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))
        except (ValueError, OSError):
            return soft
        return target
    return soft


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" not in argv:
        print("usage: python -m app.supervise --name NAME [--health URL] -- COMMAND...", file=sys.stderr)
        return 2
    split = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--health")
    args = ap.parse_args(argv[:split])
    cmd = argv[split + 1:]
    lock = Lock(args.name)
    if not lock.acquire():
        print(f"another {args.name} supervisor is already running; not starting a second copy",
              file=sys.stderr)
        # Exit 0 so launchd's KeepAlive (SuccessfulExit=false) does not keep retrying.
        return 0
    sup = Supervisor(args.name, cmd, args.health)
    sup.note(f"open files limit: {raise_open_files_limit()}")

    def _term(signum, frame):  # noqa: ANN001, ARG001
        sup.note(f"signal {signum}: stopping")
        sup.stopping.set()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)
    return sup.loop()


if __name__ == "__main__":
    sys.exit(main())
