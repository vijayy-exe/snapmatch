"""Nothing deletes an event just because the app is running (decided 24 Dec 2026).

With launchd restarting the app after a crash, the old hourly purge could delete an event
at 3 am with nobody watching. Now there is no automatic purge at all, and the organiser
deletes an expired event on purpose with app.tools.purge.
"""
from __future__ import annotations

from datetime import timedelta

from app import matching
from app.db import Event, utcnow
from app.tools import purge
from tests.conftest import make_event, make_organiser


def _expired_event(db):
    make_organiser(db)
    event = make_event(db, retention_days=1)
    event.created_at = utcnow() - timedelta(days=5)
    db.commit()
    return event.id


def test_there_is_no_auto_purge_switch(monkeypatch):
    monkeypatch.setenv("SNAP_AUTO_PURGE", "1")
    from app.config import Settings
    assert not hasattr(Settings(), "auto_purge")


def test_purge_function_refuses_without_confirmation(db):
    import pytest
    event_id = _expired_event(db)
    with pytest.raises(PermissionError):
        matching.purge_expired(db, only_event_id=event_id)
    db.expire_all()
    assert db.get(Event, event_id) is not None


def test_worker_loop_does_not_delete_an_expired_event(db, monkeypatch):
    event_id = _expired_event(db)
    worker = matching.Worker()
    monkeypatch.setattr(matching, "run_once", lambda: worker._stop_event.set())
    worker._watcher = type("T", (), {"start": lambda self: None})()
    worker.run()
    db.expire_all()
    assert db.get(Event, event_id) is not None


def test_worker_loop_does_not_delete_even_with_old_switch_set(db, monkeypatch):
    monkeypatch.setenv("SNAP_AUTO_PURGE", "1")
    event_id = _expired_event(db)
    worker = matching.Worker()
    monkeypatch.setattr(matching, "run_once", lambda: worker._stop_event.set())
    worker._watcher = type("T", (), {"start": lambda self: None})()
    worker.run()
    db.expire_all()
    assert db.get(Event, event_id) is not None


def test_purge_tool_lists_without_deleting_and_needs_yes(db, capsys):
    event_id = _expired_event(db)
    keep = make_event(db, retention_days=1)
    keep.created_at = utcnow() - timedelta(days=5)
    db.commit()
    keep_id = keep.id
    assert purge.main([]) == 0
    assert "EXPIRED" in capsys.readouterr().out
    assert purge.main(["--delete", str(event_id)]) == 1
    db.expire_all()
    assert db.get(Event, event_id) is not None
    assert purge.main(["--delete", str(event_id), "--yes"]) == 0
    db.expire_all()
    assert db.get(Event, event_id) is None
    assert db.get(Event, keep_id) is not None  # only the named one


def test_purge_tool_refuses_an_event_that_is_not_expired(db):
    make_organiser(db)
    event = make_event(db, retention_days=30)
    db.commit()
    assert purge.main(["--delete", str(event.id), "--yes"]) == 1
    db.expire_all()
    assert db.get(Event, event.id) is not None
