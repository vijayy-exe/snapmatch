"""Email sending (docs/14 "Email as an optional extra"). With no SMTP host
configured, mails are saved to data/outbox/*.eml for local testing. Works with
Amazon SES, Resend, Brevo, Gmail (with an app password) or any SMTP relay.

SMTP settings live in the Setting table (O9), not just env vars, so the
organiser can paste in a Gmail app password from the dashboard without editing
.env or restarting -- env vars (app/config.py) are only the fallback default.
"""
from __future__ import annotations

import hashlib
import hmac
import smtplib
import ssl
import time
import uuid
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import links
from .color import accent_tokens
from .config import settings
from .db import Event, Guest, MailLog, get_setting, set_setting, utcnow

DEFAULT_DAILY_CAP = 400
SMTP_SETTING_KEYS = ("smtp_host", "smtp_port", "smtp_user", "smtp_password", "mail_from", "mail_daily_cap")


def get_smtp_config(db: Session) -> dict:
    return {
        "host": get_setting(db, "smtp_host", settings.smtp_host),
        "port": int(get_setting(db, "smtp_port", str(settings.smtp_port)) or settings.smtp_port),
        "user": get_setting(db, "smtp_user", settings.smtp_user),
        "password": get_setting(db, "smtp_password", settings.smtp_password),
        "mail_from": get_setting(db, "mail_from", settings.mail_from),
        "daily_cap": int(get_setting(db, "mail_daily_cap", str(DEFAULT_DAILY_CAP)) or DEFAULT_DAILY_CAP),
    }


def set_smtp_config(db: Session, *, host: str, port: int, user: str, password: str,
                    mail_from: str, daily_cap: int) -> None:
    set_setting(db, "smtp_host", host.strip())
    set_setting(db, "smtp_port", str(port))
    set_setting(db, "smtp_user", user.strip())
    if password:  # blank in the form means "leave the saved password alone"
        set_setting(db, "smtp_password", password)
    set_setting(db, "mail_from", mail_from.strip())
    set_setting(db, "mail_daily_cap", str(max(1, daily_cap)))


