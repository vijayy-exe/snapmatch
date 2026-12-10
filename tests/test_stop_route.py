"""POST /dashboard/stop (docs/15 "Stop SnapMatch"), the admin side of app.lifecycle."""
from __future__ import annotations

from app import lifecycle

from .conftest import setup_via_wizard


def _setup_organiser(admin_client):
    setup_via_wizard(admin_client, name="Test Studio")


def test_stop_404s_when_nothing_registered_a_handler(admin_client):
    _setup_organiser(admin_client)
    resp = admin_client.post("/dashboard/stop")
    assert resp.status_code == 404


def test_stop_calls_the_registered_handler_and_renders_the_stopping_page(admin_client):
    _setup_organiser(admin_client)
    called = []
    lifecycle.register_stop_handler(lambda: called.append(True))

    resp = admin_client.post("/dashboard/stop")

    assert resp.status_code == 200
    assert called == [True]
    assert "Stopping" in resp.text


def test_stop_requires_an_organiser_profile(admin_client):
    lifecycle.register_stop_handler(lambda: None)
    resp = admin_client.post("/dashboard/stop", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"


def test_stop_button_hidden_from_dashboard_when_not_launcher_active(admin_client):
    _setup_organiser(admin_client)
    resp = admin_client.get("/dashboard")
    assert "Stop SnapMatch" not in resp.text


def test_stop_button_shown_on_dashboard_when_launcher_active(admin_client):
    _setup_organiser(admin_client)
    lifecycle.register_stop_handler(lambda: None)
    resp = admin_client.get("/dashboard")
    assert "Stop SnapMatch" in resp.text
