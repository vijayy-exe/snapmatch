"""app.supervise: one copy, restart with growing delays, restart a hung child, rotate logs."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import supervise

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def sup_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SNAP_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(supervise, "BACKOFF_START", 0.2)
    monkeypatch.setattr(supervise, "BACKOFF_MAX", 1.0)
    monkeypatch.setattr(supervise, "HEALTH_INTERVAL", 0.1)
    return tmp_path


def test_backoff_grows_and_resets_after_a_long_run():
    assert supervise.next_backoff(5, 1) == 10
    assert supervise.next_backoff(200, 1) == supervise.BACKOFF_MAX
    assert supervise.next_backoff(200, supervise.HEALTHY_RUN_RESETS_BACKOFF) == supervise.BACKOFF_START


def test_only_one_supervisor_per_name(sup_env):
    first = supervise.Lock("app")
    assert first.acquire()
    assert supervise.is_locked("app")
    # A second process cannot take it, and exits 0 without starting anything.
    out = subprocess.run([sys.executable, "-m", "app.supervise", "--name", "app", "--",
                          sys.executable, "-c", "open('started','w')"],
                         cwd=sup_env, env=dict(os.environ, PYTHONPATH=str(ROOT)),
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0
    assert "already running" in out.stderr
    assert not (sup_env / "started").exists()


def test_lock_is_released_when_the_holder_is_killed(sup_env):
    holder = subprocess.Popen([sys.executable, "-c",
                               "from app import supervise; l=supervise.Lock('x'); l.acquire(); "
                               "print('held', flush=True); import time; time.sleep(60)"],
                              env=dict(os.environ, PYTHONPATH=str(ROOT)), stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "held"
    assert supervise.is_locked("x")
    holder.kill()
    holder.wait()
    assert not supervise.is_locked("x")
    assert supervise.Lock("x").acquire()


def test_crashing_child_is_restarted_with_growing_delays(sup_env):
    counter = sup_env / "count"
    cmd = [sys.executable, "-c",
           f"p={str(counter)!r}; import os; n=int(open(p).read()) if os.path.exists(p) else 0; "
           f"open(p,'w').write(str(n+1)); raise SystemExit(3)"]
    sup = supervise.Supervisor("crashy", cmd, None)
    t = threading.Thread(target=sup.loop, daemon=True)
    t.start()
    time.sleep(3.0)
    sup.stopping.set()
    t.join(10)
    runs = int(counter.read_text())
    # 0.2 + 0.4 + 0.8 + 1.0 + 1.0 ... -> about 4-5 runs in 3 s, never a tight loop
    assert 3 <= runs <= 7, runs
    assert "exit code 3" in (sup_env / "logs" / "crashy.log").read_text()


def test_hung_child_is_restarted(sup_env, monkeypatch):
    monkeypatch.setattr(supervise, "STARTUP_GRACE", 0.3)
    monkeypatch.setattr(supervise, "HANG_SECONDS", 0.5)
    counter = sup_env / "count"
    cmd = [sys.executable, "-c",
           f"p={str(counter)!r}; import os,time; n=int(open(p).read()) if os.path.exists(p) else 0; "
           f"open(p,'w').write(str(n+1)); time.sleep(60)"]
    sup = supervise.Supervisor("hung", cmd, "http://127.0.0.1:9/never")
    t = threading.Thread(target=sup.loop, daemon=True)
    t.start()
    time.sleep(3.0)
    sup.stopping.set()
    t.join(30)
    assert int(counter.read_text()) >= 2
    assert "restarting it" in (sup_env / "logs" / "hung.log").read_text()


def test_leftover_child_from_a_killed_supervisor_is_stopped(sup_env):
    marker = "snapmatch-test-leftover-child"
    orphan = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", marker],
                              start_new_session=True)
    sup = supervise.Supervisor("orph", [sys.executable, "-c", "import time; time.sleep(60)", marker], None)
    import json
    supervise.state_path("orph").write_text(json.dumps({"child_pid": orphan.pid}))
    sup.kill_leftover_child()
    assert orphan.wait(10) is not None


def test_log_rotates_at_the_size_cap(sup_env, monkeypatch):
    monkeypatch.setattr(supervise, "LOG_BYTES", 2000)
    sup = supervise.Supervisor("rot", ["true"], None)
    for i in range(500):
        sup.log("x" * 50)
    files = sorted((sup_env / "logs").glob("rot.log*"))
    assert len(files) == supervise.LOG_BACKUPS + 1
    assert all(f.stat().st_size <= 2100 for f in files)


def test_open_files_limit_is_raised_for_children():
    import resource
    import subprocess
    import sys

    from app.supervise import raise_open_files_limit

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, hard))  # what launchd gives
        got = raise_open_files_limit(4096)
        assert got >= min(4096, hard if hard != resource.RLIM_INFINITY else 4096)
        child = subprocess.run([sys.executable, "-c", "import resource;print(resource.getrlimit(resource.RLIMIT_NOFILE)[0])"],
                               capture_output=True, text=True).stdout.strip()
        assert int(child) == got
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_supervisor_state_never_overwrites_the_tunnels_status():
    from app import supervise, tunnels
    assert supervise.state_path("tunnels").name != tunnels.STATUS_NAME
    assert supervise.state_path("app").name != tunnels.STATUS_NAME
