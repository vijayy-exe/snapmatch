"""Guest-facing routes that don't need the face engine (full selfie flow is T2/T4)."""
from __future__ import annotations

from .conftest import make_event, make_organiser


def test_guest_form_loads_by_public_id(db, guest_client):
    organiser = make_organiser(db)
    event = make_event(db, name="Test Wedding")

    resp = guest_client.get(f"/e/{event.public_id}")
    assert resp.status_code == 200
    assert "Test Wedding" in resp.text


def test_unknown_public_id_is_404(guest_client):
    resp = guest_client.get("/e/not-a-real-code")
    assert resp.status_code == 404


def test_unknown_gallery_token_is_404(guest_client):
    resp = guest_client.get("/g/not-a-real-token")
    assert resp.status_code == 404
