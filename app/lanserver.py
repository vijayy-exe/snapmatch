"""Serves the guest app on the local Wi-Fi while "Local Wi-Fi only" is chosen (docs/15
Mode B).

The guest app normally listens on 127.0.0.1, where only the tunnel can reach it. Choosing
Mode B in Settings changed the QR to the laptop's Wi-Fi address without anything listening
there, so every guest who scanned it got "cannot connect". This watches the setting and
opens or closes a second listener to match, with no restart. Only the guest app is ever
given to it: the organiser app stays on 127.0.0.1.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging

import uvicorn

from . import network
from .config import settings
from .db import SessionLocal

log = logging.getLogger("snapmatch.lan")

CHECK_SECONDS = 3


class EmbeddedServer(uvicorn.Server):
    """A listener that leaves Ctrl+C to the two main servers."""

    @contextlib.contextmanager
    def capture_signals(self):
        yield


def wanted_host() -> str | None:
    """The address to listen on now, or None if no extra listener is needed."""
    if settings.guest_host in ("0.0.0.0", "::"):
        return None  # the main guest listener already answers on every address
    with SessionLocal() as db:
        if network.get_network_mode(db) != "lan":
            return None
    ip = network.lan_ip()
    return ip if ip and ip != settings.guest_host else None


class LanListener:
    def __init__(self, app) -> None:  # noqa: ANN001
        self._app = app
        self._server: EmbeddedServer | None = None
        self._serving: asyncio.Task | None = None
        self.host: str | None = None

    async def _close(self) -> None:
        if self._server and self._serving:
            self._server.should_exit = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(self._serving), 10)
        self._server = self._serving = self.host = None

    async def sync(self) -> None:
        """Make the listener match the setting (also when the laptop changes Wi-Fi)."""
        host = await asyncio.to_thread(wanted_host)
        if self._serving and self._serving.done():
            await self._close()
        if host == self.host:
            return
        await self._close()
        if host:
            config = uvicorn.Config(self._app, host=host, port=settings.guest_port, log_level="info", lifespan="off")
            self._server = EmbeddedServer(config)
            self._serving = asyncio.create_task(self._serve(self._server))
            self.host = host
            log.info("guests on this Wi-Fi can now open http://%s:%s", host, settings.guest_port)

    @staticmethod
    async def _serve(server: EmbeddedServer) -> None:
        try:
            await server.serve()
        except SystemExit:  # uvicorn's answer to "address already in use"
            log.error("could not open the local Wi-Fi address; is another program using the port?")

    async def run(self) -> None:
        try:
            while True:
                try:
                    await self.sync()
                except Exception:  # noqa: BLE001
                    log.exception("could not update the local Wi-Fi listener")
                await asyncio.sleep(CHECK_SECONDS)
        finally:
            await self._close()
