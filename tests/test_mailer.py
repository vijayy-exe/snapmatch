"""Daily send cap and retry-with-backoff for real SMTP sends."""
from __future__ import annotations

import smtplib

import pytest

from app import mailer
from app.config import settings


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
