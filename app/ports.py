"""Dynamic port picking (docs/15 one-click-start step 2): "Pick two free
ports (guest, admin)".

The configured `SNAP_GUEST_PORT`/`SNAP_ADMIN_PORT` (`app/config.py`, default
8000/8001) are a *preferred* starting point, not a guarantee -- a previous
SnapMatch instance that didn't shut down cleanly, an unrelated app, or (in
dev, running two checkouts) a second SnapMatch can already hold one of them.

Every real consumer of these two settings -- the LAN QR (`app/network.py`),
the relay registration target and tunnel `--url` (`app/tunnel.py`), the
boot page and both uvicorn servers (`app/launcher.py`, `app/run.py`) -- reads
`settings.guest_port`/`settings.admin_port` at call time rather than caching
its own copy, so overwriting those two attributes once, right at startup
before any of that runs, is enough: no signed URL, QR code, or relay call is
ever generated against a stale port.
"""
from __future__ import annotations

import os
import socket


class PortBusy(RuntimeError):
    pass


def is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError:
            return False
        return True


def pick_port(host: str, preferred: int, avoid: int | None = None) -> int:
    """Return `preferred` if it's free and not `avoid`; otherwise ask the OS
    for any free port on `host` (binding to port 0), retrying once if that
    happens to land on `avoid` -- astronomically unlikely, but cheap to rule
    out rather than risk the guest and admin server fighting over one port."""
    if preferred != avoid and is_free(host, preferred):
        return preferred
    if os.environ.get("SNAP_STRICT_PORTS") == "1":
        # Live install (launchd): the tunnels and the relay point at this exact port, so
        # moving to another one would leave every guest on an error page. Fail loudly and
        # let the supervisor retry once the old copy has let go of the port.
        raise PortBusy(f"port {preferred} on {host} is in use; not moving to another port")
    for _ in range(5):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((host, 0))
            port = s.getsockname()[1]
        if port != avoid:
            return port
    raise RuntimeError("could not find a free port distinct from the one already picked")
