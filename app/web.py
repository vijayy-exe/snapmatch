"""Shared Jinja2 rendering and a simple per-key rate limiter, used by both the guest
and admin apps (docs/11: two FastAPI apps, one process)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from .config import BASE_DIR

templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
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
