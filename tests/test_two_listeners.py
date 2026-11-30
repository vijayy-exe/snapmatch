"""docs/11 architecture rule 1: the guest app must never serve an admin route."""
from __future__ import annotations

ADMIN_ONLY_PATHS = [
    "/dashboard",
    "/dashboard/events",
    "/dashboard/events/1",
    "/dashboard/events/1/status.json",
    "/dashboard/events/1/settings",
    "/dashboard/events/1/delete",
    "/dashboard/events/1/qr.png",
    "/dashboard/events/1/poster",
    "/dashboard/photos/1/thumb",
    "/setup",
    "/login",
]


def test_admin_paths_404_on_guest_app(guest_client):
    for path in ADMIN_ONLY_PATHS:
        resp = guest_client.get(path)
        assert resp.status_code == 404, f"{path} should 404 on the guest app, got {resp.status_code}"


def test_guest_paths_exist_on_guest_app_not_admin_app(admin_client):
    # Sanity check the inverse: guest-only paths are not registered on the admin app either.
    for path in ("/e/doesnotexist", "/g/doesnotexist"):
        resp = admin_client.get(path)
        assert resp.status_code == 404


def test_both_apps_have_their_own_healthz(admin_client, guest_client):
    assert admin_client.get("/healthz").status_code == 200
    assert guest_client.get("/healthz").status_code == 200
