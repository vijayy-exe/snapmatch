"""T6 required tests: import-from-folder dedupe and watch-folder (BUILD_PLAN T6:
"Tests for import dedupe and watch folder")."""
from __future__ import annotations

from pathlib import Path

from app import importing, matching
from app.db import Photo

from .conftest import FIXTURES, make_event, make_organiser


def test_import_from_folder_skips_duplicates_by_content(db, tmp_path):
    make_organiser(db)
    event = make_event(db)

    data = (FIXTURES / "obama2.jpg").read_bytes()
    (tmp_path / "a.jpg").write_bytes(data)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "a-copy.jpg").write_bytes(data)  # same bytes, different name/location
    (sub / "different.jpg").write_bytes((FIXTURES / "two_people.jpg").read_bytes())

    result = importing.import_from_folder(db, event, str(tmp_path))
    assert result == {"saved": 2, "duplicate": 1, "invalid": 0}
    assert db.query(Photo).filter(Photo.event_id == event.id).count() == 2

    # running the same import again finds everything already there
    result2 = importing.import_from_folder(db, event, str(tmp_path))
    assert result2 == {"saved": 0, "duplicate": 3, "invalid": 0}
    assert db.query(Photo).filter(Photo.event_id == event.id).count() == 2


def test_import_from_folder_recurses_and_rejects_non_images(db, tmp_path):
    make_organiser(db)
    event = make_event(db)
    (tmp_path / "notes.txt").write_text("not a photo")
    (tmp_path / "broken.jpg").write_bytes(b"not actually a jpeg")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    (deep / "real.jpg").write_bytes((FIXTURES / "obama2.jpg").read_bytes())

    result = importing.import_from_folder(db, event, str(tmp_path))
    assert result["saved"] == 1  # only real.jpg; notes.txt is skipped by extension, not counted as invalid
    assert result["invalid"] == 1  # broken.jpg


def test_import_from_folder_reports_error_for_missing_path(db):
    make_organiser(db)
    event = make_event(db)
    result = importing.import_from_folder(db, event, "/no/such/folder/anywhere")
    assert result["error"] == "not_a_folder"


def test_watch_folder_imports_new_files_and_skips_already_seen(db, tmp_path):
    make_organiser(db)
    event = make_event(db, watch_folder=str(tmp_path))
    data = (FIXTURES / "obama2.jpg").read_bytes()
    (tmp_path / "one.jpg").write_bytes(data)

    assert matching.scan_watch_folders(db) == 1
    assert matching.scan_watch_folders(db) == 0  # re-scan, nothing new

    (tmp_path / "two.jpg").write_bytes((FIXTURES / "two_people.jpg").read_bytes())
    assert matching.scan_watch_folders(db) == 1
    assert db.query(Photo).filter(Photo.event_id == event.id, Photo.source == "watch_folder").count() == 2


def test_watch_folder_off_by_default_is_never_scanned(db, tmp_path):
    make_organiser(db)
    event = make_event(db)  # watch_folder left at its default ("")
    (tmp_path / "one.jpg").write_bytes((FIXTURES / "obama2.jpg").read_bytes())
    assert matching.scan_watch_folders(db) == 0
    assert db.query(Photo).filter(Photo.event_id == event.id).count() == 0
