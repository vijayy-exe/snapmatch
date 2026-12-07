"""Shared Jinja2 rendering and a simple per-key rate limiter, used by both the guest
and admin apps (docs/11: two FastAPI apps, one process)."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from functools import lru_cache

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from . import lifecycle
from .config import BASE_DIR

templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")

_ICON_SPRITE_PATH = BASE_DIR / "app" / "static" / "icons.svg"


@lru_cache(maxsize=1)
def _icon_sprite() -> str:
    # Inlined into every page (base.html) rather than loaded as an external resource:
    # Safari has a long-standing bug where a cross-document <use href="file.svg#id">
    # silently fails to render, even same-origin. Inlining the sprite once means every
    # <use href="#icon-name"> in components/ui.html resolves locally everywhere.
    try:
        return _ICON_SPRITE_PATH.read_text()
    except FileNotFoundError:
        return ""


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    ctx.setdefault("icon_sprite", _icon_sprite())
    # Only the packaged launcher (app.launcher) registers a stop handler; dev mode
    # (python -m app.run, what the live wedding event runs today) is stopped with
    # Ctrl+C, so base.html hides the "Stop SnapMatch" button there.
    ctx.setdefault("launcher_active", lifecycle.is_launcher_active())
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, key: str, limit: int, window: int) -> None:
    ip = request.client.host if request.client else "unknown"
    q = _hits[f"{key}:{ip}"]
    now = time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a few minutes.")
    q.append(now)
