"""Organiser setup (no public signup) and the basic dashboard flow."""
from __future__ import annotations

from app.db import Event, Organiser

from .conftest import make_organiser, setup_via_wizard


def test_no_organiser_yet_redirects_to_setup(admin_client):
    resp = admin_client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"

    resp = admin_client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup"


# -- O1 first run wizard (docs/13): welcome -> profile -> password -> connect --

def test_wizard_welcome_page_links_into_profile(admin_client):
    resp = admin_client.get("/setup")
    assert resp.status_code == 200
    assert 'href="/setup/profile"' in resp.text


def test_wizard_profile_step_creates_organiser_with_studio_defaults(db, admin_client):
    resp = admin_client.post("/setup/profile", data={"name": "Priya Studio", "accent_color": "#1F3A5F"},
                             follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/setup/password"

    organiser = db.get(Organiser, 1)
    assert organiser.name == "Priya Studio"
    assert organiser.default_accent_color == "#1F3A5F"
    assert organiser.setup_complete is False  # not done until /setup/finish


def test_wizard_full_walkthrough_with_no_password_needs_no_login(db, admin_client):
    setup_via_wizard(admin_client, name="Priya Studio", password="")

    organiser = db.get(Organiser, 1)
    assert organiser.name == "Priya Studio"
    assert organiser.password_hash is None
    assert organiser.setup_complete is True

    # no password set, so /dashboard is reachable without logging in again
    resp = admin_client.get("/dashboard")
    assert resp.status_code == 200


def test_wizard_connection_step_shows_link_health_and_finish_creates_first_event_prompt(db, admin_client):
    admin_client.post("/setup/profile", data={"name": "Studio", "accent_color": "#7A4E2D"})
    admin_client.post("/setup/password", data={"password": ""})

    page = admin_client.get("/setup/connection")
    assert page.status_code == 200
    assert "Create your first event" in page.text

    finish = admin_client.post("/setup/finish")
    assert finish.status_code == 200
    assert finish.url.path == "/dashboard"
    assert db.get(Organiser, 1).setup_complete is True


def test_wizard_rejects_a_too_short_password(db, admin_client):
    admin_client.post("/setup/profile", data={"name": "Studio", "accent_color": "#7A4E2D"})
    resp = admin_client.post("/setup/password", data={"password": "short"})
    assert resp.status_code == 400
    assert db.get(Organiser, 1).password_hash is None


def test_an_already_set_up_organiser_skips_the_wizard_entirely(db, admin_client):
    make_organiser(db, name="Already Done")  # setup_complete defaults True
    resp = admin_client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/dashboard"

    # Revisiting any wizard step bounces straight back out, not into a stale form.
    for path in ("/setup", "/setup/profile", "/setup/password", "/setup/connection"):
        resp = admin_client.get(path, follow_redirects=False)
        assert resp.status_code == 303


def test_a_new_event_inherits_the_studio_default_accent_colour(db, admin_client):
    setup_via_wizard(admin_client, name="Studio")
    organiser = db.get(Organiser, 1)
    organiser.default_accent_color = "#5C3D7A"
    db.commit()

    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    event_id = int(resp.url.path.rsplit("/", 1)[-1])
    event = db.get(Event, event_id)
    assert event.accent_color == "#5C3D7A"


def test_health_page_renders_with_no_active_tunnel(db, admin_client):
    # O10 (docs/13): must render even with no tunnel manager running at all --
    # the common case in tests and on a laptop that has not started the tunnel yet.
    setup_via_wizard(admin_client, name="Priya Studio")
    resp = admin_client.get("/dashboard/health")
    assert resp.status_code == 200
    assert "Copy diagnostics" in resp.text


def test_setup_with_password_requires_login(db, admin_client):
    make_organiser(db, name="Studio", password="a-real-password")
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
    setup_via_wizard(admin_client, name="Studio")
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
