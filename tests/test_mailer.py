"""Daily send cap and retry-with-backoff for real SMTP sends."""
from __future__ import annotations

import smtplib

import pytest

from app import mailer, matching
from app.config import settings
from app.db import MailCounter

from .conftest import FIXTURES, add_photo, make_event, make_photographer


@pytest.fixture()
def fake_smtp_host(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "mail_daily_cap", 2)
    yield
    monkeypatch.setattr(settings, "smtp_host", "")


def test_cap_stops_sending_after_limit(db, fake_smtp_host, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "_send_via_smtp", lambda msg: sent.append(msg))

    mailer.send_mail("a@test.com", "hi", "body")
    mailer.send_mail("b@test.com", "hi", "body")
    assert len(sent) == 2

    with pytest.raises(mailer.MailCapReached):
        mailer.send_mail("c@test.com", "hi", "body")
    assert len(sent) == 2  # the third send never reached SMTP


def test_cap_is_per_day(db, fake_smtp_host, monkeypatch):
    monkeypatch.setattr(mailer, "_send_via_smtp", lambda msg: None)
    monkeypatch.setattr(mailer, "_today", lambda: "2026-01-01")
    mailer.send_mail("a@test.com", "hi", "body")
    mailer.send_mail("b@test.com", "hi", "body")
    with pytest.raises(mailer.MailCapReached):
        mailer.send_mail("c@test.com", "hi", "body")

    monkeypatch.setattr(mailer, "_today", lambda: "2026-01-02")
    mailer.send_mail("d@test.com", "hi", "body")  # new day, cap reset


def test_retries_on_transient_error_then_succeeds(monkeypatch):
    monkeypatch.setattr(mailer.time, "sleep", lambda s: None)
    attempts = {"n": 0}

    class FakeSMTP:
        def __init__(self, *a, **kw):
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise OSError("connection refused")

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **kw):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            pass

    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    msg = mailer.EmailMessage()
    mailer._send_via_smtp(msg)
    assert attempts["n"] == 3


def test_gives_up_after_all_retries(monkeypatch):
    monkeypatch.setattr(mailer.time, "sleep", lambda s: None)

    class AlwaysFails:
        def __init__(self, *a, **kw):
            raise OSError("down")

    monkeypatch.setattr(mailer.smtplib, "SMTP", AlwaysFails)
    with pytest.raises(OSError):
        mailer._send_via_smtp(mailer.EmailMessage())


def test_guest_submit_does_not_deadlock_with_real_smtp_enabled(db, client, fake_smtp_host, monkeypatch):
    """Regression test: with SNAP_SMTP_HOST set, guest_submit's own db session still has an
    open write transaction (the new guest + their matches) when mailer.send_confirm runs the
    daily-cap check. That check used to open a second SessionLocal() of its own, which
    deadlocks against the first, still-open transaction -- SQLite allows only one writer --
    surfacing as a 500 "database is locked" error instead of 200. See mailer._check_and_record_send.
    """
    sent = []
    monkeypatch.setattr(mailer, "_send_via_smtp", lambda msg: sent.append(msg))
    monkeypatch.setattr(mailer, "_today", lambda: "2026-02-02")  # a day no other test has used up
    monkeypatch.setattr(settings, "mail_daily_cap", 1000)

    owner = make_photographer(db, "deadlock-owner@test.com")
    event = make_event(db, owner)
    add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    with open(FIXTURES / "obama2.jpg", "rb") as f:
        resp = client.post(f"/e/{event.code}", files={"selfie": ("s.jpg", f, "image/jpeg")},
                           data={"email": "deadlock-guest@test.com", "consent": "on", "adult": "on"})

    assert resp.status_code == 200
    assert len(sent) == 1
    db.expunge_all()
    assert db.get(MailCounter, mailer._today()).sent >= 1
