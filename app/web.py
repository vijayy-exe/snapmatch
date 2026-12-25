"""Shared Jinja2 rendering and a simple per-key rate limiter, used by both the guest
and admin apps (docs/11: two FastAPI apps, one process)."""
from __future__ import annotations

import time
from collections import defaultdict, deque
from datetime import date, datetime, timezone
from functools import lru_cache

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.color import accent_tokens
from . import lifecycle
from .config import BASE_DIR, settings

templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")



def nice_date(value: str | date | None) -> str:
    """"2027-01-27" as "27 January 2027". Text that is not a date is shown as typed."""
    if not value:
        return ""
    try:
        day = value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError:
        return str(value)
    return f"{day.day} {day:%B %Y}"


def nice_time(value: datetime | str | None) -> str:
    """A stored UTC time on this laptop's own clock. The dashboard used to print UTC, so
    a guest who joined at 7 pm in Chennai was listed at 13:30."""
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    local = value.astimezone()
    clock = f"{local:%H:%M}"
    return clock if local.date() == datetime.now().date() else f"{local.day} {local:%b}, {clock}"


def initials(name: str) -> str:
    """"Priya and Arjun's wedding" as "P & A", for an event with no cover photo."""
    words = name.replace("&", " and ").split()
    for i, word in enumerate(words):
        if word.lower() in ("and", "weds") and 0 < i < len(words) - 1:
            return f"{words[i - 1][0]} & {words[i + 1][0]}".upper()
    return words[0][0].upper() if words else ""


def accent_pair(color: str) -> str:
    """An event's colour and the text colour that reads on it, as CSS for a style attribute."""
    try:
        pair = accent_tokens(color)
    except ValueError:
        pair = accent_tokens("#6A1024")
    return f"--plate:{pair.accent};--on-plate:{pair.on_accent}"


templates.env.filters.update(nice_date=nice_date, nice_time=nice_time, initials=initials, accent_pair=accent_pair)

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


ADMIN_TITLE = "SnapMatch admin"


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    ctx.setdefault("icon_sprite", _icon_sprite())
    # Only the packaged launcher (app.launcher) registers a stop handler; dev mode
    # (python -m app.run, what the live wedding event runs today) is stopped with
    # Ctrl+C, so base.html hides the "Stop SnapMatch" button there.
    ctx.setdefault("launcher_active", lifecycle.is_launcher_active())
    # The guest app as this laptop reaches it, for the organiser's own previews. The public
    # address may be down, or go through the relay.
    ctx.setdefault("guest_local", f"http://127.0.0.1:{settings.guest_port}")
    # "no-referrer" also makes browsers send "Origin: null" with every plain form, which the
    # admin app refuses as another website's (found 25 Dec 2026: no event could be created).
    # Guest pages keep it: their addresses must never travel to another site.
    ctx.setdefault("referrer_policy", "same-origin" if request.app.title == ADMIN_TITLE else "no-referrer")
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, key: str, limit: int, window: int, count: bool = True) -> None:
    """429 once ``limit`` hits from one address fall inside ``window`` seconds.

    With ``count=False`` it only checks, so a caller can count failures alone (record_hit).
    """
    ip = request.client.host if request.client else "unknown"
    q = _hits[f"{key}:{ip}"]
    now = time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a few minutes.")
    if count:
        q.append(now)


def record_hit(request: Request, key: str) -> None:
    ip = request.client.host if request.client else "unknown"
    _hits[f"{key}:{ip}"].append(time.time())
