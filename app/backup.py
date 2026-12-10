"""Whole-install backup, streamed as a zip download (docs/15 "Backup and
export": "'Back up now' to any folder or external drive -- SQLite online
backup API plus photo files").

"Any folder or external drive" is just the browser's own save dialog: this
streams a zip through the admin app the same way app/guest/app.py's api_zip
and app/export_import.py's export_event_zip do, and the browser lets the
organiser save it wherever they like, including a mounted external drive --
no server-side folder picker needed. Unlike those two, this is every event on
the install, not one -- the point is "move this whole laptop's data," not
"move one event" (that's app/export_import.py).
"""
from __future__ import annotations

import io
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from . import migrate


def _backup_sqlite_bytes() -> bytes:
    """The real SQLite online backup API (sqlite3.Connection.backup) docs/15 asks
    for -- not a checkpoint-and-copy like app/migrate.py's backup_database (that
    one runs from a cold process before app.db even opens a connection, a
    different constraint; this one runs from the live admin app, where the main
    process's own connection may be mid-write, which the online backup API
    handles safely and a raw file copy would not)."""
    db_path = migrate.sqlite_path()
    if db_path is None or not db_path.exists():
        return b""
    source = sqlite3.connect(str(db_path))
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir) / "backup.db"
            dest = sqlite3.connect(str(tmp_path))
            try:
                source.backup(dest)
            finally:
                dest.close()
            return tmp_path.read_bytes()
    finally:
        source.close()


def backup_zip_stream(photos_dir: Path):
    """Generator yielding zip bytes chunks: the live database plus every event's
    photo and branding files under `photos_dir`. Streaming convention matches
    app/guest/app.py's api_zip -- one open ZipFile over a growing BytesIO,
    flushed after each entry, ZIP_STORED since JPEGs don't compress further."""
    db_bytes = _backup_sqlite_bytes()

    buf = io.BytesIO()
    pos = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        if db_bytes:
            z.writestr("snapmatch.db", db_bytes)
            buf.seek(pos)
            chunk = buf.read()
            pos = buf.tell()
            if chunk:
                yield chunk

        if photos_dir.exists():
            for path in sorted(photos_dir.rglob("*")):
                if not path.is_file():
                    continue
                rel = path.relative_to(photos_dir)
                z.writestr(f"photos/{rel.as_posix()}", path.read_bytes())
                buf.seek(pos)
                chunk = buf.read()
                pos = buf.tell()
                if chunk:
                    yield chunk

    buf.seek(pos)
    tail = buf.read()
    if tail:
        yield tail
