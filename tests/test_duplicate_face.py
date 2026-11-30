"""One email per selfie per event: the same face cannot register under two emails."""
from __future__ import annotations

from .conftest import FIXTURES, make_event, make_photographer


def _submit(client, event, email, filename):
    with open(FIXTURES / filename, "rb") as f:
        return client.post(f"/e/{event.code}", files={"selfie": ("s.jpg", f, "image/jpeg")},
                           data={"email": email, "consent": "on", "adult": "on"})


def test_same_face_different_email_is_rejected(db, client):
    owner = make_photographer(db, "dup-owner@test.com")
    event = make_event(db, owner)

    first = _submit(client, event, "person-a@test.com", "obama2.jpg")
    assert first.status_code == 200
    assert "Check your email" in first.text

    second = _submit(client, event, "person-b@test.com", "obama.jpg")  # same person, obama.jpg is a close variant
    assert second.status_code == 400
    assert "already registered with a different email" in second.text


def test_same_email_can_still_resubmit_their_own_face(db, client):
    owner = make_photographer(db, "dup-owner2@test.com")
    event = make_event(db, owner)

    first = _submit(client, event, "person-a@test.com", "obama2.jpg")
    assert first.status_code == 200

    retry = _submit(client, event, "person-a@test.com", "obama.jpg")  # same person, same email: allowed
    assert retry.status_code == 200


def test_different_faces_different_emails_both_allowed(db, client):
    owner = make_photographer(db, "dup-owner3@test.com")
    event = make_event(db, owner)

    a = _submit(client, event, "person-a@test.com", "obama2.jpg")
    assert a.status_code == 200
    b = _submit(client, event, "person-b@test.com", "biden.jpg")  # a different person entirely
    assert b.status_code == 200


def test_same_face_in_different_events_is_not_blocked(db, client):
    owner = make_photographer(db, "dup-owner4@test.com")
    event1 = make_event(db, owner, name="Event 1")
    event2 = make_event(db, owner, name="Event 2")

    a = _submit(client, event1, "person-a@test.com", "obama2.jpg")
    assert a.status_code == 200
    b = _submit(client, event2, "person-b@test.com", "obama.jpg")  # different event, no conflict
    assert b.status_code == 200
