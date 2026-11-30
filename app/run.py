"""Starts both listeners (guest, admin) and the matching worker in one process.

    python -m app.run

Prints both URLs. Ctrl+C stops everything (worker, both servers).
"""
from __future__ import annotations

import asyncio
import logging

import uvicorn

from . import pool
from .admin.app import app as admin_app
from .config import settings
from .db import init_db
from .guest.app import app as guest_app
from .matching import Worker

log = logging.getLogger("snapmatch.run")


async def _serve() -> None:
    init_db()
    worker = Worker() if settings.start_worker else None
    if worker:
        worker.start()

    guest_config = uvicorn.Config(guest_app, host=settings.guest_host, port=settings.guest_port, log_level="info")
    admin_config = uvicorn.Config(admin_app, host="127.0.0.1", port=settings.admin_port, log_level="info")
    guest_server = uvicorn.Server(guest_config)
    admin_server = uvicorn.Server(admin_config)

    print(f"Guest app:  http://{settings.guest_host}:{settings.guest_port}")
    print(f"Admin app:  http://127.0.0.1:{settings.admin_port}")

    try:
        await asyncio.gather(guest_server.serve(), admin_server.serve())
    finally:
        if worker:
            worker.stop()
        pool.shutdown()


def run() -> None:
    asyncio.run(_serve())


if __name__ == "__main__":
    run()
