"""Email sending. With no SMTP host set, mails are saved to data/outbox/*.eml for local testing.
Works with Amazon SES, Resend, Brevo or any SMTP relay."""
from __future__ import annotations

import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage

from . import links
from .config import settings


def send_mail(to: str, subject: str, text: str, html: str | None = None) -> None:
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
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg)


def gallery_url(token: str) -> str:
    # T5: was its own f"{base_url}/g/{token}" -- now delegates to links.gallery_link
    # so this always matches the guest app's real route (/g, token in the fragment,
    # docs/14), rather than a second, independently-stale copy of that URL shape.
    return links.gallery_link(token)


def send_confirm(to: str, event_name: str, token: str, found: int) -> None:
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
    send_mail(to, f"Your photos from {event_name}", text, html)


def send_new_photos(to: str, event_name: str, token: str, count: int) -> None:
    url = gallery_url(token)
    text = f"Hi,\n\n{count} new photo{'s' if count != 1 else ''} of you from {event_name} just arrived.\n\n{url}\n"
    html = (f"<p>Hi,</p><p>{count} new photo{'s' if count != 1 else ''} of you from <b>{event_name}</b> just arrived.</p>"
            f'<p><a href="{url}">See them here</a></p>')
    send_mail(to, f"New photos from {event_name}", text, html)
