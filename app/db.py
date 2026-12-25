"""Database models. SQLite (WAL mode) for the laptop product; one process writes.

Schema history lives in migrations/ (Alembic). Any schema change here needs a
matching migration -- see migrations/versions/.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import (Boolean, Float, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint, create_engine, DateTime, event as sa_event, inspect)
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
    # "Studio defaults" (docs/13 O1 step 2): the accent a newly created event starts
    # with. The matching logo default is a file, not a column -- see
    # app/storage.py organiser_logo_path().
    default_accent_color: Mapped[str] = mapped_column(String(20), default="#6A1024")
    # False only while docs/13 O1's first-run wizard is still in progress. True by
    # default so every test/tool that builds an Organiser directly (not through the
    # wizard route) gets a profile that behaves as already set up.
    setup_complete: Mapped[bool] = mapped_column(Boolean, default=True)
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
    # Faces between match_threshold and this are "maybe": never shown, only offered
    # as "Is this you?" candidates. Per-event so an organiser who loosens or tightens
    # strictness moves both lines together.
    maybe_threshold: Mapped[float] = mapped_column(
        Float, default=lambda: settings.match_threshold + settings.maybe_gap)
    retention_days: Mapped[int] = mapped_column(Integer, default=lambda: settings.default_retention_days)
    guests_open: Mapped[bool] = mapped_column(Boolean, default=True)
    # docs/17 "Open risk": a PIN printed only on table cards (never the poster),
    # so a QR photo seen away from the venue isn't enough to join. Plain text, not
    # hashed -- it is printed in the open by design, not a secret worth protecting
    # at rest; see app/guest/app.py's rate limit on guessing it.
    pin_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    guest_pin: Mapped[str] = mapped_column(String(10), default="")
    # Branding (docs/12-design-system.md "Branding and white label")
    subtitle: Mapped[str] = mapped_column(String(300), default="")
    accent_color: Mapped[str] = mapped_column(String(20), default="#6A1024")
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

    # Guests may add their own photos (docs/09, docs/13 G9). Off by default: each one waits
    # for the organiser's approval (O7) and is not even searched for faces before that.
    guest_uploads: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def expires_at(self) -> datetime:
        """When the retention purge deletes this event.

        Counted from the event itself, not from the day it was typed in. Counting from
        ``created_at`` alone meant a wedding set up five weeks early with 30 days'
        retention was deleted, photos and printed QR included, before it took place.
        """
        start = self.created_at
        try:
            # End of the event day, so the full number of days follows the event.
            day_after = datetime.strptime(self.event_date, "%Y-%m-%d") + timedelta(days=1)
            start = max(start, day_after)
        except (TypeError, ValueError):
            pass  # no date, or free text: the creation date is all there is
        return start + timedelta(days=self.retention_days)

    @property
    def gallery_closed(self) -> bool:
        """Past the "guests can view until" date (that day itself still counts)."""
        try:
            last = datetime.strptime(self.guest_view_until, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            return False
        return datetime.now().date() > last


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
    # Guest uploads only: waiting | approved | rejected is never stored (a rejected photo
    # is deleted). Everything the organiser adds is approved from the start.
    approval: Mapped[str] = mapped_column(String(20), default="approved", index=True)
    # Which guest added it, so they can see and delete their own uploads. A plain id, not a
    # foreign key: the photo may outlive the guest if they chose to leave it shared.
    uploader_guest_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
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
    # Quality signals from detection. A face below the configured gates is still
    # stored (so it is never silently re-detected or lost) but is never matched --
    # see app/matching.py's _matchable. 0 means "not measured yet": rows written
    # before this column existed, filled in by `python -m app.tools.rescan_faces`.
    height_px: Mapped[int] = mapped_column(Integer, default=0)
    det_score: Mapped[float] = mapped_column(Float, default=0.0)
    sharpness: Mapped[float] = mapped_column(Float, default=0.0)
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
    # Same reason as mail_log: these hold face vectors derived from this guest, so
    # "Delete my data" and the retention purge must take them with the Guest row.
    vectors: Mapped[list["GuestVector"]] = relationship(back_populates="guest", cascade="all, delete-orphan")


class GuestVector(Base):
    """Every face vector known for one guest, not just their original selfie.

    - `selfie`: from the selfie they took (part 2 stores the mean of several frames).
    - `confirmed`: a face from an event photo they said "Me" to. These make matching
      better over the event: the same person in that venue's light, at that angle,
      wearing what they are actually wearing, is a far better reference than one
      selfie taken at the door.
    - `negative`: a face they said "Not me" to. Matching rejects a face that is
      nearer to one of these than to the guest's own vectors, which is what stops a
      sibling's face coming back after it has been dismissed once.

    Still only vectors -- no image is ever stored (CLAUDE.md privacy rule 3).
    """
    __tablename__ = "guest_vectors"
    id: Mapped[int] = mapped_column(primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # selfie | confirmed | negative
    vector: Mapped[bytes] = mapped_column(LargeBinary)
    # Which face this came from, for confirmed/negative. Nullable: a selfie vector has
    # no source face, and the face may later be deleted with its photo.
    source_face_id: Mapped[int | None] = mapped_column(ForeignKey("faces.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    guest: Mapped[Guest] = relationship(back_populates="vectors")


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("guest_id", "photo_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    guest_id: Mapped[int] = mapped_column(ForeignKey("guests.id"), index=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey("photos.id"), index=True)
    distance: Mapped[float] = mapped_column(Float)
    notified: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)  # guest said "not me"
    # "strong" = shown to the guest; "maybe" = past match_threshold but within
    # maybe_threshold, so only offered as an "Is this you?" candidate and never in
    # the gallery, feed, zip or a signed image URL.
    band: Mapped[str] = mapped_column(String(20), default="strong", index=True)
    # The guest themselves said "Me" to this one. Outranks band: a confirmed match is
    # always shown, and a recompute must never drop it.
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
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


class EdgeEvent(Base):
    """An event this laptop holds on the edge (docs/20-edge.md). The owner code lets a
    restored backup on another laptop take the event over on purpose."""
    __tablename__ = "edge_events"
    event_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_code: Mapped[str] = mapped_column(String(64))
    held: Mapped[bool] = mapped_column(Boolean, default=False)
    last_error: Mapped[str] = mapped_column(String(200), default="")
    info_hash: Mapped[str] = mapped_column(String(64), default="")
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class EdgeJob(Base):
    """Every selfie job the edge handed this laptop, and the guest it became, so a job
    leased again after its result was lost never makes a second guest."""
    __tablename__ = "edge_jobs"
    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    guest_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EdgeOutbox(Base):
    """Messages for the edge, written in the same transaction as the change they report,
    then sent (and sent again until the edge says ok). Sending twice is harmless."""
    __tablename__ = "edge_outbox"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    payload: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    tries: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(String(200), default="")


class EdgeUpload(Base):
    """A photo variant (thumb or web) that is on the edge. Uploads resume after a restart."""
    __tablename__ = "edge_uploads"
    photo_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant: Mapped[str] = mapped_column(String(10), primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EdgeGuestSync(Base):
    """What the edge last got for one guest: their match list (hash) and old link."""
    __tablename__ = "edge_guest_sync"
    guest_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(Integer, index=True)
    list_hash: Mapped[str] = mapped_column(String(64), default="")
    token_sent: Mapped[bool] = mapped_column(Boolean, default=False)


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


def schema_drift() -> list[str]:
    """Columns the models declare that the database does not actually have.

    create_all() below creates missing *tables* but never adds a column to a table
    that already exists, and nothing runs Alembic on startup -- so before phase 1
    an existing database silently kept the old `faces`/`matches`/`events` shape and
    would have failed at query time with "no such column", not at startup. This
    turns that into one clear message naming the fix.
    """
    inspector = inspect(engine)
    have = set(inspector.get_table_names())
    missing: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in have:
            continue  # create_all handles a wholly missing table
        actual = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name not in actual:
                missing.append(f"{table.name}.{column.name}")
    return missing


def init_db() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)
    drift = schema_drift()
    if drift:
        raise RuntimeError(
            "This database is missing columns the code expects: "
            + ", ".join(drift)
            + ".\nIt was created before a schema change and needs migrating. If it has "
            "never been under Alembic (no alembic_version table), stamp it at the "
            "revision it actually matches first, then upgrade:\n"
            "    alembic stamp 624c679569db && alembic upgrade head\n"
            "Back the database up first -- it is the only copy of the event's matches."
        )


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
