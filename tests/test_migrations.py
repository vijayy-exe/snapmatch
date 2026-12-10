"""Migrating an old (v1 draft) database to the current schema must work and keep data."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLD_REVISION = "87d9d1243168"  # baseline: v1 draft schema


def _alembic(args: list[str], data_dir: Path) -> None:
    env = {"SNAP_DATA_DIR": str(data_dir), "SNAP_DATABASE_URL": f"sqlite:///{data_dir / 'snapmatch.db'}",
          "PATH": __import__("os").environ["PATH"]}
    # Run alembic through the interpreter running the tests, not a bare `alembic` on PATH:
    # the latter only resolves when the venv happens to be activated, so the same code
    # passed under `source .venv/bin/activate && pytest` and failed under
    # `.venv/bin/python -m pytest`.
    subprocess.run([sys.executable, "-m", "alembic", *args],
                   cwd=ROOT, env=env, check=True, capture_output=True, text=True)


def test_migration_from_old_database_preserves_data(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _alembic(["upgrade", OLD_REVISION], data_dir)

    db_path = data_dir / "snapmatch.db"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO photographers (id, email, name, password_hash, created_at) "
        "VALUES (1, 'photog@test.com', 'Test Photographer', 'scrypt$abc$def', '2026-11-01 10:00:00')"
    )
    conn.execute(
        "INSERT INTO events (id, owner_id, name, event_date, code, match_threshold, retention_days, "
        "guests_open, created_at) VALUES (1, 1, 'Test Wedding', '2027-01-27', 'ABC123xyz', 0.55, 60, 1, "
        "'2026-11-01 10:05:00')"
    )
    conn.execute(
        "INSERT INTO guests (id, event_id, email, embedding, token, consent_text_version, consented_at, "
        "created_at) VALUES (1, 1, 'guest@test.com', x'0000', 'tok123', 'v1', '2026-11-02 10:00:00', "
        "'2026-11-02 10:00:00')"
    )
    conn.commit()
    conn.close()

    _alembic(["upgrade", "head"], data_dir)

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    organiser = conn.execute("SELECT * FROM organiser WHERE id = 1").fetchone()
    assert organiser["name"] == "Test Photographer"
    assert organiser["password_hash"] == "scrypt$abc$def"

    event = conn.execute("SELECT * FROM events WHERE id = 1").fetchone()
    assert event["name"] == "Test Wedding"
    assert event["public_id"] == "ABC123xyz"  # renamed from "code", value preserved
    assert event["status"] == "draft"
    assert event["accent_color"] == "#7A4E2D"
    assert event["watch_folder"] == ""  # T6

    guest = conn.execute("SELECT * FROM guests WHERE id = 1").fetchone()
    assert guest["email"] == "guest@test.com"
    assert guest["email_opt_in"] == 0

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "photographers" not in tables
    assert "settings" in tables

    photo_cols = {r[1] for r in conn.execute("PRAGMA table_info(photos)")}
    assert "hidden" in photo_cols
    conn.close()


def test_migration_on_a_fresh_database_also_works(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _alembic(["upgrade", "head"], data_dir)
    conn = sqlite3.connect(data_dir / "snapmatch.db")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"organiser", "events", "photos", "faces", "guests", "matches", "settings"} <= tables
    conn.close()
