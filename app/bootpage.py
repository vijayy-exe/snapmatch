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
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="refresh" content="1">
<title>Starting SnapMatch</title>
<style>
  body {{ display: grid; place-items: center; min-height: 100vh; margin: 0; background: #FAF8F4; color: #1E1B18;
         font: 16px/1.5 -apple-system, "Segoe UI", sans-serif; }}
  main {{ width: min(400px, 86vw); }}
  h1 {{ margin: 0 0 28px; font: 500 34px/1.15 Georgia, "Times New Roman", serif; letter-spacing: -0.01em; }}
  .bar {{ height: 4px; border-radius: 4px; background: rgb(122 78 45 / 0.18); overflow: hidden; }}
  .fill {{ width: {pct}%; height: 100%; border-radius: 4px; background: #7A4E2D; }}
  p {{ display: flex; justify-content: space-between; margin: 14px 0 0; color: #6B635A; font-size: 15px; }}
  @media (prefers-color-scheme: dark) {{ body {{ background: #12110F; color: #F4F0EA; }} .fill {{ background: #D9B08C; }} p {{ color: #B0A89E; }} }}
</style>
</head><body>
<main>
  <h1>Starting SnapMatch</h1>
  <div class="bar"><div class="fill"></div></div>
  <p><span>{label}</span><span>Step {step} of {total}</span></p>
</main>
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
