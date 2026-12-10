"""Organiser setup (no public signup) and the basic dashboard flow."""
from __future__ import annotations

from app.db import Organiser


def test_no_organiser_yet_redirects_to_setup(admin_client):
    resp = admin_client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"

    resp = admin_client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"


def test_setup_with_no_password_needs_no_login(db, admin_client):
    resp = admin_client.post("/setup", data={"name": "Priya Studio", "password": ""})
    assert resp.status_code == 200  # followed the redirect to /dashboard

    organiser = db.get(Organiser, 1)
    assert organiser.name == "Priya Studio"
    assert organiser.password_hash is None

    # no password set, so /dashboard is reachable without logging in again
    resp2 = admin_client.get("/dashboard")
    assert resp2.status_code == 200


def test_health_page_renders_with_no_active_tunnel(db, admin_client):
    # O10 (docs/13): must render even with no tunnel manager running at all --
    # the common case in tests and on a laptop that has not started the tunnel yet.
    admin_client.post("/setup", data={"name": "Priya Studio", "password": ""})
    resp = admin_client.get("/dashboard/health")
    assert resp.status_code == 200
    assert "Copy diagnostics" in resp.text


def test_setup_with_password_requires_login(db, admin_client):
    admin_client.post("/setup", data={"name": "Studio", "password": "a-real-password"})
    admin_client.cookies.clear()  # fresh "browser", no session

    resp = admin_client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/login"

    bad = admin_client.post("/login", data={"password": "wrong"})
    assert bad.status_code == 400

    good = admin_client.post("/login", data={"password": "a-real-password"})
    assert good.status_code == 200
    assert good.url.path == "/dashboard"


def test_create_event_and_basic_dashboard_actions(db, admin_client):
    admin_client.post("/setup", data={"name": "Studio", "password": ""})
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun", "event_date": "2027-01-27"})
    assert resp.status_code == 200
    event_id = resp.url.path.rsplit("/", 1)[-1]

    page = admin_client.get(f"/dashboard/events/{event_id}")
    assert page.status_code == 200
    assert "Priya and Arjun" in page.text

    qr = admin_client.get(f"/dashboard/events/{event_id}/qr.png")
    assert qr.status_code == 200
    assert qr.headers["content-type"] == "image/png"

    status = admin_client.get(f"/dashboard/events/{event_id}/status.json")
    assert status.status_code == 200
    assert status.json()["photos"] == 0

    settings_resp = admin_client.post(f"/dashboard/events/{event_id}/settings",
                                      data={"name": "Priya and Arjun Wedding", "event_date": "2027-01-27",
                                            "match_threshold": "0.5", "retention_days": "45",
                                            "guests_open": "on"})
    assert settings_resp.status_code == 200
    assert "Priya and Arjun Wedding" in settings_resp.text
