"""CLI: import-folder (with dedupe), process, stats."""
from __future__ import annotations

import hashlib
import shutil

from sqlalchemy import select

from app import matching
from app.cli import cmd_backup, cmd_import_folder, cmd_process, cmd_stats
from app.db import Photo, SessionLocal

from .conftest import FIXTURES, add_photo, make_event, make_photographer


class _Args:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def test_import_folder_is_idempotent(db, tmp_path, capsys):
    owner = make_photographer(db, "cli-owner@test.com")
    event = make_event(db, owner)

    folder = tmp_path / "photos"
    folder.mkdir()
    sub = folder / "batch1"
    sub.mkdir()
    shutil.copy(FIXTURES / "obama.jpg", folder / "obama.jpg")
    shutil.copy(FIXTURES / "biden.jpg", sub / "biden.jpg")
    (folder / "notes.txt").write_text("not an image")

    cmd_import_folder(_Args(event=event.id, folder=str(folder)))
    with SessionLocal() as s:
        photos = s.scalars(select(Photo).where(Photo.event_id == event.id)).all()
    assert len(photos) == 2
    expected = {hashlib.sha1(p.read_bytes()).hexdigest() for p in (folder / "obama.jpg", sub / "biden.jpg")}
    assert {p.sha1 for p in photos} == expected

    # importing the same folder again adds nothing new
    cmd_import_folder(_Args(event=event.id, folder=str(folder)))
    with SessionLocal() as s:
        photos_again = s.scalars(select(Photo).where(Photo.event_id == event.id)).all()
    assert len(photos_again) == 2


def test_process_and_stats(db, tmp_path, capsys):
    owner = make_photographer(db, "cli-owner2@test.com")
    event = make_event(db, owner)

    folder = tmp_path / "photos"
    folder.mkdir()
    shutil.copy(FIXTURES / "obama.jpg", folder / "obama.jpg")
    cmd_import_folder(_Args(event=event.id, folder=str(folder)))

    cmd_process(_Args())
    with SessionLocal() as s:
        photo = s.scalars(select(Photo).where(Photo.event_id == event.id)).one()
    assert photo.status == "done"
    assert photo.face_count >= 1

    capsys.readouterr()
    cmd_stats(_Args(event=event.id))
    out = capsys.readouterr().out
    assert "photos: 1" in out
    assert "faces:" in out


def test_backup_copies_db_and_photos(db, tmp_path):
    owner = make_photographer(db, "backup-owner@test.com")
    event = make_event(db, owner)
    add_photo(db, event, "obama.jpg")

    dest = tmp_path / "backups"
    cmd_backup(_Args(dest=str(dest)))

    db_files = list(dest.glob("snapmatch-*.db"))
    photo_dirs = list(dest.glob("photos-*"))
    assert len(db_files) == 1
    assert len(photo_dirs) == 1
    assert any(photo_dirs[0].rglob("original.jpg"))

    with SessionLocal() as s:
        import sqlite3
        conn = sqlite3.connect(str(db_files[0]))
        count = conn.execute("SELECT COUNT(*) FROM photos WHERE event_id = ?", (event.id,)).fetchone()[0]
        conn.close()
        assert count == 1
