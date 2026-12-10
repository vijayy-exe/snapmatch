"""T16 "Backup and export" (docs/15): "Back up now" -- a whole-install zip of
the live database (via the real SQLite online backup API) and every event's
photo files, downloaded through the browser rather than written to a
server-chosen path."""
from __future__ import annotations

import io
import sqlite3
import zipfile

from app import backup, storage

from .conftest import FIXTURES, make_event, make_organiser


def test_backup_zip_contains_a_readable_database_and_photo_files(db, tmp_path):
    event = make_event(db)
    data = (FIXTURES / "obama2.jpg").read_bytes()
    storage.save_photo(event.id, data)

    chunks = list(backup.backup_zip_stream(storage.settings.photos_dir))
    buf = io.BytesIO(b"".join(chunks))
    with zipfile.ZipFile(buf) as z:
        names = z.namelist()
        assert "snapmatch.db" in names
        assert any(n.startswith(f"photos/{event.id}/") for n in names)
        db_bytes = z.read("snapmatch.db")

    # The online backup API produced a real, independently-openable database --
    # not just a byte-for-byte copy of a file that might still be mid-write.
    restored_path = tmp_path / "restored.db"
    restored_path.write_bytes(db_bytes)
    restored = sqlite3.connect(str(restored_path))
    tables = {r[0] for r in restored.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "events" in tables
    assert restored.execute("SELECT name FROM events WHERE id = ?", (event.id,)).fetchone()[0] == event.name
    restored.close()


def test_backup_route_streams_a_zip(db, admin_client):
    make_organiser(db)
    resp = admin_client.get("/dashboard/settings/backup")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        assert "snapmatch.db" in z.namelist()
