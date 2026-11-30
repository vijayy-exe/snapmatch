"""Test setup: isolated data dir, no background worker, instant notify debounce.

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

_TMP_DATA = Path(tempfile.mkdtemp(prefix="snapmatch-test-"))
os.environ["SNAP_DATA_DIR"] = str(_TMP_DATA)
os.environ["SNAP_MODELS_DIR"] = str(ROOT / "models")
os.environ["SNAP_START_WORKER"] = "0"
os.environ["SNAP_NOTIFY_DEBOUNCE"] = "0"
os.environ["SNAP_SECRET_KEY"] = "test-secret"
os.environ["SNAP_BASE_URL"] = "http://testserver"
os.environ["SNAP_SMTP_HOST"] = ""  # always write .eml files in tests

from fastapi.testclient import TestClient  # noqa: E402

from app import matching  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import Base, SessionLocal, engine, init_db  # noqa: E402
from app.main import app  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
FIXTURE_URLS = {
    "obama.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/obama.jpg",
    "obama2.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/obama2.jpg",
    "biden.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/biden.jpg",
    "two_people.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/two_people.jpg",
    "obama_and_biden.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/knn_examples/test/obama_and_biden.jpg",
    "rose_leslie.jpg": "https://raw.githubusercontent.com/ageitgey/face_recognition/master/examples/knn_examples/train/rose_leslie/img1.jpg",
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
init_db()


def pytest_sessionfinish(session, exitstatus) -> None:
    shutil.rmtree(_TMP_DATA, ignore_errors=True)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    with SessionLocal() as session:
        yield session


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_photographer(db, email: str = "photog@test.com") -> "app.db.Photographer":
    from app.db import Photographer
    from app.main import hash_password
    user = Photographer(email=email, name="Test", password_hash=hash_password("testpass123"))
    db.add(user)
    db.commit()
    return user


def make_event(db, owner, **kwargs) -> "app.db.Event":
    from app.db import Event
    event = Event(owner_id=owner.id, name=kwargs.pop("name", "Test Event"), **kwargs)
    db.add(event)
    db.commit()
    return event


def add_photo(db, event, filename: str) -> "app.db.Photo":
    from app import storage
    from app.db import Photo
    key, w, h = storage.save_photo(event.id, fixture_bytes(filename))
    photo = Photo(event_id=event.id, original_name=filename, storage_key=key, width=w, height=h)
    db.add(photo)
    db.commit()
    return photo
