"""Test setup: isolated data dir, no background worker.

Environment variables must be set before app.config is imported anywhere, since
Settings() reads them once at import time.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP_DATA = Path(tempfile.mkdtemp(prefix="snapmatch2-test-"))
os.environ["SNAP_DATA_DIR"] = str(_TMP_DATA)
os.environ["SNAP_MODELS_DIR"] = str(ROOT / "models")
os.environ["SNAP_START_WORKER"] = "0"
os.environ["SNAP_NOTIFY_DEBOUNCE"] = "0"
os.environ["SNAP_SECRET_KEY"] = "test-secret"
os.environ["SNAP_BASE_URL"] = "http://testserver"
os.environ["SNAP_SMTP_HOST"] = ""  # always write .eml files in tests

from fastapi.testclient import TestClient  # noqa: E402

from app.admin.app import app as admin_app  # noqa: E402
from app.db import init_db  # noqa: E402
from app.guest.app import app as guest_app  # noqa: E402

init_db()


def pytest_sessionfinish(session, exitstatus) -> None:
    shutil.rmtree(_TMP_DATA, ignore_errors=True)


@pytest.fixture()
def admin_client():
    with TestClient(admin_app) as c:
        yield c


@pytest.fixture()
def guest_client():
    with TestClient(guest_app) as c:
        yield c


@pytest.fixture()
def db():
    from app.db import SessionLocal
    with SessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def _clean_organiser(db):
    """Organiser is a true singleton (id=1), but tests share one on-disk database for
    the whole session -- each test needs a fresh "no profile yet" state to simulate a
    new install."""
    from app.db import Organiser
    existing = db.get(Organiser, 1)
    if existing:
        db.delete(existing)
        db.commit()
    yield


def make_organiser(db, name: str = "Test Organiser", password: str | None = None):
    from app.auth import hash_password
    from app.db import Organiser
    organiser = Organiser(id=1, name=name, password_hash=hash_password(password) if password else None)
    db.add(organiser)
    db.commit()
    return organiser


def make_event(db, **kwargs):
    from app.db import Event
    event = Event(name=kwargs.pop("name", "Test Event"), **kwargs)
    db.add(event)
    db.commit()
    return event
