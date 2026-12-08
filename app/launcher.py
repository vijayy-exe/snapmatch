"""The packaged app's entry point (docs/15 "One click start"): migrate-with-backup,
warm the face pool, start the tunnel and keep-awake, open the dashboard in the
browser, and register a "Stop SnapMatch" handler the admin app can call.

    python -m app.launcher

Deliberately separate from `app.run` (the source-checkout dev entry point, and what
the live wedding event runs today): `app.run` stays exactly as it is so nothing about
how the live event starts changes as a side effect of building this. A PyInstaller
build's entry point is this module, not `app.run`.

What docs/15's step list asks for and is *not* done here yet, each a separate,
larger piece of work: picking two free ports dynamically (step 2 -- the current
config's fixed guest/admin ports are also baked into QR codes, the relay
registration, and signed-URL generation elsewhere, so changing this needs care
beyond this task); the in-browser "small start page" showing live step progress
(steps 1-6 currently just log to the console, which is enough for a terminal but
not for a packaged app with no terminal visible); the PyInstaller spec file and
GitHub Actions CI builds themselves. All left as follow-ups, not silently dropped.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import webbrowser

import uvicorn

from . import keepawake, lifecycle, migrate, pool, tunnel
from .admin.app import app as admin_app
from .config import settings
from .guest.app import app as guest_app
from .matching import Worker

log = logging.getLogger("snapmatch.launcher")


async def _serve() -> None:
    log.info("step 1/6: backing up and migrating the database")
    backup_path = migrate.migrate_with_backup()
    if backup_path:
        log.info("pre-migration backup: %s", backup_path)

    log.info("step 2/6: warming the face pool")
    pool.warm()

    worker = Worker() if settings.start_worker else None
    if worker:
        worker.start()

    log.info("step 3/6: keeping the laptop awake")
    keepawake.start()

    log.info("step 4/6: starting the tunnel")
    tunnel_manager = None
    if settings.start_tunnel:
        tunnel_manager = tunnel.TunnelManager()
        tunnel.set_active_manager(tunnel_manager)
        tunnel_manager.start()

    guest_config = uvicorn.Config(guest_app, host=settings.guest_host, port=settings.guest_port, log_level="info")
    admin_config = uvicorn.Config(admin_app, host="127.0.0.1", port=settings.admin_port, log_level="info")
    guest_server = uvicorn.Server(guest_config)
    admin_server = uvicorn.Server(admin_config)

    def stop_both() -> None:
        log.info("stop requested")
        guest_server.should_exit = True
        admin_server.should_exit = True

    lifecycle.register_stop_handler(stop_both)

    admin_url = f"http://127.0.0.1:{settings.admin_port}"
    log.info("step 5/6: opening %s", admin_url)
    # Give uvicorn a moment to actually be listening before the browser tries to
    # connect, rather than racing it -- a failed first load is confusing in a
    # packaged app with no terminal to show "connection refused" context for.
    threading.Timer(1.5, lambda: webbrowser.open(admin_url)).start()

    log.info("step 6/6: serving guest (%s) and admin (%s)", settings.guest_port, settings.admin_port)
    try:
        await asyncio.gather(guest_server.serve(), admin_server.serve())
    finally:
        lifecycle.register_stop_handler(None)
        if worker:
            worker.stop()
        if tunnel_manager:
            tunnel_manager.stop()
            tunnel.set_active_manager(None)
        keepawake.stop()
        pool.shutdown()


def run() -> None:
    # Without this, "snapmatch.*" loggers (launcher's own step messages, migrate's
    # backup path, tunnel's status) are silently dropped by logging's last-resort
    # WARNING-only handler -- found by testing the frozen build's actual console
    # output, not by reading the code: only uvicorn's own loggers are visible by
    # default, since uvicorn.Config wires those up itself. A packaged app with no
    # terminal still needs this for crash logs to be useful, and it is the only
    # window into what's happening until the in-browser start page (docs/15,
    # still a follow-up) replaces the console.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(_serve())


if __name__ == "__main__":
    run()
