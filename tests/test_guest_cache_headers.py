"""Guest pages and API are never stored by Cloudflare or a shared cache (24 Dec 2026)."""


def test_pages_and_api_are_no_store(guest_client, db):
    from tests.conftest import make_event, make_organiser
    make_organiser(db)
    event = make_event(db, status="live")
    db.commit()
    for path in (f"/e/{event.public_id}", "/g", "/api/g/feed", "/privacy", "/healthz"):
        r = guest_client.get(path)
        assert r.headers["cache-control"] == "no-store", path
        assert r.headers["referrer-policy"] == "no-referrer", path


def test_static_files_may_be_cached_briefly(guest_client):
    r = guest_client.get("/static/js/gallery.js")
    assert r.headers["cache-control"] == "public, max-age=3600"
