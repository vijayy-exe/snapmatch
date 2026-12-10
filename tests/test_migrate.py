"""app.migrate: the packaged launcher's "back up, then migrate" step (docs/15 one click
start step 1). Separate from test_migrations.py, which exercises the raw `alembic`
CLI directly -- this exercises the Python functions app.launcher actually calls.

`backup_database`/`sqlite_path` only touch files, so they are tested in-process with
`settings` monkeypatched. `migrate_with_backup` also calls `db.init_db()`, and
`app.db.engine` is built from `settings.database_url` once at import time -- a later
monkeypatch of `settings.database_url` would not actually redirect that already-built
engine, so (same as test_migrations.py) that path runs in a fresh subprocess instead,
where the env vars are set before anything imports `app.db`.
"""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app import migrate

ROOT = Path(__file__).resolve().parent.parent
OLD_REVISION = "87d9d1243168"  # same v1-draft baseline test_migrations.py seeds


def _run(code: str, data_dir: Path) -> None:
    env = {**os.environ, "SNAP_DATA_DIR": str(data_dir),
           "SNAP_DATABASE_URL": f"sqlite:///{data_dir / 'snapmatch.db'}"}
    subprocess.run([sys.executable, "-c", code],
                   cwd=ROOT, env=env, check=True, capture_output=True, text=True)


def _alembic(args: list[str], data_dir: Path) -> None:
    env = {**os.environ, "SNAP_DATA_DIR": str(data_dir),
           "SNAP_DATABASE_URL": f"sqlite:///{data_dir / 'snapmatch.db'}"}
    # See tests/test_migrations.py: invoke alembic through the running interpreter so the
    # suite does not depend on whether the venv is activated.
    subprocess.run([sys.executable, "-m", "alembic", *args],
                   cwd=ROOT, env=env, check=True, capture_output=True, text=True)


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """Point app.config.settings at a throwaway database, for the file-only tests that
    never touch app.db.engine."""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "snapmatch.db"
    monkeypatch.setattr(migrate.settings, "data_dir", data_dir)
    monkeypatch.setattr(migrate.settings, "database_url", f"sqlite:///{db_path}")
    return db_path


def test_sqlite_path_matches_the_configured_database_url(isolated_db):
    assert migrate.sqlite_path() == isolated_db


def test_backup_database_returns_none_when_nothing_exists_yet(isolated_db):
    assert migrate.backup_database("test") is None


def test_backup_database_copies_the_file_and_checkpoints_the_wal(isolated_db):
    # Keep the connection open while backing up, the same way the real app's
    # SQLAlchemy engine holds a persistent connection -- SQLite auto-checkpoints the
    # WAL away once every connection closes, which would make this test pass even if
    # backup_database's own checkpoint call did nothing.
    conn = sqlite3.connect(isolated_db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    assert isolated_db.with_name(isolated_db.name + "-wal").exists()

    backup_path = migrate.backup_database("test")
    conn.close()

    assert backup_path is not None
    assert backup_path.exists()
    assert backup_path.parent == isolated_db.parent
    # The backup is a complete, readable snapshot -- not just a copy of a file whose
    # recent writes are still sitting in a separate -wal file it did not include.
    backup_conn = sqlite3.connect(backup_path)
    assert backup_conn.execute("SELECT x FROM t").fetchone() == (1,)
    backup_conn.close()


def test_backup_database_keeps_only_the_newest_three_backups(isolated_db, monkeypatch):
    # docs/15 "Updates": "Keep the last 3 database backups made before migrations."
    conn = sqlite3.connect(isolated_db)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.commit()
    conn.close()

    stamps = ["20260101-000000", "20260102-000000", "20260103-000000", "20260104-000000", "20260105-000000"]
    for stamp in stamps:
        fake_now = __import__("datetime").datetime.strptime(stamp, "%Y%m%d-%H%M%S")
        monkeypatch.setattr(migrate, "datetime", type("_dt", (), {"now": staticmethod(lambda: fake_now)}))
        migrate.backup_database("test")

    backups = sorted(p.name for p in isolated_db.parent.glob(f"{isolated_db.name}.pre-test-*.bak"))
    assert len(backups) == migrate.BACKUPS_TO_KEEP
    assert backups == [f"{isolated_db.name}.pre-test-{s}.bak" for s in stamps[-3:]]


def test_migrate_with_backup_on_a_fresh_install_creates_every_table(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _run(
        "from app.migrate import migrate_with_backup; "
        "backup = migrate_with_backup(); "
        "assert backup is None, backup",
        data_dir,
    )
    conn = sqlite3.connect(data_dir / "snapmatch.db")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"organiser", "events", "photos", "faces", "guests", "matches", "settings"} <= tables
    conn.close()


def test_migrate_with_backup_on_an_old_database_backs_up_then_upgrades(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "snapmatch.db"
    _alembic(["upgrade", OLD_REVISION], data_dir)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO photographers (id, email, name, password_hash, created_at) "
        "VALUES (1, 'photog@test.com', 'Test', 'scrypt$a$b', '2026-11-01 10:00:00')"
    )
    conn.commit()
    conn.close()

    _run(
        "from app.migrate import migrate_with_backup; "
        "backup = migrate_with_backup(); "
        "assert backup is not None and backup.exists(), backup",
        data_dir,
    )

    backups = list(data_dir.glob("snapmatch.db.pre-launch-migration-*.bak"))
    assert len(backups) == 1
    backup_conn = sqlite3.connect(backups[0])
    backup_tables = {r[0] for r in backup_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "photographers" in backup_tables  # the backup is the pre-migration shape
    backup_conn.close()

    conn = sqlite3.connect(db_path)
    organiser = conn.execute("SELECT name FROM organiser WHERE id = 1").fetchone()
    assert organiser[0] == "Test"
    conn.close()


def test_migrate_with_backup_raises_with_the_recovery_path_on_a_broken_migration(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "snapmatch.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE already_here (x INTEGER)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(migrate.settings, "data_dir", data_dir)
    monkeypatch.setattr(migrate.settings, "database_url", f"sqlite:///{db_path}")
    monkeypatch.setattr(migrate, "upgrade_to_head", lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    with pytest.raises(migrate.MigrateError) as excinfo:
        migrate.migrate_with_backup()

    assert "boom" in str(excinfo.value)
    assert "backup" in str(excinfo.value).lower()
    backups = list(data_dir.glob("snapmatch.db.pre-launch-migration-*.bak"))
    assert len(backups) == 1  # the backup still happened before the failure
