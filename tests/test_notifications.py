"""A photo uploaded after a guest verifies should trigger a 'new photos' email."""
from __future__ import annotations

from app import matching
from app.config import settings
from app.db import utcnow

from sqlalchemy import select

from .conftest import FIXTURES, add_photo, make_event, make_photographer


def test_new_photo_after_signup_notifies_guest(db, client):
    owner = make_photographer(db, "notify-owner@test.com")
    event = make_event(db, owner)
    add_photo(db, event, "obama.jpg")
    matching.process_pending(db)

    with open(FIXTURES / "obama2.jpg", "rb") as f:
        resp = client.post(f"/e/{event.code}", files={"selfie": ("s.jpg", f, "image/jpeg")},
                            data={"email": "guest2@test.com", "consent": "on", "adult": "on"})
    assert resp.status_code == 200

    from app.db import Guest
    guest = db.scalar(select(Guest).where(Guest.email == "guest2@test.com"))
    guest.verified_at = utcnow()
    db.commit()

    settings.outbox_dir.mkdir(parents=True, exist_ok=True)
    before = set(settings.outbox_dir.glob("*.eml"))

    add_photo(db, event, "two_people.jpg")
    matching.process_pending(db)
    matching.notify_guests(db)  # a shared test DB may have other verified guests with pending
    # matches of their own (from other test modules), so don't assert the aggregate count --
    # just that this guest in particular got notified.

    db.expunge_all()
    guest = db.get(Guest, guest.id)
    assert guest.last_notified_at is not None
    assert all(m.notified for m in guest.matches if not m.hidden)

    after = set(settings.outbox_dir.glob("*.eml"))
    new_mails = [p.read_text(errors="ignore") for p in (after - before)]
    assert any(guest.email in text for text in new_mails)
    assert any("New photos" in text or "new photo" in text.lower() for text in new_mails)
