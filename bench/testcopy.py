"""A separate test copy of SnapMatch on this Mac, for failure and restart experiments.

    python bench/testcopy.py up       # local relay + test app + test tunnels, in the background
    python bench/testcopy.py down
    python bench/testcopy.py env      # print the environment (for running other tools)
    SNAP_TEST_EDGE=<staging url> python bench/testcopy.py up   # edge path instead (docs/20-edge.md):
                                      # no relay, no tunnels; the test app connects out to staging

Never touches the live install: its own data folder (~/SnapMatchTest/data), ports
8100/8101, cloudflared metrics 20251/20252, a LOCAL relay (wrangler dev on 8787, its own
KV state), its own locks and logs. The live relay is never written. The test tunnels are
real quick tunnels (cloudflared must reach Cloudflare), but only the local relay knows
them.
"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST = Path(os.environ.get("SNAP_TEST_ROOT", Path.home() / "SnapMatchTest"))
PY = str(ROOT / ".venv" / "bin" / "python")
RELAY_PORT = 8787
GUEST_PORT = 8100
ADMIN_PORT = 8101
RELAY = f"http://127.0.0.1:{RELAY_PORT}"
EVENT_NAME = "Test copy event"


def env() -> dict:
    e = dict(os.environ)
    e.update({
        "SNAP_SKIP_DOTENV": "1",  # never read the live .env
        "SNAP_DATA_DIR": str(TEST / "data"),
        "SNAP_LOG_DIR": str(TEST / "logs"),
        "SNAP_MODELS_DIR": str(ROOT / "models"),
        "SNAP_SECRET_KEY": "test-copy-secret-not-live",
        "SNAP_GUEST_PORT": str(GUEST_PORT),
        "SNAP_ADMIN_PORT": str(ADMIN_PORT),
        "SNAP_TUNNEL_METRICS_PORT": "20251",
        "SNAP_RELAY_URL": RELAY,
        "SNAP_START_TUNNEL": "0",
        "SNAP_EXTERNAL_TUNNELS": "1",
        "SNAP_STRICT_PORTS": "1",
        "SNAP_START_UPDATE_CHECK": "0",
        "SNAP_OPEN_BROWSER": "0",
        "SNAP_SMTP_HOST": "",
        **({"SNAP_GUEST_PATH": "edge", "SNAP_EDGE_URL": os.environ["SNAP_TEST_EDGE"]}
           if os.environ.get("SNAP_TEST_EDGE") else {}),
        "PYTHONUNBUFFERED": "1",
    })
    return e


def _wait_port(port: int, seconds: float) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return True
        except OSError:
            time.sleep(0.5)
    return False


def _spawn(name: str, cmd: list[str], cwd: Path = ROOT) -> int:
    (TEST / "logs").mkdir(parents=True, exist_ok=True)
    out = open(TEST / "logs" / f"{name}.out", "ab")
    p = subprocess.Popen(cmd, cwd=cwd, env=env(), stdout=out, stderr=subprocess.STDOUT,
                         start_new_session=True)
    (TEST / f"{name}.pid").write_text(str(p.pid))
    return p.pid


def seed() -> str:
    """Organiser and one live test event in the test database; returns its public id."""
    code = f"""
from app.db import init_db, SessionLocal, Organiser, Event
from app import migrate
migrate.ensure_schema()
with SessionLocal() as db:
    if not db.get(Organiser, 1):
        db.add(Organiser(id=1, name="Test organiser"))
    ev = db.query(Event).filter(Event.name == {EVENT_NAME!r}).first()
    if not ev:
        ev = Event(name={EVENT_NAME!r}, event_date="2027-12-31", status="live", retention_days=365)
        db.add(ev)
    db.commit()
    print(ev.public_id)
"""
    out = subprocess.run([PY, "-c", code], cwd=ROOT, env=env(), capture_output=True, text=True, check=True)
    return out.stdout.strip().splitlines()[-1]


def up() -> None:
    TEST.mkdir(parents=True, exist_ok=True)
    public_id = seed()
    edge = bool(os.environ.get("SNAP_TEST_EDGE"))
    if not edge and not _wait_port(RELAY_PORT, 0.5):
        _spawn("relay", [str(ROOT / "relay" / "node_modules" / ".bin" / "wrangler"), "dev", "--ip", "127.0.0.1",
                         "--port", str(RELAY_PORT), "--persist-to", str(TEST / "relay-state")],
               cwd=ROOT / "relay")
        if not _wait_port(RELAY_PORT, 60):
            sys.exit("local relay did not start")
    _spawn("app", [PY, "-m", "app.supervise", "--name", "app", "--health",
                   f"http://127.0.0.1:{GUEST_PORT}/healthz", "--", PY, "-m", "app.run"])
    if not _wait_port(GUEST_PORT, 120):
        sys.exit("test app did not start")
    if not edge:
        _spawn("tunnels", [PY, "-m", "app.supervise", "--name", "tunnels", "--", PY, "-m", "app.tunnels"])
    (TEST / "event_id").write_text(public_id)
    print(json.dumps({"relay": RELAY, "event": public_id, "guest": f"http://127.0.0.1:{GUEST_PORT}"}))


def down() -> None:
    for name in ("tunnels", "app", "relay"):
        f = TEST / f"{name}.pid"
        if not f.exists():
            continue
        pid = int(f.read_text())
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        for _ in range(60):
            try:
                os.kill(pid, 0)
                time.sleep(0.5)
            except ProcessLookupError:
                break
        f.unlink()
        print(f"{name} stopped")


def status() -> dict:
    try:
        return json.loads((TEST / "data" / "run" / "tunnels.json").read_text())
    except (OSError, ValueError):
        return {}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "up":
        up()
    elif cmd == "down":
        down()
    elif cmd == "env":
        for k, v in env().items():
            if k.startswith("SNAP_"):
                print(f"export {k}={v!r}")
    else:
        sys.exit(__doc__)
