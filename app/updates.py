"""Update checking (docs/15 "Updates"): on start and every 24h, fetch a small
{version, url, notes, min_supported} JSON feed from GitHub Releases or Pages,
and surface "Update available" on the dashboard if it's newer than this
build. Never updates automatically -- an update is a human downloading and
installing the new version over the old one; this only decides whether to
show that prompt. Hidden on the dashboard while any event is Live (that
decision lives in app/admin/app.py, next to the rest of what the dashboard
shows).

No feed is configured by default (settings.update_feed_url is empty, see
app/config.py) -- there is no public releases repo yet, so by default this
checks nothing and the dashboard shows nothing.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request

from .config import settings
from .db import SessionLocal, get_setting, set_setting
from .version import CURRENT_VERSION

log = logging.getLogger("snapmatch.updates")

CHECK_INTERVAL = 24 * 3600
REQUEST_TIMEOUT = 5
USER_AGENT = "SnapMatch-update-check/1.0"


def _parse_version(v: str) -> tuple[int, ...]:
    """Dotted version to a comparable tuple, ignoring any trailing "-suffix"
    (e.g. "0.9.1-wedding" -> (0, 9, 1)). An unparseable part counts as 0, so a
    malformed feed compares as "not newer" rather than crashing anything."""
    parts = []
    for p in v.split("-")[0].split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def is_newer(candidate: str, current: str = CURRENT_VERSION) -> bool:
    return _parse_version(candidate) > _parse_version(current)


def fetch_feed(url: str) -> dict | None:
    """Returns the feed dict, or None on any failure -- offline, a bad or
    missing field, anything. A broken or unreachable feed must never crash or
    block anything else in the app (docs/15 never says updates are required)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        log.info("update feed check failed: %s", exc)
        return None
    if not isinstance(data, dict) or "version" not in data or "url" not in data:
        log.info("update feed response missing required fields")
        return None
    return data


def check_now() -> None:
    """Fetches the feed (if configured) and caches the result in the settings
    table -- the dashboard only ever reads that cache (app.admin.app
    update_status), so a slow or offline feed never slows down a page load."""
    with SessionLocal() as db:
        set_setting(db, "update_last_checked", str(int(time.time())))
        if settings.update_feed_url:
            feed = fetch_feed(settings.update_feed_url)
            if feed:
                set_setting(db, "update_feed_json", json.dumps(feed))
        db.commit()


def update_status(db) -> dict | None:
    """Returns the cached feed dict if it describes a version newer than
    CURRENT_VERSION, else None (nothing fetched yet, feed unreachable last
    time, or already up to date)."""
    raw = get_setting(db, "update_feed_json")
    if not raw:
        return None
    try:
        feed = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(feed, dict) or not is_newer(str(feed.get("version", ""))):
        return None
    return feed


class UpdateChecker:
    """Call start() once; stop() on shutdown. Mirrors app/tunnel.py
    TunnelManager's thread shape (a background loop with a stoppable wait)."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="snapmatch-update-check", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                check_now()
            except Exception:  # noqa: BLE001 -- must never take the whole app down
                log.exception("update check failed")
            if self._stop_event.wait(CHECK_INTERVAL):
                break
