"""The "small start page in the browser" for steps 1-6 of one-click start
(docs/15), showing live progress while the database migrates, the face pool
warms, and the tunnel comes up -- the one window a packaged app's user has into
what's happening before the real dashboard exists to show anything itself.

Deliberately a brand-new, throwaway ASGI app and its own tiny uvicorn.Server,
not a route added to `app.admin.app`. `admin_app`'s own lifespan calls
`init_db()` unconditionally, which raises on a pre-migration database (real
schema drift, not a bug -- see `app.db.init_db`'s own docstring) -- so
`admin_app` genuinely cannot exist yet while migration is still running. Doing
it this way instead keeps `app.admin.app` and `app.guest.app` (both shared with
`app.run`, what the live wedding event runs today) completely untouched: zero
risk of this changing anything about how the live event starts, because
neither of those modules imports or even knows this one exists.

Binds to the real admin port, serves exactly one page there until `stop()` is
called, and then `app.launcher` starts the real admin server on that same
port right after -- the port handoff *is* the redirect, no signaling needed,
since a browser tab left open on this page's auto-refresh will just land on
the real app's own `/` route (which already redirects to /setup or /dashboard)
a second or two later.
"""
from __future__ import annotations

import asyncio
import html

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.routing import Route

_step = 0
_total = 6
_label = "Starting..."

_PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="1">
<title>Starting SnapMatch</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", sans-serif; background: #faf8f5;
         color: #2a2622; display: flex; align-items: center; justify-content: center;
         height: 100vh; margin: 0; }}
  .card {{ text-align: center; max-width: 420px; padding: 2rem; }}
  h1 {{ font-size: 1.25rem; margin-bottom: 1.5rem; }}
  .bar {{ background: #e6e1d8; border-radius: 999px; height: 8px; overflow: hidden; margin-bottom: 1rem; }}
  .fill {{ background: #b5652e; height: 100%; width: {pct}%; transition: width 0.3s; }}
  .step {{ color: #6b6258; font-size: 0.95rem; }}
</style>
</head><body>
<div class="card">
  <h1>Starting SnapMatch&hellip;</h1>
  <div class="bar"><div class="fill"></div></div>
  <div class="step">Step {step} of {total}: {label}</div>
</div>
</body></html>
"""


def set_step(step: int, label: str) -> None:
    global _step, _label
    _step = step
    _label = label


async def _index(request: Request) -> HTMLResponse:
    pct = int(100 * _step / _total) if _total else 0
    return HTMLResponse(_PAGE.format(step=_step, total=_total, label=html.escape(_label), pct=pct))


def _build_app() -> Starlette:
    return Starlette(routes=[Route("/", _index), Route("/{path:path}", _index)])


class BootPageServer:
    """Owns the uvicorn.Server instance so `stop()` can tear it down cleanly
    before the real admin server binds the same port."""

    def __init__(self, host: str, port: int) -> None:
        import uvicorn
        self._config = uvicorn.Config(_build_app(), host=host, port=port, log_level="warning")
        self._server = uvicorn.Server(self._config)
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._server.serve())
        # Wait for the socket to actually be bound before returning, same reason
        # app.launcher waits before opening the browser elsewhere: a caller that
        # immediately opens the browser or hands the port to something else
        # should not race an uvicorn startup that hasn't bound yet.
        while not self._server.started:
            await asyncio.sleep(0.02)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._server.should_exit = True
        await self._task
