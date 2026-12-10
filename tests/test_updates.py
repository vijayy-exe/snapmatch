"""T14 "Updates" (docs/15): fetch a small version feed, compare against this
build, and cache the result for the dashboard -- never block a page load on
the network, never update automatically."""
from __future__ import annotations

import json
import urllib.error

from app import updates
from app.config import settings
from app.db import get_setting, set_setting

from .conftest import make_organiser


def test_is_newer_compares_dotted_versions():
    assert updates.is_newer("0.2.0", current="0.1.0") is True
    assert updates.is_newer("0.1.0", current="0.1.0") is False
    assert updates.is_newer("0.0.9", current="0.1.0") is False
    assert updates.is_newer("1.0.0", current="0.9.9") is True


def test_is_newer_ignores_trailing_suffix():
    assert updates.is_newer("0.9.1-wedding", current="0.9.0") is True
    assert updates.is_newer("0.9.0-wedding", current="0.9.0") is False


def test_is_newer_treats_unparseable_parts_as_not_newer_rather_than_crashing():
    assert updates.is_newer("not-a-version", current="0.1.0") is False
    assert updates.is_newer("", current="0.1.0") is False


def test_fetch_feed_returns_none_on_network_failure(monkeypatch):
    def _raise(*a, **k):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr("urllib.request.urlopen", _raise)
    assert updates.fetch_feed("https://example.com/feed.json") is None


def test_fetch_feed_returns_none_for_malformed_json(monkeypatch):
    class _Resp:
        def read(self):
            return b"not json"
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: _Resp())
    assert updates.fetch_feed("https://example.com/feed.json") is None


def test_fetch_feed_returns_none_when_required_fields_are_missing(monkeypatch):
    class _Resp:
        def read(self):
            return json.dumps({"notes": "hi"}).encode()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: _Resp())
    assert updates.fetch_feed("https://example.com/feed.json") is None


def test_fetch_feed_returns_the_dict_on_success(monkeypatch):
    payload = {"version": "9.9.9", "url": "https://example.com/download", "notes": "big release"}

    class _Resp:
        def read(self):
            return json.dumps(payload).encode()
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: _Resp())
    assert updates.fetch_feed("https://example.com/feed.json") == payload


def test_check_now_is_a_noop_with_no_feed_configured(db, monkeypatch):
    monkeypatch.setattr(settings, "update_feed_url", "")
    called = []
    monkeypatch.setattr(updates, "fetch_feed", lambda url: called.append(url))
    updates.check_now()
    assert called == []
    assert get_setting(db, "update_last_checked") != ""  # "on start" timestamp still recorded


def test_check_now_caches_a_newer_version_for_the_dashboard_to_read(db, monkeypatch):
    monkeypatch.setattr(settings, "update_feed_url", "https://example.com/feed.json")
    monkeypatch.setattr(updates, "fetch_feed",
                        lambda url: {"version": "9.9.9", "url": "https://example.com/d", "notes": ""})
    updates.check_now()

    status = updates.update_status(db)
    assert status is not None
    assert status["version"] == "9.9.9"


def test_update_status_is_none_when_cached_version_is_not_newer(db):
    set_setting(db, "update_feed_json", json.dumps({"version": "0.0.1", "url": "https://x"}))
    db.commit()
    assert updates.update_status(db) is None


def test_update_status_is_none_with_nothing_cached_yet(db):
    assert updates.update_status(db) is None


def test_update_checker_thread_starts_and_stops_cleanly(db, monkeypatch):
    monkeypatch.setattr(settings, "update_feed_url", "")
    checker = updates.UpdateChecker()
    checker.start()
    checker.stop()  # must return promptly, not hang waiting for CHECK_INTERVAL


def test_dashboard_hides_update_banner_while_any_event_is_live(db, admin_client):
    from .conftest import make_event
    make_organiser(db)
    set_setting(db, "update_feed_json", json.dumps({"version": "9.9.9", "url": "https://x", "notes": ""}))
    db.commit()

    page = admin_client.get("/dashboard")
    assert "Update available" in page.text

    make_event(db, status="live")
    page = admin_client.get("/dashboard")
    assert "Update available" not in page.text
