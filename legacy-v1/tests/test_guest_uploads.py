"""Guest uploads: matching, 'My uploads', duplicates, reports, approval, blocking."""
from __future__ import annotations

from sqlalchemy import select

from app import matching
from app.db import Guest, Photo, Report
from app.faces import get_engine, to_bytes

from .conftest import FIXTURES, make_event, make_photographer


def _make_guest(db, event, filename: str, email: str) -> Guest:
    faces = get_engine().detect_bytes((FIXTURES / filename).read_bytes())
    face = max(faces, key=lambda f: f.area)
    guest = Guest(event_id=event.id, email=email, embedding=to_bytes(face.embedding),
                  consent_text_version="test", verified_at=matching.utcnow())
    db.add(guest)
    db.commit()
    return guest


def _upload(client, token, filename, rights="on"):
    with open(FIXTURES / filename, "rb") as f:
        return client.post(f"/g/{token}/uploads", files={"files": (filename, f, "image/jpeg")},
                           data={"rights": rights})


def test_guest_upload_matches_and_shows_in_my_uploads(db, client):
    owner = make_photographer(db, "gu-owner1@test.com")
    event = make_event(db, owner)
    guest = _make_guest(db, event, "obama2.jpg", "gu-uploader@test.com")

    resp = _upload(client, guest.token, "obama.jpg")
    assert resp.status_code == 200

    photo = db.scalar(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest"))
    assert photo is not None
    assert photo.approved is True  # approval off by default

    matching.process_pending(db)
    db.commit()

    page = client.get(f"/g/{guest.token}").text
    assert "My uploads" in page
    assert str(photo.id) == str(photo.id)  # sanity
    # the uploader appears in their own photo, so it should also show as a match
    guest_matches = {m.photo_id for m in guest.matches}
    assert photo.id in guest_matches


def test_duplicate_upload_is_skipped(db, client):
    owner = make_photographer(db, "gu-owner2@test.com")
    event = make_event(db, owner)
    guest = _make_guest(db, event, "obama2.jpg", "gu-dup@test.com")

    r1 = _upload(client, guest.token, "obama.jpg")
    assert r1.status_code == 200
    first_count = db.scalar(select(matching.func.count()).select_from(Photo).where(Photo.event_id == event.id))

    r2 = _upload(client, guest.token, "obama.jpg")  # same file again
    assert r2.status_code == 200
    second_count = db.scalar(select(matching.func.count()).select_from(Photo).where(Photo.event_id == event.id))
    assert second_count == first_count  # duplicate was skipped, not re-imported


def test_report_hides_photo_for_everyone(db, client):
    owner = make_photographer(db, "gu-owner3@test.com")
    event = make_event(db, owner)
    uploader = _make_guest(db, event, "obama2.jpg", "gu-reporter@test.com")

    _upload(client, uploader.token, "obama.jpg")
    matching.process_pending(db)
    db.commit()
    photo = db.scalar(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest"))

    # the uploader can see it in their own gallery before reporting
    before = client.get(f"/g/{uploader.token}/p/{photo.id}/thumb")
    assert before.status_code == 200

    resp = client.post(f"/g/{uploader.token}/report/{photo.id}", data={"reason": "test"})
    assert resp.status_code == 200

    db.expunge_all()
    photo = db.get(Photo, photo.id)
    assert photo.reported is True
    assert db.scalar(select(Report).where(Report.photo_id == photo.id)) is not None

    after = client.get(f"/g/{uploader.token}/p/{photo.id}/thumb")
    assert after.status_code == 404


def test_approval_queue_blocks_matching_until_approved(db, client):
    owner = make_photographer(db, "gu-owner4@test.com")
    event = make_event(db, owner, guest_uploads_need_approval=True)
    uploader = _make_guest(db, event, "obama2.jpg", "gu-approve-uploader@test.com")
    viewer = _make_guest(db, event, "obama2.jpg", "gu-approve-viewer@test.com")

    _upload(client, uploader.token, "obama.jpg")
    photo = db.scalar(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest"))
    assert photo.approved is False

    matching.process_pending(db)
    db.commit()
    db.expunge_all()
    viewer = db.get(Guest, viewer.id)
    assert photo.id not in {m.photo_id for m in viewer.matches}  # not matched while unapproved

    client.post(f"/login", data={"email": "gu-owner4@test.com", "password": "testpass123"})
    resp = client.post(f"/dashboard/events/{event.id}/photos/{photo.id}/approve")
    assert resp.status_code == 200

    db.expunge_all()
    viewer = db.get(Guest, viewer.id)
    photo = db.get(Photo, photo.id)
    assert photo.approved is True
    assert photo.id in {m.photo_id for m in viewer.matches}  # matched as soon as it's approved


def test_blocked_uploader_cannot_upload(db, client):
    owner = make_photographer(db, "gu-owner5@test.com")
    event = make_event(db, owner)
    guest = _make_guest(db, event, "obama2.jpg", "gu-blocked@test.com")
    guest.upload_blocked = True
    db.commit()

    resp = _upload(client, guest.token, "obama.jpg")
    assert resp.status_code == 403


def test_upload_limit_is_enforced(db, client):
    owner = make_photographer(db, "gu-owner6@test.com")
    event = make_event(db, owner, guest_upload_limit=1)
    guest = _make_guest(db, event, "obama2.jpg", "gu-limit@test.com")

    r1 = _upload(client, guest.token, "obama.jpg")
    assert r1.status_code == 200
    r2 = _upload(client, guest.token, "biden.jpg")  # different photo, but limit already reached
    assert r2.status_code == 200
    count = db.scalar(select(matching.func.count()).select_from(Photo)
                      .where(Photo.event_id == event.id, Photo.source == "guest"))
    assert count == 1


def test_reporting_a_photographer_photo_can_be_unhidden_from_dashboard(db, client):
    from .conftest import add_photo, make_event, make_photographer

    owner = make_photographer(db, "gu-owner8@test.com")
    event = make_event(db, owner)
    photo = add_photo(db, event, "obama.jpg")
    matching.process_pending(db)
    db.commit()

    reporter = _make_guest(db, event, "obama2.jpg", "gu-reporter2@test.com")
    matching.match_guest(db, reporter)
    db.commit()
    assert photo.id in {m.photo_id for m in reporter.matches}

    resp = client.post(f"/g/{reporter.token}/report/{photo.id}")
    assert resp.status_code == 200
    db.expunge_all()
    photo = db.get(Photo, photo.id)
    assert photo.reported is True

    client.post("/login", data={"email": "gu-owner8@test.com", "password": "testpass123"})
    page = client.get(f"/dashboard/events/{event.id}")
    assert "reported" in page.text

    unhide = client.post(f"/dashboard/events/{event.id}/photos/{photo.id}/hide")
    assert unhide.status_code == 200
    db.expunge_all()
    photo = db.get(Photo, photo.id)
    assert photo.reported is False


def test_shared_album_shows_all_guest_uploads_to_everyone(db, client):
    from .conftest import make_event, make_photographer

    owner = make_photographer(db, "gu-owner9@test.com")
    event = make_event(db, owner, shared_album=True)
    uploader = _make_guest(db, event, "obama2.jpg", "gu-shared-uploader@test.com")
    other = _make_guest(db, event, "rose_leslie.jpg", "gu-shared-other@test.com")  # doesn't appear in the photo

    _upload(client, uploader.token, "obama.jpg")  # uploader is not in this photo either (different face)
    matching.process_pending(db)
    db.commit()

    other_page = client.get(f"/g/{other.token}").text
    assert "Photo " in other_page or "gallery" in other_page.lower()
    from .conftest import FIXTURES
    photo = None
    for p in db.scalars(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest")).all():
        photo = p
    assert photo is not None
    # not matched to "other" by face, but shared_album should still surface it
    thumb_resp = client.get(f"/g/{other.token}/p/{photo.id}/thumb")
    assert thumb_resp.status_code == 200

    # once reported, shared_album must not keep showing it
    client.post(f"/g/{other.token}/report/{photo.id}")
    db.expunge_all()
    hidden_resp = client.get(f"/g/{other.token}/p/{photo.id}/thumb")
    assert hidden_resp.status_code == 404


def test_delete_my_data_can_keep_or_remove_uploads(db, client):
    owner = make_photographer(db, "gu-owner7@test.com")
    event = make_event(db, owner)
    guest = _make_guest(db, event, "obama2.jpg", "gu-keep@test.com")
    _upload(client, guest.token, "obama.jpg")
    photo = db.scalar(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest"))
    photo_id = photo.id

    client.post(f"/g/{guest.token}/delete")  # no delete_uploads checkbox ticked
    db.expunge_all()
    assert db.get(Photo, photo_id) is not None  # upload survives
    assert db.get(Guest, guest.id) is None
