"""Email sending. With no SMTP host set, mails are saved to data/outbox/*.eml for local testing.
Works with Amazon SES, Resend, Brevo or any SMTP relay.

Real sends (SMTP host set) are capped at SNAP_MAIL_DAILY_CAP per UTC day, using a counter
in the database, and retried with backoff on transient errors. A day's unsent notifications
stay queued (not marked notified) and are picked up again once the cap resets, or on retry.
"""
from __future__ import annotations

import smtplib
import ssl
import time
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage

from sqlalchemy.orm import Session

from . import links
from .config import settings
from .db import MailCounter, SessionLocal

RETRY_DELAYS = (1, 2, 4)  # seconds, for transient SMTP/network errors


class MailCapReached(Exception):
    """Raised instead of sending when SNAP_MAIL_DAILY_CAP would be exceeded today."""


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _record_send(db: Session, today: str) -> None:
    counter = db.get(MailCounter, today)
    if counter and counter.sent >= settings.mail_daily_cap:
        raise MailCapReached(f"Daily email cap of {settings.mail_daily_cap} reached")
    if not counter:
        counter = MailCounter(day=today, sent=0)
        db.add(counter)
    counter.sent += 1


def _check_and_record_send(db: Session | None) -> None:
    """Raise MailCapReached if today's cap is used up, otherwise count this send.

    Reuses the caller's own session when given one (guest_submit, notify_guests),
    instead of opening a second connection -- opening a separate one here deadlocks
    against the caller's own still-open write transaction (self-inflicted "database is
    locked", since SQLite allows only one writer at a time). With no session given (the
    CLI's test-email, with nothing else in flight), it manages a short-lived one itself.
    """
    today = _today()
    if db is not None:
        _record_send(db, today)
        db.flush()
        return
    with SessionLocal() as local_db:
        _record_send(local_db, today)
        local_db.commit()


def _ssl_context() -> ssl.SSLContext:
    # Some Python.org builds on macOS ship with no trusted CA bundle wired up (same issue
    # worked around in scripts/fetch_models.py). Fall back to certifi's bundle if present.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _send_via_smtp(msg: EmailMessage) -> None:
    last_exc: Exception | None = None
    for attempt, delay in enumerate((0, *RETRY_DELAYS)):
        if delay:
            time.sleep(delay)
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
                smtp.starttls(context=_ssl_context())
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
            return
        except (smtplib.SMTPException, OSError) as exc:
            last_exc = exc
    raise last_exc  # type: ignore[misc]


def send_mail(to: str, subject: str, text: str, html: str | None = None, *, db: Session | None = None) -> None:
    msg = EmailMessage()
    msg["From"] = settings.mail_from
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    if not settings.smtp_host:
        settings.outbox_dir.mkdir(parents=True, exist_ok=True)
        name = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}.eml"
        (settings.outbox_dir / name).write_bytes(bytes(msg))
        return
    _check_and_record_send(db)
    _send_via_smtp(msg)


def gallery_url(token: str) -> str:
    return links.gallery_link(token)


def send_confirm(to: str, event_name: str, token: str, found: int, *, db: Session | None = None) -> None:
    url = gallery_url(token)
    found_line = (f"We already found {found} photo{'s' if found != 1 else ''} of you."
                  if found else "We have not found you in any photos yet. We will email you as soon as we do.")
    text = (f"Hi,\n\nYou asked for your photos from {event_name}.\n{found_line}\n\n"
            f"Open your private gallery (this also confirms your email):\n{url}\n\n"
            "Only people with this link can see your gallery. You can delete your data from the gallery page at any time.\n"
            "If you did not ask for this, ignore this email and your data will be deleted with the event.\n")
    html = (f"<p>Hi,</p><p>You asked for your photos from <b>{event_name}</b>.<br>{found_line}</p>"
            f'<p><a href="{url}" style="background:#111;color:#fff;padding:10px 16px;border-radius:6px;'
            f'text-decoration:none">Open my photos</a></p>'
            "<p style='color:#666;font-size:13px'>Only people with this link can see your gallery. "
            "You can delete your data from the gallery page at any time. If you did not ask for this, ignore this email.</p>")
    send_mail(to, f"Your photos from {event_name}", text, html, db=db)


def send_new_photos(to: str, event_name: str, token: str, count: int, *, db: Session | None = None) -> None:
    url = gallery_url(token)
    text = f"Hi,\n\n{count} new photo{'s' if count != 1 else ''} of you from {event_name} just arrived.\n\n{url}\n"
    html = (f"<p>Hi,</p><p>{count} new photo{'s' if count != 1 else ''} of you from <b>{event_name}</b> just arrived.</p>"
            f'<p><a href="{url}">See them here</a></p>')
    send_mail(to, f"New photos from {event_name}", text, html, db=db)
