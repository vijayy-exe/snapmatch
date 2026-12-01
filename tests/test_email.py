"""T9: optional email (docs/14) -- SMTP settings, the three email types, daily
cap, one-click stop link, and guest opt-in/opt-out through the real API."""
from __future__ import annotations

from datetime import timedelta

from app import mailer
from app.db import Guest, MailLog, set_setting, utcnow

from .conftest import make_event, make_organiser


def _make_guest(db, event, **kwargs):
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="t",
                 email="guest@example.com", email_opt_in=True, **kwargs)
    db.add(guest)
    db.commit()
    return guest


def _latest_eml_text() -> str:
    from app.config import settings
    files = sorted(settings.outbox_dir.glob("*.eml"))
    return files[-1].read_bytes().decode(errors="replace")


def test_send_confirm_writes_branded_email_with_working_link(db):
    make_organiser(db)
    event = make_event(db, name="Priya and Arjun Wedding", accent_color="#7A1F2B")
    guest = _make_guest(db, event)
    assert mailer.send_confirm(db, guest, 3) is True
    db.commit()

    text = _latest_eml_text()
    assert "guest@example.com" in text
    assert f"/g#g={guest.token}" in text
    assert "#7A1F2B" in text  # event's accent colour carried into the HTML part
    assert "We already found 3 photos" in text
    assert f"/unsubscribe/{guest.id}" in text
    assert db.query(MailLog).filter(MailLog.guest_id == guest.id, MailLog.kind == "confirm").count() == 1


def test_send_new_photos_and_send_reminder_also_log_and_link_correctly(db):
    make_organiser(db)
    event = make_event(db, name="Test Event", guest_view_until="2027-01-30")
    guest = _make_guest(db, event)

    assert mailer.send_new_photos(db, guest, 2) is True
    db.commit()
    assert "2 new photos" in _latest_eml_text()

    assert mailer.send_reminder(db, guest) is True
    db.commit()
    assert "closes soon" in _latest_eml_text()
    assert mailer.already_sent(db, guest.id, "reminder") is True


def test_daily_cap_blocks_further_sends_until_next_window(db):
    make_organiser(db)
    event = make_event(db)
    set_setting(db, "mail_daily_cap", "2")
    db.commit()
    guests = [_make_guest(db, event) for _ in range(3)]

    results = [mailer.send_new_photos(db, g, 1) for g in guests]
    db.commit()
    assert results == [True, True, False]
    assert mailer.sent_in_last_24h(db) == 2

    # A send from more than 24h ago doesn't count against today's cap.
    old = db.query(MailLog).first()
    old.sent_at = utcnow() - timedelta(hours=25)
    db.commit()
    assert mailer.sent_in_last_24h(db) == 1
    assert mailer.can_send_more_today(db) is True


def test_unsubscribe_link_signature_verification(db):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    good_sig = mailer.sign_unsubscribe(guest.id)
    assert mailer.verify_unsubscribe(guest.id, good_sig) is True
    assert mailer.verify_unsubscribe(guest.id, "wrong") is False
    assert mailer.verify_unsubscribe(guest.id + 1, good_sig) is False


def test_unsubscribe_route_turns_off_opt_in(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    sig = mailer.sign_unsubscribe(guest.id)

    bad = guest_client.get(f"/unsubscribe/{guest.id}", params={"s": "wrong"})
    assert bad.status_code == 403

    resp = guest_client.get(f"/unsubscribe/{guest.id}", params={"s": sig})
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(Guest, guest.id).email_opt_in is False


def test_api_g_email_opts_in_and_sends_confirm(db, guest_client):
    make_organiser(db)
    event = make_event(db, delivery_email=True)
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="t")
    db.add(guest)
    db.commit()

    resp = guest_client.post("/api/g/email", headers={"X-Guest-Token": guest.token},
                             data={"email": "new@example.com"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["emailed"] is True
    db.expire_all()
    updated = db.get(Guest, guest.id)
    assert updated.email == "new@example.com"
    assert updated.email_opt_in is True
    assert "new@example.com" in _latest_eml_text()


def test_api_g_email_requires_delivery_email_on(db, guest_client):
    make_organiser(db)
    event = make_event(db, delivery_email=False)
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="t")
    db.add(guest)
    db.commit()
    resp = guest_client.post("/api/g/email", headers={"X-Guest-Token": guest.token},
                             data={"email": "x@example.com"})
    assert resp.status_code == 403


def test_api_g_email_opt_out(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    resp = guest_client.post("/api/g/email-opt-out", headers={"X-Guest-Token": guest.token})
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(Guest, guest.id).email_opt_in is False


def test_smtp_settings_persist_and_blank_password_keeps_saved_one(db):
    make_organiser(db)
    mailer.set_smtp_config(db, host="smtp.gmail.com", port=587, user="a@gmail.com",
                           password="app-password-1", mail_from="A <a@gmail.com>", daily_cap=100)
    db.commit()
    cfg = mailer.get_smtp_config(db)
    assert cfg == {"host": "smtp.gmail.com", "port": 587, "user": "a@gmail.com",
                  "password": "app-password-1", "mail_from": "A <a@gmail.com>", "daily_cap": 100}

    # Saving again with a blank password must not wipe out the one already saved.
    mailer.set_smtp_config(db, host="smtp.gmail.com", port=587, user="a@gmail.com",
                           password="", mail_from="A <a@gmail.com>", daily_cap=100)
    db.commit()
    assert mailer.get_smtp_config(db)["password"] == "app-password-1"


def test_deleting_a_guest_cascades_their_mail_log_rows(db, guest_client):
    """"Delete my data" (docs/14) must remove every trace of the guest, and
    MailLog.to_email is a copy of their email address -- it has to go too."""
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    guest_id = guest.id
    mailer.send_confirm(db, guest, 0)
    db.commit()
    assert db.query(MailLog).filter(MailLog.guest_id == guest_id).count() == 1

    resp = guest_client.post("/api/g/delete", headers={"X-Guest-Token": guest.token})
    assert resp.status_code == 200
    db.expire_all()
    assert db.query(MailLog).filter(MailLog.guest_id == guest_id).count() == 0


def test_notify_guests_sends_closing_reminder_once(db, monkeypatch):
    make_organiser(db)
    from app import matching
    event = make_event(db, delivery_email=True, guest_view_until=(utcnow().date() + timedelta(days=2)).isoformat())
    guest = _make_guest(db, event)

    sent = matching.notify_guests(db)
    assert sent >= 1
    assert mailer.already_sent(db, guest.id, "reminder") is True

    # Running again the same day must not send a second reminder.
    sent_again = matching._send_closing_reminders(db)
    assert sent_again == 0
