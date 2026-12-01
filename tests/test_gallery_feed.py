"""T5 gallery API: feed cursor, 304, signature tampering, hidden photos excluded,
reset-link kills the old token, zip contents (BUILD_PLAN T5's required test list)."""
from __future__ import annotations

import zipfile
from io import BytesIO

from app import seq, signing, storage
from app.db import Guest, Match, Photo

from .conftest import FIXTURES, make_event, make_organiser


def _make_guest(db, event):
    guest = Guest(event_id=event.id, embedding=b"\x00" * 512, consent_text_version="test")
    db.add(guest)
    db.commit()
    return guest


def _add_photo_match(db, event, guest, *, distance=0.3, source="photographer"):
    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, w, h, _ = storage.save_photo(event.id, data)
    photo = Photo(event_id=event.id, original_name="s.jpg", storage_key=key, width=w, height=h,
                 status="done", source=source, seq=seq.next_photo_seq(db, event.id))
    db.add(photo)
    db.flush()
    match = Match(guest_id=guest.id, photo_id=photo.id, distance=distance,
                 seq=seq.next_match_seq(db, event.id))
    db.add(match)
    db.commit()
    return photo, match


def _headers(guest):
    return {"X-Guest-Token": guest.token}


def test_feed_cursor_only_returns_items_after_since(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    p1, m1 = _add_photo_match(db, event, guest)
    p2, m2 = _add_photo_match(db, event, guest)

    resp = guest_client.get("/api/g/feed", headers=_headers(guest))
    body = resp.json()
    assert body["total"] == 2
    assert {it["id"] for it in body["items"]} == {p1.id, p2.id}
    assert body["cursor"] == m2.seq

    resp2 = guest_client.get(f"/api/g/feed?since={m1.seq}", headers=_headers(guest))
    body2 = resp2.json()
    assert [it["id"] for it in body2["items"]] == [p2.id]


def test_feed_304_when_nothing_changed(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    _add_photo_match(db, event, guest)

    first = guest_client.get("/api/g/feed", headers=_headers(guest))
    etag = first.headers["etag"]

    second = guest_client.get("/api/g/feed", headers={**_headers(guest), "if-none-match": etag})
    assert second.status_code == 304


def test_signed_image_url_tampering_is_rejected(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    photo, _ = _add_photo_match(db, event, guest)

    url = signing.image_url(photo.id, "thumb", guest.id)
    ok = guest_client.get(url)
    assert ok.status_code == 200
    assert ok.headers["cache-control"] == "private, max-age=86400"
    assert ok.headers["referrer-policy"] == "no-referrer"

    tampered = url.replace(f"g={guest.id}", f"g={guest.id + 1}")
    bad = guest_client.get(tampered)
    assert bad.status_code in (403, 404)

    day = signing.today_day_number()
    bad2 = guest_client.get(f"/i/{photo.id}/thumb?g={guest.id}&d={day}&s=deadbeef")
    assert bad2.status_code == 403


def test_hidden_photos_excluded_from_feed_and_image_access(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    photo, match = _add_photo_match(db, event, guest)

    guest_client.post(f"/api/g/hide/{photo.id}", headers=_headers(guest))

    resp = guest_client.get("/api/g/feed", headers=_headers(guest))
    assert resp.json()["total"] == 0

    url = signing.image_url(photo.id, "thumb", guest.id)
    assert guest_client.get(url).status_code == 404

    guest_client.post(f"/api/g/unhide/{photo.id}", headers=_headers(guest))
    resp2 = guest_client.get("/api/g/feed", headers=_headers(guest))
    assert resp2.json()["total"] == 1


def test_reset_link_kills_old_token(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    old_token = guest.token

    resp = guest_client.post("/api/g/reset-link", headers=_headers(guest))
    new_token_value = resp.json()["token"]
    assert new_token_value != old_token

    old = guest_client.get("/api/g/feed", headers={"X-Guest-Token": old_token})
    assert old.status_code == 404

    new = guest_client.get("/api/g/feed", headers={"X-Guest-Token": new_token_value})
    assert new.status_code == 200


def test_zip_contains_every_visible_photo(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    _add_photo_match(db, event, guest)
    _add_photo_match(db, event, guest)
    hidden_photo, _ = _add_photo_match(db, event, guest)
    guest_client.post(f"/api/g/hide/{hidden_photo.id}", headers=_headers(guest))

    resp = guest_client.get("/api/g/zip?size=web", headers=_headers(guest))
    assert resp.status_code == 200
    with zipfile.ZipFile(BytesIO(resp.content)) as z:
        names = z.namelist()
        assert len(names) == 2  # the hidden one is excluded
        for name in names:
            assert len(z.read(name)) > 0


def test_zip_original_blocked_unless_event_allows_it(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    guest = _make_guest(db, event)
    _add_photo_match(db, event, guest)

    resp = guest_client.get("/api/g/zip?size=original", headers=_headers(guest))
    assert resp.status_code == 403
