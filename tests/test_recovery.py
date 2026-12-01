"""B9 Failure and recovery (docs/16). One test per row of the B9 table where the
row is actually automatable with what exists in this codebase today; rows that
need infrastructure this repo doesn't have yet (a tunnel/relay, T8; backup and
restore, T16) are explicit skips with a reason, not silently missing.
"""
from __future__ import annotations

import sqlite3

import pytest
from PIL import Image

from app import storage
from app.db import Event, Photo, engine

from .conftest import FIXTURES, make_event, make_organiser


def test_app_killed_while_indexing_queue_resumes_without_duplicates():
    """"App killed while indexing / kill -9 mid run, restart: queue resumes, no
    duplicate faces or matches." Already covered in full by
    tests/test_indexing_recovery.py (test_crash_before_commit_leaves_photo_pending_no_partial_faces
    and test_process_pending_picks_up_a_restarted_queue) -- this is a pointer, not
    a duplicate, so B9's table has one obvious place to look."""
    pass


def test_migration_old_database_to_new():
    """"Migration: old database version to new." Already covered in full by
    tests/test_migrations.py (both the real upgrade path and a fresh install)."""
    pass


def test_sqlite_wal_mode_is_active_and_integrity_check_passes(db):
    """"Power loss during write: SQLite opens cleanly (WAL), integrity check ok."
    Can't truly kill the power mid-write in a test, but can verify the mode this
    protection depends on is actually on, and that an aborted transaction (the
    closest a test can get to "someone pulled the plug") leaves the file clean."""
    mode = db.execute(__import__("sqlalchemy").text("PRAGMA journal_mode")).scalar()
    assert mode.lower() == "wal"

    # Simulate a write that never commits (connection just vanishes, like a crash)
    make_organiser(db)
    event = make_event(db)
    raw = sqlite3.connect(str(engine.url.database))
    raw.execute("BEGIN")
    raw.execute("UPDATE events SET name = 'never committed' WHERE id = ?", (event.id,))
    raw.close()  # dropped without commit -- the uncommitted write must not persist

    db.expire_all()
    reloaded = db.get(Event, event.id)
    assert reloaded.name != "never committed"

    check = db.execute(__import__("sqlalchemy").text("PRAGMA integrity_check")).scalar()
    assert check == "ok"


def test_disk_full_refuses_upload_with_friendly_message_nothing_corrupted(db, admin_client, monkeypatch):
    """"Disk full: uploads refused with friendly message, nothing corrupted, app
    keeps serving galleries." Exercises the real route (app/admin/app.py
    upload_photos), not just the disk_status() helper in isolation."""
    import sys
    import app.admin.app  # noqa: F401 -- ensures it's in sys.modules before the lookup below
    # app/admin/__init__.py does `from .app import app`, which rebinds the package's
    # own `app` attribute to the FastAPI instance -- so `app.admin.app` the attribute
    # chain resolves to that instance, not the submodule. sys.modules is the only
    # reliable way to reach the actual module object to patch its `shutil` import.
    admin_app_module = sys.modules["app.admin.app"]

    admin_client.post("/setup", data={"name": "Studio", "password": ""})
    resp = admin_client.post("/dashboard/events", data={"name": "Test Event"})
    event_id = resp.url.path.rsplit("/", 1)[-1]

    class _FullDisk:
        free = 10 * 1024 * 1024  # 10MB free, under DISK_REFUSE_FREE_BYTES
        total = 100 * 1024 * 1024 * 1024
        used = total - free

    monkeypatch.setattr(admin_app_module.shutil, "disk_usage", lambda _path: _FullDisk())

    data = (FIXTURES / "obama2.jpg").read_bytes()
    resp = admin_client.post(f"/dashboard/events/{event_id}/photos",
                             files=[("files", ("a.jpg", data, "image/jpeg"))],
                             headers={"Accept": "application/json"})
    assert resp.status_code == 507
    assert db.query(Photo).filter(Photo.event_id == int(event_id)).count() == 0

    # The app keeps serving galleries -- a basic page still works fine.
    still_works = admin_client.get(f"/dashboard/events/{event_id}")
    assert still_works.status_code == 200


def test_truncated_jpeg_is_rejected_not_crashed(db):
    """"Corrupt or huge file: truncated JPEG... marked failed with a reason, worker
    continues." storage.save_photo is the single chokepoint every import path uses
    (T6), so testing it here covers upload, import-from-folder and watch-folder."""
    with pytest.raises(ValueError):
        storage.save_photo(1, b"\xff\xd8\xff\xe0not a real jpeg at all")


def test_oversized_image_is_rejected_not_a_memory_bomb(db):
    """"80 MB TIFF, PNG bomb: marked failed with a reason" -- app/__init__.py caps
    Image.MAX_IMAGE_PIXELS and turns Pillow's decompression-bomb warning into an
    error, so anything over the cap raises rather than silently decoding a huge
    buffer. Builds a real image just over the cap (11,000 x 11,000 = 121MP) and
    confirms storage.save_photo rejects it the same way as any other bad upload --
    not a crash, a clean ValueError.

    app/__init__.py installs this filter once, globally, at process start -- which
    protects the real app, but pytest's own warnings plugin resets the filter
    state around each test, so it has to be re-asserted here to observe it under
    pytest specifically."""
    import io
    import warnings
    warnings.simplefilter("error", Image.DecompressionBombWarning)

    huge = Image.new("RGB", (11000, 11000), color=(10, 20, 30))
    buf = io.BytesIO()
    huge.save(buf, "JPEG", quality=50)
    with pytest.raises(ValueError):
        storage.save_photo(1, buf.getvalue())


@pytest.mark.skip(reason="Backup/export/restore is T16 (Phase 2) -- not built in this codebase yet.")
def test_backup_and_restore_same_galleries_and_tokens_work():
    pass


@pytest.mark.skip(reason="Needs a real tunnel/relay (T8) -- not built in this codebase yet.")
def test_tunnel_dies_recovers_within_60s():
    pass


@pytest.mark.skip(reason="Needs a real tunnel/relay (T8) -- not built in this codebase yet.")
def test_network_switch_recovers_within_60s():
    pass


@pytest.mark.skip(reason="Manual hardware test (actually sleeping the laptop) -- see docs/16 B9 table.")
def test_laptop_sleep_and_wake_recovers_within_60s():
    pass
