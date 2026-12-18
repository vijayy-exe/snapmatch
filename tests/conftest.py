"""Test setup: isolated data dir, no background worker.

Environment variables must be set before app.config is imported anywhere, since
Settings() reads them once at import time.
"""
from __future__ import annotations

import os
import shutil
import ssl
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP_DATA = Path(tempfile.mkdtemp(prefix="snapmatch2-test-"))
# Before any app import: the suite owns its environment, so a developer's .env must not
# fill in anything left unset here (app/config.py's _load_dotenv honours this).
os.environ["SNAP_SKIP_DOTENV"] = "1"
os.environ["SNAP_DATA_DIR"] = str(_TMP_DATA)
os.environ["SNAP_MODELS_DIR"] = str(ROOT / "models")
os.environ["SNAP_START_WORKER"] = "0"
os.environ["SNAP_START_UPDATE_CHECK"] = "0"
os.environ["SNAP_NOTIFY_DEBOUNCE"] = "0"
os.environ["SNAP_SECRET_KEY"] = "test-secret"
os.environ["SNAP_BASE_URL"] = "http://testserver"
os.environ["SNAP_SMTP_HOST"] = ""  # always write .eml files in tests

from fastapi.testclient import TestClient  # noqa: E402

from app.admin.app import app as admin_app  # noqa: E402
from app.db import init_db  # noqa: E402
from app.guest.app import app as guest_app  # noqa: E402

init_db()

FIXTURES = ROOT / "tests" / "fixtures"
FIXTURE_URLS = {
    "obama.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/obama.jpg",
    "obama2.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/obama2.jpg",
    "biden.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/biden.jpg",
    "two_people.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/two_people.jpg",
}


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _ensure_fixtures() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    ctx = _ssl_context()
    for name, url in FIXTURE_URLS.items():
        path = FIXTURES / name
        if path.exists():
            continue
        with urllib.request.urlopen(url, timeout=30, context=ctx) as resp:
            path.write_bytes(resp.read())


_ensure_fixtures()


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
def _clean_lifecycle():
    """app.lifecycle's registered stop handler is a module-level global, same
    pollution risk as the rate-limit hits below: a test that registers one (to
    exercise /dashboard/stop) would otherwise leave it in place for every later
    test in the session, making an unrelated test's request look launcher-active."""
    from app import lifecycle
    lifecycle.register_stop_handler(None)
    yield
    lifecycle.register_stop_handler(None)


@pytest.fixture(autouse=True)
def _clean_rate_limits():
    """app.web.rate_limit keeps its hit counts in a module-level dict, shared for
    the whole pytest session since every test's TestClient appears to come from
    the same IP -- without resetting it, a test late in the suite can inherit
    hits from earlier, unrelated tests and get a spurious 429 (selfie rate limit,
    admin login rate limit, ...)."""
    from app.web import _hits
    _hits.clear()
    yield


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


@pytest.fixture(autouse=True)
def _clean_settings(db):
    """Same reasoning again: the Setting key-value table (network_mode,
    install_id, relay_secret, wifi credentials, ...) is install-wide, not
    scoped to an event or organiser, so a value one test sets (e.g. switching
    to LAN mode) otherwise leaks into every later test in the shared session
    database."""
    from sqlalchemy import select as _select
    from app.db import Setting
    for row in db.scalars(_select(Setting)).all():
        db.delete(row)
    db.commit()
    yield


@pytest.fixture(autouse=True)
def _clean_mail_log(db):
    """Same reasoning again: MailLog has no ORM relationship from Guest/Event
    (just a plain FK column), so _clean_events deleting an Event's Guests does
    not cascade-delete their MailLog rows -- left alone, they accumulate across
    every test in the session and quietly exhaust the daily send cap (or make
    already_sent() wrongly true) for tests that never sent that email at all."""
    from sqlalchemy import select as _select
    from app.db import MailLog
    for row in db.scalars(_select(MailLog)).all():
        db.delete(row)
    db.commit()
    yield


@pytest.fixture(autouse=True)
def _clean_events(db):
    """Same reasoning as _clean_organiser: one shared on-disk database for the whole
    session means an Event (and its cascaded Photos/Faces/Guests/Matches) left behind
    by a previous test is otherwise still there for the next one -- in particular a
    leftover 'pending' Photo quietly inflates any test asserting on
    matching.process_pending()'s global, unscoped queue count."""
    from sqlalchemy import select as _select
    from app.db import Event
    for event in db.scalars(_select(Event)).all():
        db.delete(event)
    db.commit()
    yield


def setup_via_wizard(admin_client, name: str = "Studio", password: str = ""):
    """Drives the real O1 first-run wizard (app/admin/app.py /setup/*) through an
    admin_client, for tests that want a real organiser + authenticated session
    purely via HTTP rather than writing one directly with make_organiser(db).
    Equivalent to the old single-page `POST /setup` this replaced."""
    admin_client.post("/setup/profile", data={"name": name, "accent_color": "#7A4E2D"})
    admin_client.post("/setup/password", data={"password": password})
    admin_client.post("/setup/finish")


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