def send_mail(db: Session, to: str, subject: str, text: str, html: str | None = None) -> None:
    cfg = get_smtp_config(db)
    msg = EmailMessage()
    msg["From"] = cfg["mail_from"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    if not cfg["host"]:
        settings.outbox_dir.mkdir(parents=True, exist_ok=True)
        name = f"{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}.eml"
        (settings.outbox_dir / name).write_bytes(bytes(msg))
        return
    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if cfg["user"]:
            smtp.login(cfg["user"], cfg["password"])
        smtp.send_message(msg)


# ---------- daily cap ----------
def sent_in_last_24h(db: Session) -> int:
    since = utcnow() - timedelta(hours=24)
    return db.scalar(select(func.count()).select_from(MailLog).where(MailLog.sent_at >= since)) or 0


def can_send_more_today(db: Session) -> bool:
    return sent_in_last_24h(db) < get_smtp_config(db)["daily_cap"]


def log_sent(db: Session, event_id: int, guest_id: int | None, kind: str, to_email: str) -> None:
    db.add(MailLog(event_id=event_id, guest_id=guest_id, kind=kind, to_email=to_email, sent_at=utcnow()))


def already_sent(db: Session, guest_id: int, kind: str) -> bool:
    return db.scalar(select(MailLog.id).where(MailLog.guest_id == guest_id, MailLog.kind == kind)) is not None


# ---------- one-click stop link (docs/14: "Every email has a one click 'stop emails' link") ----------
def sign_unsubscribe(guest_id: int) -> str:
    return hmac.new(settings.secret_key.encode(), str(guest_id).encode(), hashlib.sha256).hexdigest()[:32]


def verify_unsubscribe(guest_id: int, sig: str) -> bool:
    return hmac.compare_digest(sign_unsubscribe(guest_id), sig)


def unsubscribe_url(guest_id: int) -> str:
    return f"{settings.base_url}/unsubscribe/{guest_id}?s={sign_unsubscribe(guest_id)}"


# ---------- branded templates ----------
def _wrap_html(event: Event, body_html: str, guest_id: int) -> str:
    tokens = accent_tokens(event.accent_color)
    return f"""<div style="font-family:-apple-system,system-ui,sans-serif;max-width:480px;margin:0 auto">
  <div style="height:8px;background:{tokens.accent};border-radius:4px 4px 0 0"></div>
  <div style="padding:24px;border:1px solid #E4DFD8;border-top:none;border-radius:0 0 8px 8px">
    <h1 style="font-size:18px;margin:0 0 4px">{event.name}</h1>
    {body_html}
  </div>
  <p style="color:#999;font-size:11px;text-align:center;margin-top:16px">
    You are getting this because you asked for photos from {event.name}.
    <a href="{unsubscribe_url(guest_id)}" style="color:#999">Stop these emails</a>
  </p>
</div>"""


def _button_html(url: str, label: str, event: Event) -> str:
    tokens = accent_tokens(event.accent_color)
    return (f'<p><a href="{url}" style="background:{tokens.accent};color:{tokens.on_accent};'
           f'padding:10px 20px;border-radius:8px;text-decoration:none;display:inline-block">{label}</a></p>')


def send_confirm(db: Session, guest: Guest, matches_count: int) -> bool:
    """docs/14: "one with the gallery link right away" -- sent the moment a guest
    opts in on G4 or G8, which also confirms the address actually works."""
    if not can_send_more_today(db):
        return False
    event = guest.event
    url = links.gallery_link(guest.token, event.public_id, db)
    found_line = (f"We already found {matches_count} photo{'s' if matches_count != 1 else ''} of you."
                  if matches_count else "No photos of you yet -- we'll email you as they're found.")
    text = f"Hi,\n\nHere is your private gallery link for {event.name}.\n{found_line}\n\n{url}\n"
    html = _wrap_html(event, f"<p>Here is your private gallery link.</p><p>{found_line}</p>{_button_html(url, 'Open my photos', event)}", guest.id)
    send_mail(db, guest.email, f"Your photos from {event.name}", text, html)
    log_sent(db, event.id, guest.id, "confirm", guest.email)
    return True


def send_new_photos(db: Session, guest: Guest, count: int) -> bool:
    if not can_send_more_today(db):
        return False
    event = guest.event
    url = links.gallery_link(guest.token, event.public_id, db)
    text = f"Hi,\n\n{count} new photo{'s' if count != 1 else ''} of you from {event.name} just arrived.\n\n{url}\n"
    html = _wrap_html(event, f"<p>{count} new photo{'s' if count != 1 else ''} of you just arrived.</p>{_button_html(url, 'See them here', event)}", guest.id)
    send_mail(db, guest.email, f"New photos from {event.name}", text, html)
    log_sent(db, event.id, guest.id, "new_photos", guest.email)
    return True


def send_reminder(db: Session, guest: Guest) -> bool:
    """docs/14: "one reminder 3 days before the gallery closes"."""
    if not can_send_more_today(db):
        return False
    event = guest.event
    url = links.gallery_link(guest.token, event.public_id, db)
    text = (f"Hi,\n\nYour gallery for {event.name} closes soon ({event.guest_view_until}). "
           f"Save your photos before then:\n\n{url}\n")
    html = _wrap_html(event, f"<p>Your gallery closes soon ({event.guest_view_until}). Save your photos before then.</p>"
                            f"{_button_html(url, 'Open my photos', event)}", guest.id)
    send_mail(db, guest.email, f"Your {event.name} gallery closes soon", text, html)
    log_sent(db, event.id, guest.id, "reminder", guest.email)
    return True


def send_test(db: Session, to_email: str) -> None:
    """O9 "Send test" button. Raises on failure so the route can show the real
    SMTP error rather than a generic one."""
    text = "This is a test email from SnapMatch. If you got this, your email settings work."
    html = f"<p>{text}</p>"
    send_mail(db, to_email, "SnapMatch test email", text, html)
