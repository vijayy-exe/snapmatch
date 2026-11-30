"""Database models. SQLite for local dev; set SNAP_DATABASE_URL to Postgres in production."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint,
                        create_engine, DateTime)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from .config import settings


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_token() -> str:
    return secrets.token_urlsafe(24)


class Base(DeclarativeBase):
    pass


class Photographer(Base):
    __tablename__ = "photographers"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    events: Mapped[list[Event]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("photographers.id"))
    name: Mapped[str] = mapped_column(String(200))
    event_date: Mapped[str] = mapped_column(String(20), default="")
    # Public code printed in the QR. Random so events cannot be guessed.
    code: Mapped[str] = mapped_column(String(40), unique=True, default=lambda: secrets.token_urlsafe(8))
    match_threshold: Mapped[float] = mapped_column(Float, default=lambda: settings.match_threshold)
    retention_days: Mapped[int] = mapped_column(Integer, default=lambda: settings.default_retention_days)
    guests_open: Mapped[bool] = mapped_column(default=True)
    # Guest uploads (docs/09-guest-uploads.md)
    guest_uploads: Mapped[bool] = mapped_column(default=True)
    guest_uploads_need_approval: Mapped[bool] = mapped_column(default=False)
    shared_album: Mapped[bool] = mapped_column(default=False)
    guest_upload_limit: Mapped[int] = mapped_column(Integer, default=100)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    owner: Mapped[Photographer] = relationship(back_populates="events")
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
    sha1: Mapped[str] = mapped_column(String(40), default="", index=True)  # of the original file bytes, for import dedupe
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed
    error: Mapped[str] = mapped_column(Text, default="")
    face_count: Mapped[int] = mapped_column(Integer, default=0)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    # Guest uploads (docs/09-guest-uploads.md)
    source: Mapped[str] = mapped_column(String(20), default="photographer")  # photographer | guest
    uploader_guest_id: Mapped[int | None] = mapped_column(ForeignKey("guests.id"), nullable=True, index=True)
    approved: Mapped[bool] = mapped_column(default=True)  # guest uploads may start False, see guest_uploads_need_approval
    phash: Mapped[str] = mapped_column(String(20), default="")  # dHash, for duplicate guest uploads
    reported: Mapped[bool] = mapped_column(default=False)  # hidden for everyone until reviewed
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
    __table_args__ = (UniqueConstraint("event_id", "email"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), index=True)
    email: Mapped[str] = mapped_column(String(255))
    # Only the face vector is kept. The selfie image itself is never written to disk.
    embedding: Mapped[bytes] = mapped_column(LargeBinary)
    token: Mapped[str] = mapped_column(String(64), unique=True, default=new_token)
    consent_text_version: Mapped[str] = mapped_column(String(20))
    consented_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    upload_blocked: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    event: Mapped[Event] = relationship(back_populates="guests")
    matches: Mapped[list[Match]] = relationship(back_populates="guest", cascade="all, delete-orphan")
    # Read-only: deleting a guest does not touch their uploads (see /g/{token}/delete,
    # which asks first and deletes them itself when the guest says yes).
    uploaded_photos: Mapped[list[Photo]] = relationship(foreign_keys="Photo.uploader_guest_id", viewonly=True)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("guest_id", "photo_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), index=True)
    distance: Mapped[float] = mapped_column(Float)
    notified: Mapped[bool] = mapped_column(default=False)
    hidden: Mapped[bool] = mapped_column(default=False)  # guest said "not me"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    guest: Mapped[Guest] = relationship(back_populates="matches")
    photo: Mapped[Photo] = relationship(back_populates="matches")


class Report(Base):
    """A guest flagging a photo (theirs or someone else's) as something to take down."""
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), index=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), index=True)
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MailCounter(Base):
    """One row per calendar day (UTC), counting real SMTP sends for SNAP_MAIL_DAILY_CAP."""
    __tablename__ = "mail_counters"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # YYYY-MM-DD
    sent: Mapped[int] = mapped_column(Integer, default=0)


_connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

if settings.database_url.startswith("sqlite"):
    from sqlalchemy import event as _sa_event

    @_sa_event.listens_for(engine, "connect")
    def _set_sqlite_wal(dbapi_connection, _):
        # WAL mode lets the CLI (import-folder, process, stats) touch the database
        # at the same time as the running server, without "database is locked" errors.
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
