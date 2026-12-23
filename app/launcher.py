"""The packaged app's entry point (docs/15 "One click start"): migrate-with-backup,
warm the face pool, start the tunnel and keep-awake, open the dashboard in the
browser, and register a "Stop SnapMatch" handler the admin app can call.

    python -m app.launcher

Deliberately separate from `app.run` (the source-checkout dev entry point, and what
the live wedding event runs today): `app.run` stays exactly as it is so nothing about
how the live event starts changes as a side effect of building this. A PyInstaller
build's entry point is this module, not `app.run`.

docs/15 step 2, "Pick two free ports", is handled by `app/ports.py`: every
consumer of settings.guest_port/admin_port (QR codes, relay registration,
signed URLs, the boot page below) reads those settings at call time rather
than caching them, so picking the real ports once, before any of that runs,
is enough -- see that module's docstring.
"""
from __future__ import annotations

import asyncio
import logging
import webbrowser

import uvicorn

from . import bootpage, keepawake, lifecycle, migrate, pool, ports, tunnel, updates
from .admin.app import app as admin_app
from .config import settings
from .guest.app import app as guest_app
from .lanserver import LanListener
from .matching import Worker

log = logging.getLogger("snapmatch.launcher")


async def _serve() -> None:
    settings.admin_port = ports.pick_port("127.0.0.1", settings.admin_port)
    settings.guest_port = ports.pick_port(settings.guest_host, settings.guest_port, avoid=settings.admin_port)
    admin_url = f"http://127.0.0.1:{settings.admin_port}"

    # The in-browser start page (docs/15: "shows each step in a small start page
    # in the browser") -- a separate, throwaway app on the real admin port (see
    # app/bootpage.py's docstring for why this can't just be a route on
    # admin_app itself). Opens the browser immediately rather than waiting for
    # the real dashboard to exist, since there is now always something there to
    # look at straight away.
    boot = bootpage.BootPageServer(host="127.0.0.1", port=settings.admin_port)
    await boot.start()
    if settings.open_browser:
        webbrowser.open(admin_url)

    bootpage.set_step(1, "Backing up and migrating the database")
    log.info("step 1/6: backing up and migrating the database")
    backup_path = migrate.migrate_with_backup()
    if backup_path:
        log.info("pre-migration backup: %s", backup_path)

    bootpage.set_step(2, "Warming the face pool")
    log.info("step 2/6: warming the face pool")
    pool.warm()

    worker = Worker() if settings.start_worker else None
    if worker:
        worker.start()

    bootpage.set_step(3, "Keeping the laptop awake")
    log.info("step 3/6: keeping the laptop awake")
    keepawake.start()

    bootpage.set_step(4, "Starting the tunnel")
    log.info("step 4/6: starting the tunnel")
    tunnel_manager = None
    if settings.start_tunnel:
        tunnel_manager = tunnel.TunnelManager()
        tunnel.set_active_manager(tunnel_manager)
        tunnel_manager.start()

    update_checker = updates.UpdateChecker() if settings.start_update_check else None
    if update_checker:
        update_checker.start()

    bootpage.set_step(5, "Opening the dashboard")
    log.info("step 5/6: stopping the start page, opening %s for real", admin_url)
    # Hand the admin port over from the start page to the real app. The browser
    # tab left open on the start page's own 1s auto-refresh lands on the real
    # app's `/` a moment later (which already redirects to /setup or
    # /dashboard) -- no explicit redirect needed, the port handoff is the
    # signal. A brief window here where the port answers neither server is a
    # known, accepted rough edge (one failed auto-refresh at worst, recovered
    # by the next one a second later), not engineered away for this beta.
    await boot.stop()

    guest_config = uvicorn.Config(guest_app, host=settings.guest_host, port=settings.guest_port, log_level="info")
    admin_config = uvicorn.Config(admin_app, host="127.0.0.1", port=settings.admin_port, log_level="info")
    guest_server = uvicorn.Server(guest_config)
    admin_server = uvicorn.Server(admin_config)

    def stop_both() -> None:
        log.info("stop requested")
        guest_server.should_exit = True
        admin_server.should_exit = True

    lifecycle.register_stop_handler(stop_both)

    log.info("step 6/6: serving guest (%s) and admin (%s)", settings.guest_port, settings.admin_port)
    lan_task = asyncio.create_task(LanListener(guest_app).run())
    try:
        await asyncio.gather(guest_server.serve(), admin_server.serve())
    finally:
        lan_task.cancel()
        await asyncio.gather(lan_task, return_exceptions=True)
        lifecycle.register_stop_handler(None)
        if worker:
            worker.stop()
        if tunnel_manager:
            tunnel_manager.stop()
            tunnel.set_active_manager(None)
        if update_checker:
            update_checker.stop()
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
