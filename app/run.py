"""Starts both listeners (guest, admin), the matching worker, the tunnel and
keep-awake in one process.

    python -m app.run

Prints both URLs. Ctrl+C stops everything (worker, both servers, tunnel).
"""
from __future__ import annotations

import asyncio
import logging
import os

import uvicorn

from . import edge, keepawake, migrate, pool, ports, tunnel, updates
from .admin.app import app as admin_app
from .config import settings
from .guest.app import app as guest_app
from .lanserver import LanListener
from .matching import Worker

log = logging.getLogger("snapmatch.run")


async def _serve() -> None:
    backup = migrate.ensure_schema()
    if backup:
        log.info("database updated; the version from before is saved at %s", backup)

    # docs/15 step 2, "Pick two free ports" -- before anything (tunnel, QR,
    # relay registration) reads settings.guest_port/admin_port. See
    # app/ports.py for why overwriting the settings in place is enough.
    settings.admin_port = ports.pick_port("127.0.0.1", settings.admin_port)
    settings.guest_port = ports.pick_port(settings.guest_host, settings.guest_port, avoid=settings.admin_port)

    worker = Worker() if settings.start_worker else None
    if worker:
        worker.start()

    keepawake.start()

    tunnel_manager = None
    if not settings.start_tunnel and os.environ.get("SNAP_EXTERNAL_TUNNELS") == "1":
        # Live install: app.tunnels runs in its own launchd job; read its status file.
        from .tunnels import ExternalTunnelView
        tunnel.set_active_manager(ExternalTunnelView())
        if settings.relay_url:
            # The tunnels process only reads the database, so the one-time relay handshake
            # (install id and secret) happens here, off the start-up path.
            def _handshake() -> None:
                try:
                    tunnel.get_or_create_install_id()
                except Exception as exc:  # noqa: BLE001
                    log.warning("relay handshake failed: %s", exc)
            import threading
            threading.Thread(target=_handshake, name="relay-handshake", daemon=True).start()
    if settings.start_tunnel:
        tunnel_manager = tunnel.TunnelManager()
        tunnel.set_active_manager(tunnel_manager)
        tunnel_manager.start()

    update_checker = updates.UpdateChecker() if settings.start_update_check else None
    if update_checker:
        update_checker.start()

    # docs/20-edge.md: with SNAP_GUEST_PATH=edge guests reach the always-on edge, and this
    # laptop connects out to it. The tunnel path above can still run beside it as a backup.
    edge_link = edge.start()

    guest_config = uvicorn.Config(guest_app, host=settings.guest_host, port=settings.guest_port, log_level="info")
    admin_config = uvicorn.Config(admin_app, host="127.0.0.1", port=settings.admin_port, log_level="info")
    guest_server = uvicorn.Server(guest_config)
    admin_server = uvicorn.Server(admin_config)

    print(f"Guest app:  http://{settings.guest_host}:{settings.guest_port}")
    print(f"Admin app:  http://127.0.0.1:{settings.admin_port}")
    if tunnel_manager:
        print("Tunnel:     starting... (watch the admin dashboard header for status)")
    if edge_link:
        print(f"Edge:       {settings.edge_url}")

    lan_task = asyncio.create_task(LanListener(guest_app).run())
    try:
        await asyncio.gather(guest_server.serve(), admin_server.serve())
    finally:
        lan_task.cancel()
        await asyncio.gather(lan_task, return_exceptions=True)
        if worker:
            worker.stop()
        if tunnel_manager:
            tunnel_manager.stop()
            tunnel.set_active_manager(None)
        if update_checker:
            update_checker.stop()
        if edge_link:
            edge_link.stop()
        keepawake.stop()
        pool.shutdown()


def run() -> None:
    # Configure logging here as well as in launcher.py. Until 2026-12-18 only the
    # *packaged* launcher called basicConfig, so running from source -- which is how the
    # wedding itself runs (docs/18 Phase 1: "Runs from source on Vijay's Mac") -- left the
    # root logger with no handlers and silently discarded every log.info in the app.
    #
    # That is not a cosmetic gap. `api_selfie` logs the exact reason it rejected a selfie
    # ("no_face", "too_small", "blurry"), and with no handler that line went nowhere: a guest
    # saw "We could not see a face", and there was no way for the organiser to find out which
    # check actually fired. On the night, that is the difference between fixing the lighting
    # in a minute and not knowing what is wrong at all.
    #
    # force=False so an embedding caller (the launcher, a test) that already configured
    # logging keeps its own setup.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(_serve())


if __name__ == "__main__":
    run()
