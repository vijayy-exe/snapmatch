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


def test_gallery_shell_loads_with_no_server_side_token(guest_client):
    # T5: /g takes no path or query token at all -- it lives only in the URL
    # fragment, which a server never sees (docs/14 "Why the token lives in the
    # URL fragment"). The shell itself should render regardless.
    resp = guest_client.get("/g")
    assert resp.status_code == 200
    assert "galleryRoot" in resp.text


def test_feed_rejects_unknown_token(guest_client):
    resp = guest_client.get("/api/g/feed", headers={"X-Guest-Token": "not-a-real-token"})
    assert resp.status_code == 404


def test_feed_requires_a_token(guest_client):
    resp = guest_client.get("/api/g/feed")
    assert resp.status_code == 401


def test_selfie_limit_fits_a_crowd_on_one_wifi():
    """Load test, 24 Dec 2026: 100 guests through one address hit 120 per 10 minutes."""
    from app.config import settings
    assert settings.selfie_rate_limit >= 400
