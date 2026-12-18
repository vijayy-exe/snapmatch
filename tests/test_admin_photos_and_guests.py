"""T6 O3/O5/O6/O8 routes through real HTTP, via admin_client."""
from __future__ import annotations

import pytest

from app.db import Guest, Photo

from .conftest import FIXTURES, make_event, make_organiser, setup_via_wizard


def _setup_event(admin_client):
    setup_via_wizard(admin_client)
    resp = admin_client.post("/dashboard/events", data={"name": "Priya and Arjun"})
    return resp.url.path.rsplit("/", 1)[-1]


def test_upload_dedupes_by_content(db, admin_client):
    event_id = _setup_event(admin_client)
    data = (FIXTURES / "obama2.jpg").read_bytes()

    r1 = admin_client.post(f"/dashboard/events/{event_id}/photos",
                           files=[("files", ("a.jpg", data, "image/jpeg"))],
                           headers={"Accept": "application/json"})
    assert r1.json() == {"saved": 1, "duplicate": 0, "rejected": []}

    r2 = admin_client.post(f"/dashboard/events/{event_id}/photos",
                           files=[("files", ("a-again.jpg", data, "image/jpeg"))],
                           headers={"Accept": "application/json"})
    assert r2.json() == {"saved": 0, "duplicate": 1, "rejected": []}
    assert db.query(Photo).filter(Photo.event_id == int(event_id)).count() == 1


def test_photos_filters_and_bulk_hide_delete(db, admin_client):
    event_id = _setup_event(admin_client)
    data = (FIXTURES / "obama2.jpg").read_bytes()
    other = (FIXTURES / "two_people.jpg").read_bytes()
    admin_client.post(f"/dashboard/events/{event_id}/photos",
                      files=[("files", ("a.jpg", data, "image/jpeg")),
                             ("files", ("b.jpg", other, "image/jpeg"))])
    ids = [p.id for p in db.query(Photo).filter(Photo.event_id == int(event_id)).all()]

    resp = admin_client.post(f"/dashboard/events/{event_id}/photos/bulk",
                             data={"action": "hide", "ids": str(ids[0])})
    assert resp.status_code == 200
    page = admin_client.get(f"/dashboard/events/{event_id}/photos?filter=hidden")
    assert page.status_code == 200
    assert "Hidden (1)" in page.text

    admin_client.post(f"/dashboard/events/{event_id}/photos/bulk",
                      data={"action": "delete", "ids": str(ids[1])})
    assert db.query(Photo).filter(Photo.event_id == int(event_id)).count() == 1


def test_branding_upload_and_fetch(admin_client):
    event_id = _setup_event(admin_client)
    data = (FIXTURES / "obama2.jpg").read_bytes()
    resp = admin_client.post(f"/dashboard/events/{event_id}/branding/cover",
                             files={"image": ("cover.jpg", data, "image/jpeg")}, follow_redirects=False)
    assert resp.status_code == 303

    fetched = admin_client.get(f"/dashboard/events/{event_id}/branding/cover")
    assert fetched.status_code == 200
    assert fetched.headers["content-type"] == "image/jpeg"

    missing = admin_client.get(f"/dashboard/events/{event_id}/branding/logo")
    assert missing.status_code == 404


def test_event_edit_saves_every_section(db, admin_client):
    event_id = _setup_event(admin_client)
    resp = admin_client.post(f"/dashboard/events/{event_id}/settings", data={
        "name": "Priya & Arjun Wedding", "subtitle": "27 Jan 2027", "event_date": "2027-01-27",
        "status": "live", "accent_color": "#1F3A5F", "welcome_line": "Smile!",
        "guests_open": "on", "tamil_enabled": "on", "delivery_email": "on",
        "show_branding_footer": "off", "guest_zip_size": "original",
        "retention_days": "90", "guest_view_until": "2027-03-01", "match_threshold": "0.6",
    })
    assert resp.status_code == 200
    from app.db import Event
    event = db.get(Event, int(event_id))
    assert event.name == "Priya & Arjun Wedding"
    assert event.status == "live"
    assert event.accent_color == "#1F3A5F"
    assert event.tamil_enabled is True
    assert event.delivery_email is True
    assert event.show_branding_footer is False
    assert event.guest_zip_size == "original"
    assert event.retention_days == 90
    assert event.guest_view_until == "2027-03-01"
    assert event.match_threshold == 0.6


