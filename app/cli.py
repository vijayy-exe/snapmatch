"""Command line tools for SnapMatch, for use alongside the running server.

    python -m app.cli import-folder --event <event id> <folder>
    python -m app.cli process
    python -m app.cli stats --event <event id>
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from . import mailer, storage
from .config import settings
from .db import Event, Photo, SessionLocal, init_db
from .matching import event_stats, process_pending

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _get_event(db, event_id: int) -> Event:
    event = db.get(Event, event_id)
    if not event:
        print(f"No event with id {event_id}", file=sys.stderr)
        sys.exit(1)
    return event


def cmd_import_folder(args: argparse.Namespace) -> None:
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"Not a folder: {folder}", file=sys.stderr)
        sys.exit(1)

    init_db()
    with SessionLocal() as db:
        event = _get_event(db, args.event)
        known = set(db.scalars(select(Photo.sha1).where(Photo.event_id == event.id, Photo.sha1 != "")).all())

        files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)
        imported = skipped = errors = 0
        for i, path in enumerate(files, 1):
            data = path.read_bytes()
            digest = hashlib.sha1(data).hexdigest()
            if digest in known:
                skipped += 1
            else:
                try:
                    key, w, h = storage.save_photo(event.id, data)
                except ValueError:
                    print(f"  skip (not an image): {path}")
                    errors += 1
                else:
                    db.add(Photo(event_id=event.id, original_name=path.name[:300], storage_key=key,
                                sha1=digest, width=w, height=h))
                    known.add(digest)
                    imported += 1
            if i % 50 == 0 or i == len(files):
                print(f"  {i}/{len(files)} files checked ({imported} imported, {skipped} already imported, {errors} errors)")
                db.commit()
        db.commit()
        print(f"Done. {imported} imported, {skipped} already imported, {errors} errors.")


def cmd_process(args: argparse.Namespace) -> None:
    init_db()
    with SessionLocal() as db:
        total = 0
        while True:
            n = process_pending(db, limit=20)
            if n == 0:
                break
            total += n
            print(f"  processed {total} photos so far")
        print(f"Done. {total} photos processed.")


def cmd_stats(args: argparse.Namespace) -> None:
    init_db()
    with SessionLocal() as db:
        event = _get_event(db, args.event)
        stats = event_stats(db, event)
        print(f"Event: {event.name} (id {event.id})")
        for key, value in stats.items():
            print(f"  {key}: {value}")


def cmd_test_email(args: argparse.Namespace) -> None:
    print(f"Sending a test email to {args.address} via {settings.smtp_host or 'the local outbox (no SNAP_SMTP_HOST set)'}...")
    try:
        mailer.send_mail(args.address, "SnapMatch test email",
                         "This is a test email from SnapMatch. If you can read this, SMTP is set up correctly.")
    except mailer.MailCapReached:
        print("Not sent: today's SNAP_MAIL_DAILY_CAP has already been used up.", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to send: {exc}", file=sys.stderr)
        sys.exit(1)
    print("Sent." if settings.smtp_host else f"Wrote to {settings.outbox_dir} (set SNAP_SMTP_HOST to send for real).")


def cmd_backup(args: argparse.Namespace) -> None:
    if not settings.database_url.startswith("sqlite"):
        print("backup only knows how to copy a SQLite database; this deployment uses something else.",
              file=sys.stderr)
        sys.exit(1)
    db_path = settings.database_url.removeprefix("sqlite:///")
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    # The sqlite3 backup API takes a consistent snapshot even while the server
    # is writing to the live database, unlike a plain file copy.
    db_dest = dest / f"snapmatch-{stamp}.db"
    src_conn = sqlite3.connect(db_path)
    dst_conn = sqlite3.connect(str(db_dest))
    with dst_conn:
        src_conn.backup(dst_conn)
    src_conn.close()
    dst_conn.close()
    print(f"Database backed up to {db_dest}")

    if settings.photos_dir.exists():
        photos_dest = dest / f"photos-{stamp}"
        shutil.copytree(settings.photos_dir, photos_dest)
        print(f"Photos backed up to {photos_dest}")
    else:
        print("No photos directory yet, nothing to copy.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_import = sub.add_parser("import-folder", help="Import every photo in a folder, recursively")
    p_import.add_argument("--event", type=int, required=True)
    p_import.add_argument("folder")
    p_import.set_defaults(func=cmd_import_folder)

    p_process = sub.add_parser("process", help="Run the matching worker once, in the foreground")
    p_process.set_defaults(func=cmd_process)

    p_stats = sub.add_parser("stats", help="Show counts for one event")
    p_stats.add_argument("--event", type=int, required=True)
    p_stats.set_defaults(func=cmd_stats)

    p_test_email = sub.add_parser("test-email", help="Send a one-off test email")
    p_test_email.add_argument("address")
    p_test_email.set_defaults(func=cmd_test_email)

    p_backup = sub.add_parser("backup", help="Copy the database (safely, while the server runs) and all photos")
    p_backup.add_argument("dest")
    p_backup.set_defaults(func=cmd_backup)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
