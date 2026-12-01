"""Database models. SQLite (WAL mode) for the laptop product; one process writes.

Schema history lives in migrations/ (Alembic). Any schema change here needs a
matching migration -- see migrations/versions/.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint, create_engine, DateTime, event as sa_event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_token() -> str:
    return secrets.token_urlsafe(24)


class Base(DeclarativeBase):
    pass


class Organiser(Base):
    """A single local profile per install -- no public signup (doc 11: 'One local organiser
    profile and an optional dashboard password'). id is always 1."""
    __tablename__ = "organiser"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    # Unset (None) means the admin app needs no password to open -- true by default, since
    # admin never leaves 127.0.0.1. Set one for a shared/public laptop.
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    event_date: Mapped[str] = mapped_column(String(20), default="")
    # Public id printed in the QR and used in guest links. Random so events cannot be guessed.
    # Was "code" in the v1 draft; renamed per docs/11 data model table.
    public_id: Mapped[str] = mapped_column(String(40), unique=True, default=lambda: secrets.token_urlsafe(8))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | live | closed | archived
    match_threshold: Mapped[float] = mapped_column(Float, default=lambda: settings.match_threshold)
    retention_days: Mapped[int] = mapped_column(Integer, default=lambda: settings.default_retention_days)
    guests_open: Mapped[bool] = mapped_column(Boolean, default=True)
    # Branding (docs/12-design-system.md "Branding and white label")
    subtitle: Mapped[str] = mapped_column(String(300), default="")
    accent_color: Mapped[str] = mapped_column(String(20), default="#7A4E2D")
    cover_photo: Mapped[str] = mapped_column(String(300), default="")  # storage key, empty = none
    logo: Mapped[str] = mapped_column(String(300), default="")  # storage key, empty = none
    welcome_line: Mapped[str] = mapped_column(Text, default="Take a selfie to see every photo you are in.")
    tamil_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    show_branding_footer: Mapped[bool] = mapped_column(Boolean, default=True)
    # Delivery (docs/14-guest-delivery.md: in-app gallery is the default; email is an extra)
    delivery_email: Mapped[bool] = mapped_column(Boolean, default=False)
    guest_zip_size: Mapped[str] = mapped_column(String(20), default="web")  # web | original
    guest_view_until: Mapped[str] = mapped_column(String(20), default="")  # ISO date, empty = unset
    # O5 "Watch a folder" (docs/13): empty = off, otherwise a directory the worker
    # re-scans every 10s for new files (card dumps, tethered shooting).
    watch_folder: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    photos: Mapped[list[Photo]] = relationship(back_populates="event", cascade="all, delete-orphan")
    guests: Mapped[list[Guest]] = relationship(back_populates="event", cascade="all, delete-orphan")

    @property
    def expires_at(self) -> datetime:
        return self.created_at + timedelta(days=self.retention_days)


class Photo(Base):
    __tablename__ = "photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    original_name: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(300))  # folder name under photos/<event>/
    sha1: Mapped[str] = mapped_column(String(40), default="", index=True)  # dedupe on import
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed
    error: Mapped[str] = mapped_column(Text, default="")
    face_count: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(20), default="photographer")  # photographer | guest | watch_folder
    # Organiser-side "hide" (O5 bulk actions, docs/13): hides this photo from every
    # guest entirely, distinct from a guest's own per-match "Not me" (Match.hidden).
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    # Increasing per-event cursor for the guest feed API (docs/14). Populated starting the
    # feed API work (T5) -- 0 until then, not yet meaningful to query against.
    seq: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event: Mapped[Event] = relationship(back_populates="photos")
    faces: Mapped[list[Face]] = relationship(back_populates="photo", cascade="all, delete-orphan")
    matches: Mapped[list[Match]] = relationship(back_populates="photo", cascade="all, delete-orphan")


class Face(Base):
    __tablename__ = "faces"
    id: Mapped[int] = mapped_column(primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), index=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)  # denormalised for fast lookup
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # float32 vector
    box: Mapped[str] = mapped_column(String(60))  # "left,top,right,bottom" in original pixels
    photo: Mapped[Photo] = relationship(back_populates="faces")


class Guest(Base):
    __tablename__ = "guests"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    # Nullable and no longer unique per event (docs/11): a gallery is identified by its
    # token, not an email. Email is now an optional extra (docs/14 "Email as an optional extra").
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    email_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)
    # Only the face vector is kept. The selfie image itself is never written to disk.
    embedding: Mapped[bytes] = mapped_column(LargeBinary)
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    consent_text_version: Mapped[str] = mapped_column(String(20))
    consented_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event: Mapped[Event] = relationship(back_populates="guests")
    matches: Mapped[list[Match]] = relationship(back_populates="guest", cascade="all, delete-orphan")
    # MailLog.to_email is a copy of this guest's email address -- cascading here
    # is what makes "Delete my data" (docs/14) actually remove every trace of it,
    # not just the Guest row itself.
    mail_log: Mapped[list["MailLog"]] = relationship(back_populates="guest", cascade="all, delete-orphan")


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("guest_id", "photo_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), index=True)
    distance: Mapped[float] = mapped_column(Float)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # guest said "not me"
    # Increasing per-event cursor, same purpose and caveat as Photo.seq above.
    seq: Mapped[int] = mapped_column(Integer, default=0, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    guest: Mapped[Guest] = relationship(back_populates="matches")
    photo: Mapped[Photo] = relationship(back_populates="matches")


class MailLog(Base):
    """One row per email actually sent (docs/14 "Email as an optional extra"):
    backs the daily send cap (count rows from the last 24h) and stops the
    "gallery closes soon" reminder from going out more than once per guest."""
    __tablename__ = "mail_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    guest_id: Mapped[int | None] = mapped_column(ForeignKey("guests.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # confirm | new_photos | reminder | test
    to_email: Mapped[str] = mapped_column(String(255))
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    guest: Mapped["Guest | None"] = relationship(back_populates="mail_log")


class Setting(Base):
    """Key-value store for install-level config: install_id, relay secret, ports,
    update channel, licence. Not event data -- survives event deletion."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


def get_setting(db, key: str, default: str = "") -> str:
    row = db.get(Setting, key)
    return row.value if row else default


def set_setting(db, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row:
        row.value = value
    else:
        db.add(Setting(key=key, value=value))


_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

if settings.database_url.startswith("sqlite"):
    @sa_event.listens_for(engine, "connect")
    def _set_sqlite_wal(dbapi_connection, _):
        # WAL mode: the admin app, guest app and face pool workers all touch the same
        # database file without "database is locked" errors (one writer at a time, many
        # readers). See docs/11 architecture rule 4.
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def init_db() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
