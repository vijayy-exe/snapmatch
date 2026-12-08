"""app.bootpage: the in-browser start page (docs/15 step list: "shows each step
in a small start page in the browser") app.launcher serves on the real admin
port while migration/warming/tunnel setup run, before the real admin app exists.
"""
from __future__ import annotations

import asyncio
import socket
import urllib.request

import pytest

from app import bootpage


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True)
def _reset_step():
    bootpage.set_step(0, "Starting...")
    yield
    bootpage.set_step(0, "Starting...")


def test_set_step_updates_module_state():
    bootpage.set_step(3, "Starting the tunnel")
    assert bootpage._step == 3
    assert bootpage._label == "Starting the tunnel"


def test_index_page_shows_current_step_and_escapes_the_label():
    # A `<` in the label should never reach the page unescaped -- the labels
    # here are all hardcoded in app/launcher.py today, but the page itself
    # should not rely on that staying true forever.
    bootpage.set_step(4, "Starting <the> tunnel")
    page = asyncio.run(bootpage._index(request=None)).body.decode()
    assert "Step 4 of 6" in page
    assert "Starting &lt;the&gt; tunnel" in page
    assert "<the>" not in page


def _get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.read().decode()


async def _start_request_stop(port: int) -> str:
    server = bootpage.BootPageServer(host="127.0.0.1", port=port)
    await server.start()
    bootpage.set_step(2, "Warming the face pool")
    try:
        # Off the event loop -- urlopen is a blocking call, and this coroutine
        # runs on the same loop uvicorn's server uses to answer it. Calling it
        # directly here deadlocks (found by running this test for real: it hung
        # until the 5s timeout instead of actually exercising the server).
        body = await asyncio.to_thread(_get, f"http://127.0.0.1:{port}/")
    finally:
        await server.stop()
    return body


def test_boot_page_server_serves_and_stops_for_real():
    # Live-verified, not just an ASGI-in-process call (same convention as the
    # rest of this project): a real socket bind, a real HTTP GET, and proof the
    # port is actually released afterward so app.launcher's handoff to the real
    # admin server on the same port is safe.
    port = _free_port()
    body = asyncio.run(_start_request_stop(port))
    assert "Step 2 of 6" in body
    assert "Warming the face pool" in body

    # The port must be free again immediately after stop() -- app.launcher
    # binds the real admin server to this exact port right after. SO_REUSEADDR
    # matters here: without it this check can fail on a TIME_WAIT leftover from
    # the HTTP connection just closed even though the *real* handoff (verified
    # separately, by hand, with a real `python -m app.launcher` run) works fine
    # -- asyncio's own server sockets set SO_REUSEADDR by default, so checking
    # without it tests a stricter condition than the real code ever relies on.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))  # raises OSError if still held
