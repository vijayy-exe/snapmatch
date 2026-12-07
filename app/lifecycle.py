"""The "Stop SnapMatch" button (docs/15: "a Stop SnapMatch button in the dashboard and
on the start page"), and whether this process is running under the packaged launcher
at all -- `python -m app.run` (the dev entry point, and what the live wedding event
runs today) is normally stopped with Ctrl+C instead, so the button only needs to
appear when something has actually registered a way to carry out a stop.

Deliberately a tiny, dependency-free module rather than part of `app.launcher` or
`app.admin.app`: the admin app needs to *read* whether a stop handler is registered
(to decide whether to show the button) without importing the launcher, and the
launcher needs to *register* one without importing the admin app -- putting both
sides here avoids a circular import between the two.
"""
from __future__ import annotations

from collections.abc import Callable

_stop_handler: Callable[[], None] | None = None


def register_stop_handler(handler: Callable[[], None] | None) -> None:
    """Pass ``None`` to clear it -- `app.launcher` does this in its shutdown path, so
    a second launch in the same process (tests do this) does not keep a stale
    handler pointing at servers that have already stopped."""
    global _stop_handler
    _stop_handler = handler


def is_launcher_active() -> bool:
    return _stop_handler is not None


def request_stop() -> bool:
    """Calls the registered handler. Returns False (and does nothing) if nothing
    registered one -- e.g. a stray request against a dev-mode `app.run` process,
    which has no launcher-level shutdown to trigger."""
    if _stop_handler is None:
        return False
    _stop_handler()
    return True
