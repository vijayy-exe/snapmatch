"""Back up the database and run Alembic migrations automatically (docs/15 "One click
start" step 1: "run database migrations, taking a backup copy of the database first").

Only `app.launcher` calls this. `app.run` (the source-checkout dev entry point used for
the live wedding event right now) keeps its existing behaviour -- `db.init_db()` only
*detects* drift and tells a human to run Alembic by hand -- unchanged, so this does not
touch how the live event already starts. Automatic migration is for the packaged app,
where there is no developer at a terminal to read that message.
"""
from __future__ import annotations

import logging
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from alembic.config import Config

from . import db
from .config import settings

log = logging.getLogger("snapmatch.migrate")

REPO_ROOT = Path(__file__).resolve().parent.parent


class MigrateError(RuntimeError):
    pass


def sqlite_path() -> Path | None:
    """The on-disk file behind ``settings.database_url``, or ``None`` if it is not a
    plain sqlite file URL (nothing else is supported by this project -- CLAUDE.md s6 --
    but a caller should not crash on a value it did not expect)."""
    parsed = urlsplit(settings.database_url)
    if parsed.scheme != "sqlite":
        return None
    # sqlite:///relative/path (3 slashes) parses to path="/relative/path"; this
    # project always uses an absolute data_dir, so the URL has 4 slashes
    # (sqlite:// + the path's own leading /), which urlsplit returns as a
    # doubled leading slash ("//absolute/path") since there is no netloc to
    # absorb the extra one -- strip exactly one to get the real path back.
    path = parsed.path
    if path.startswith("//"):
        path = path[1:]
    return Path(path)


BACKUPS_TO_KEEP = 3  # docs/15 "Updates": "Keep the last 3 database backups made before migrations."


def _prune_old_backups(path: Path, reason: str, keep: int = BACKUPS_TO_KEEP) -> None:
    # The timestamp format (%Y%m%d-%H%M%S) sorts lexically the same as chronologically,
    # so a plain name sort is enough -- no need to parse each filename back into a date.
    backups = sorted(path.parent.glob(f"{path.name}.pre-{reason}-*.bak"))
    for stale in backups[:-keep]:
        stale.unlink(missing_ok=True)
        log.info("pruned old backup %s", stale)


def backup_database(reason: str) -> Path | None:
    """Checkpoint the WAL into the main file, then copy it to a timestamped backup next
    to it. Returns the backup path, or ``None`` if there is no database file yet (a
    first-ever run has nothing to back up). Keeps only the newest BACKUPS_TO_KEEP
    backups for this `reason`, pruning older ones."""
    path = sqlite_path()
    if path is None or not path.exists():
        return None
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.commit()
    finally:
        connection.close()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = path.with_name(f"{path.name}.pre-{reason}-{stamp}.bak")
    shutil.copy2(path, backup_path)
    log.info("database backed up to %s", backup_path)
    _prune_old_backups(path, reason)
    return backup_path


def _alembic_config() -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.attributes["configure_logging"] = False
    return config


def upgrade_to_head() -> None:
    """Runs ``alembic upgrade head`` in-process against whatever database
    ``settings.database_url`` currently points at (``migrations/env.py`` already reads
    that setting, not a fixed value, so this targets the real app database)."""
    from alembic import command

    command.upgrade(_alembic_config(), "head")


def _tables_and_revision(path: Path) -> tuple[set[str], str | None]:
    connection = sqlite3.connect(str(path))
    try:
        tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        revision = None
        if "alembic_version" in tables:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            revision = row[0] if row else None
        return tables, revision
    finally:
        connection.close()


def ensure_schema() -> Path | None:
    """Bring the database up to date for ``python -m app.run``. Returns the backup made
    first, or None when nothing had to change.

    Running from source is how the wedding runs, and until now it only *reported* a
    missing column and refused to start, asking for Alembic commands at a terminal. A
    code update shortly before an event must not be able to leave the app unable to open.
    """
    from alembic import command
    from alembic.script import ScriptDirectory

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    path = sqlite_path()
    config = _alembic_config()
    head = ScriptDirectory.from_config(config).get_current_head()
    if path is None or not path.exists():
        db.init_db()
        command.stamp(config, "head")
        return None
    tables, revision = _tables_and_revision(path)
    if revision == head:
        db.init_db()
        return None
    if revision is None and "events" in tables:
        # Made by an earlier `python -m app.run`, which created tables without recording
        # a version. Its shape says which version it is.
        missing = db.schema_drift()
        if not missing:
            db.init_db()
            command.stamp(config, "head")
            return None
        if set(missing) <= {"events.guest_uploads", "photos.approval", "photos.uploader_guest_id"}:
            command.stamp(config, "cdb7c88d0e10")
        else:
            db.init_db()  # raises with the by-hand instructions
    return migrate_with_backup()


def migrate_with_backup() -> Path | None:
    """The full step 1 sequence: create the data folder, back up whatever database is
    already there, then bring it to the latest schema. Safe to call on a brand new
    install (nothing to back up, migrations create everything from scratch) and safe to
    call every launch (Alembic no-ops once the database is already at head)."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_database("launch-migration")
    try:
        upgrade_to_head()
    except Exception as exc:  # re-raised below with the recovery path spelled out
        message = f"Database migration failed: {exc}"
        if backup_path:
            message += f"\nThe pre-migration backup is at {backup_path} -- restore it and ask for help before trying again."
        raise MigrateError(message) from exc
    db.init_db()
    return backup_path