def test_guest_delete_route(db, admin_client):
    event_id = _setup_event(admin_client)
    from app.db import Event
    event = db.get(Event, int(event_id))
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="t")
    db.add(guest)
    db.commit()
    guest_id = guest.id

    resp = admin_client.post(f"/dashboard/events/{event_id}/guests/{guest_id}/delete")
    assert resp.status_code == 200
    db.expire_all()  # the delete happened in the route's own session
    assert db.get(Guest, guest_id) is None


def test_share_kit_pages_render(admin_client):
    event_id = _setup_event(admin_client)
    for path in ("share", "poster", "cards"):
        resp = admin_client.get(f"/dashboard/events/{event_id}/{path}")
        assert resp.status_code == 200


def test_poster_and_cards_show_a_tamil_invite_line_only_when_enabled(db, admin_client):
    # docs/13 O8: "invite line in English and Tamil" -- only when the event has
    # Tamil turned on (O3 "Guests" section), not unconditionally.
    event_id = _setup_event(admin_client)
    for path in ("poster", "cards"):
        resp = admin_client.get(f"/dashboard/events/{event_id}/{path}")
        assert "செல்ஃபி" not in resp.text

    admin_client.post(f"/dashboard/events/{event_id}/settings",
                      data={"name": "Priya and Arjun", "event_date": "", "tamil_enabled": "on"})
    for path in ("poster", "cards"):
        resp = admin_client.get(f"/dashboard/events/{event_id}/{path}")
        assert "செல்ஃபி" in resp.text


def test_guests_page_counts_and_zero_match_line(db, admin_client):
    """Guards the grouped-count query that replaced an N+1 over guest.matches
    (243ms -> 13ms at 150 guests / 28k matches). Correctness, not speed: the
    per-guest number and the "zero matches" line must still be right, including
    for a guest with only a hidden match, who counts as zero."""
    from app.db import Match, Photo
    from .test_matching_bands import add_guest, add_photo, v

    make_organiser(db)
    event = make_event(db)
    seen = add_guest(db, event, v(0.0))
    none_yet = add_guest(db, event, v(5.0))
    only_hidden = add_guest(db, event, v(9.0))
    photo = add_photo(db, event, [v(0.0)])
    other = add_photo(db, event, [v(9.0)])
    db.add(Match(guest_id=seen.id, photo_id=photo.id, distance=0.1, band="strong"))
    db.add(Match(guest_id=only_hidden.id, photo_id=other.id, distance=0.1, band="strong", hidden=True))
    db.commit()

    html = admin_client.get(f"/dashboard/events/{event.id}/guests").text
    assert "2 guests with zero matches" in html, "a hidden-only guest counts as zero"
    import re
    assert sorted(int(x) for x in re.findall(r'<td class="num">(\d+)</td>', html)) == [0, 0, 1]


def test_changing_strictness_moves_the_maybe_band_with_it(db, admin_client):
    """Phase 1 added maybe_threshold but never wired it to the settings form, so
    tightening strictness left the maybe line behind. Seen live at match=0.43 /
    maybe=0.60 -- a 0.17-wide band instead of 0.05, dumping hundreds of weak
    matches into "Is this you?"."""
    from app.config import settings

    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    resp = admin_client.post(f"/dashboard/events/{event.id}/settings", data={
        "name": event.name, "event_date": "", "status": "live",
        "match_threshold": "0.43", "retention_days": "30", "guests_open": "on",
    }, follow_redirects=False)
    assert resp.status_code == 303

    db.refresh(event)
    assert event.match_threshold == pytest.approx(0.43)
    assert event.maybe_threshold == pytest.approx(0.43 + settings.maybe_gap)
