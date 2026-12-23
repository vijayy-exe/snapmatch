"""T19 event PIN (docs/17 "Open risk: someone uses another person's photo" --
"event PIN printed only on table cards, so only people at the venue can join").
"""
from __future__ import annotations

from app.admin.app import generate_guest_pin
from app.db import Event

from app.guest.app import PIN_RATE_LIMIT

from .conftest import FIXTURES, make_event, make_organiser, setup_via_wizard


def _submit(client, event, pin=None):
    data = (FIXTURES / "obama2.jpg").read_bytes()
    form = {"consent": "on", "adult": "on"}
    if pin is not None:
        form["pin"] = pin
    return client.post(f"/api/e/{event.public_id}/selfie",
                       files={"selfie": ("s.jpg", data, "image/jpeg")}, data=form)


def test_generate_guest_pin_is_always_four_digits():
    for _ in range(20):
        pin = generate_guest_pin()
        assert len(pin) == 4 and pin.isdigit()


def test_turning_on_pin_enabled_auto_generates_a_pin(db, admin_client):
    setup_via_wizard(admin_client)
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    event_id = int(resp.url.path.rsplit("/", 1)[-1])

    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "pin_enabled": "on"})
    db.expire_all()
    event = db.get(Event, event_id)
    assert event.pin_enabled is True
    assert len(event.guest_pin) == 4


def test_saving_settings_again_does_not_change_an_existing_pin(db, admin_client):
    setup_via_wizard(admin_client)
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    event_id = int(resp.url.path.rsplit("/", 1)[-1])
    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "pin_enabled": "on"})
    db.expire_all()
    first_pin = db.get(Event, event_id).guest_pin

    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "pin_enabled": "on"})
    db.expire_all()
    assert db.get(Event, event_id).guest_pin == first_pin


def test_regenerate_pin_route_changes_the_pin(db, admin_client):
    setup_via_wizard(admin_client)
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    event_id = int(resp.url.path.rsplit("/", 1)[-1])
    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "pin_enabled": "on"})
    db.expire_all()
    first_pin = db.get(Event, event_id).guest_pin

    resp = admin_client.post(f"/dashboard/events/{event_id}/pin/regenerate")
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(Event, event_id).guest_pin != first_pin


def test_selfie_is_rejected_with_a_wrong_pin(db, guest_client):
    make_organiser(db)
    event = make_event(db, pin_enabled=True, guest_pin="1234")
    resp = _submit(guest_client, event, pin="0000")
    assert resp.status_code == 400
    assert resp.json()["error"] == "wrong_pin"


def test_selfie_is_rejected_with_a_missing_pin(db, guest_client):
    make_organiser(db)
    event = make_event(db, pin_enabled=True, guest_pin="1234")
    resp = _submit(guest_client, event)
    assert resp.status_code == 400
    assert resp.json()["error"] == "wrong_pin"


def test_selfie_succeeds_with_the_right_pin(db, guest_client):
    make_organiser(db)
    event = make_event(db, pin_enabled=True, guest_pin="1234")
    resp = _submit(guest_client, event, pin="1234")
    assert resp.status_code == 200


def test_selfie_needs_no_pin_when_not_enabled(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    resp = _submit(guest_client, event)
    assert resp.status_code == 200


def test_pin_guessing_is_rate_limited(db, guest_client):
    make_organiser(db)
    event = make_event(db, pin_enabled=True, guest_pin="1234")
    for _ in range(PIN_RATE_LIMIT):
        _submit(guest_client, event, pin="0000")
    resp = _submit(guest_client, event, pin="0000")
    assert resp.status_code == 429
    assert resp.json()["error"] == "rate_limit"


def test_poster_never_shows_the_pin_but_cards_do(db, admin_client):
    setup_via_wizard(admin_client)
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    event_id = int(resp.url.path.rsplit("/", 1)[-1])
    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "pin_enabled": "on"})
    db.expire_all()
    pin = db.get(Event, event_id).guest_pin

    poster = admin_client.get(f"/dashboard/events/{event_id}/poster")
    assert pin not in poster.text

    cards = admin_client.get(f"/dashboard/events/{event_id}/cards")
    assert pin in cards.text


def test_guest_form_shows_pin_field_only_when_enabled(db, guest_client):
    make_organiser(db)
    off_event = make_event(db)
    page = guest_client.get(f"/e/{off_event.public_id}")
    assert 'id="pinInput"' not in page.text

    on_event = make_event(db, pin_enabled=True, guest_pin="1234", name="Other Event")
    page = guest_client.get(f"/e/{on_event.public_id}")
    assert 'id="pinInput"' in page.text
