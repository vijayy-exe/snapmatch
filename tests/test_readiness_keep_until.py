"""Go-live checklist warns when an event's keep-until date is close (24 Dec 2026: event
"Vijay" had no date and 30 days' keeping, so its date was 17 Jan, before the wedding)."""
from __future__ import annotations

from datetime import timedelta

from app.admin.app import readiness
from app.db import utcnow

from .conftest import make_event

STATS = {"photos": 1, "pending": 0, "failed": 0}


def _item(items):
    return next(i for i in items if "kept" in i["label"] or "long enough" in i["label"])


def test_warns_when_keep_until_is_close(db):
    event = make_event(db, retention_days=30)
    event.created_at = utcnow() - timedelta(days=25)
    db.commit()
    item = _item(readiness(db, event, STATS))
    assert not item["ok"] and "Keep photos for" in item["help"]


def test_fine_when_kept_well_past_the_event(db):
    event = make_event(db, retention_days=60, event_date=(utcnow() + timedelta(days=30)).strftime("%Y-%m-%d"))
    assert _item(readiness(db, event, STATS))["ok"]
