"""Imports stop before the disk fills, and pick up the rest later (24 Dec 2026)."""
from __future__ import annotations

from app import importing
from tests.conftest import FIXTURES, make_event, make_organiser


def test_folder_import_stops_when_the_disk_is_nearly_full_and_resumes(db, tmp_path, monkeypatch):
    make_organiser(db)
    event = make_event(db)
    db.commit()
    folder = tmp_path / "card"
    folder.mkdir()
    for name in ("obama.jpg", "biden.jpg"):
        (folder / name).write_bytes((FIXTURES / name).read_bytes())
    monkeypatch.setattr(importing, "disk_has_room", lambda: False)
    first = importing.import_from_folder(db, event, str(folder))
    assert first["error"] == "disk_full" and first["saved"] == 0
    monkeypatch.setattr(importing, "disk_has_room", lambda: True)
    second = importing.import_from_folder(db, event, str(folder))
    assert second["saved"] == 2 and "error" not in second


def test_disk_full_reason_is_plain_words(admin_client, db):
    make_organiser(db)
    event = make_event(db)
    db.commit()
    page = admin_client.get(f"/dashboard/events/{event.id}/photos?error=disk_full").text
    assert "disk is nearly full" in page
