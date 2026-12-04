"""Phase 1 parts 2-4: multi-frame selfies, and the "Is this you?" step.

The crop-URL tests matter more than they look: a face crop is the one place the
app deliberately shows a guest a face that may not be theirs, so the signature
and the "is this face even a candidate for you" check are the only things
standing between a curious guest and fishing through every face at the event.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image
from sqlalchemy import select

from app import matching, signing
from app.db import Face, Guest, GuestVector, Match, Photo
from app.faces import to_bytes

from .conftest import FIXTURES, make_event, make_organiser
from .test_matching_bands import GOOD_FACE_PX, add_guest, add_photo, v


def _blank_jpeg(size=(300, 300)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(10, 10, 10)).save(buf, "JPEG")
    return buf.getvalue()


def _frames(*payloads) -> list[tuple[str, tuple[str, bytes, str]]]:
    """Several files under the same `selfie` field, the way the camera path posts."""
    return [("selfie", (f"f{i}.jpg", data, "image/jpeg")) for i, data in enumerate(payloads)]


# --------------------------------------------------------------------------
# Part 2: several frames per selfie
# --------------------------------------------------------------------------

def test_three_good_frames_make_one_guest_with_an_averaged_vector(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    face = (FIXTURES / "obama2.jpg").read_bytes()
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                             files=_frames(face, face, face),
                             data={"consent": "on", "adult": "on"})
    assert resp.status_code == 200, resp.text
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id)).all()
    assert len(guests) == 1, "three frames are one selfie, not three guests"
    vectors = db.scalars(select(GuestVector).where(GuestVector.guest_id == guests[0].id)).all()
    assert [v_.kind for v_ in vectors] == ["selfie"]


def test_one_bad_frame_among_good_ones_is_dropped_not_fatal(db, guest_client):
    """The whole reason for several frames: one blink or blurred frame should cost
    the guest nothing, rather than sending them back to retake."""
    make_organiser(db)
    event = make_event(db)
    face = (FIXTURES / "obama2.jpg").read_bytes()
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                             files=_frames(face, _blank_jpeg(), face),
                             data={"consent": "on", "adult": "on"})
    assert resp.status_code == 200, resp.text
    assert db.scalar(select(Guest).where(Guest.event_id == event.id)) is not None


def test_all_frames_bad_still_reports_a_usable_reason(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                             files=_frames(_blank_jpeg(), _blank_jpeg()),
                             data={"consent": "on", "adult": "on"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "no_face"


def test_single_frame_still_works(db, guest_client):
    """The LAN-mode / camera-refused fallback posts exactly one file."""
    make_organiser(db)
    event = make_event(db)
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                             files=_frames((FIXTURES / "obama2.jpg").read_bytes()),
                             data={"consent": "on", "adult": "on"})
    assert resp.status_code == 200, resp.text


def test_selfie_response_carries_candidate_count(db, guest_client):
    make_organiser(db)
    event = make_event(db)
    resp = guest_client.post(f"/api/e/{event.public_id}/selfie",
                             files=_frames((FIXTURES / "obama2.jpg").read_bytes()),
                             data={"consent": "on", "adult": "on"})
    assert resp.status_code == 200
    assert "candidates_count" in resp.json()


# --------------------------------------------------------------------------
# Part 4: candidates, crops, Me / Not me
# --------------------------------------------------------------------------

def _photo_on_disk(db, event, vec, size=(800, 600)) -> tuple[Photo, Face]:
    """A photo with a real web-size file on disk, so the crop route has something
    to cut from, plus one face row at a known box."""
    from app import storage
    photo = add_photo(db, event, [vec])
    photo.width, photo.height = size
    db.flush()
    path = storage.photo_path(event.id, photo.storage_key, "web")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(120, 90, 60)).save(path, "JPEG")
    face = db.scalar(select(Face).where(Face.photo_id == photo.id))
    face.box = "100,100,300,300"
    db.commit()
    return photo, face


def test_candidates_offers_maybe_faces_with_signed_crops(db, guest_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    _photo_on_disk(db, event, v(0.58))  # a maybe
    matching.rematch_event(db, event.id)
    db.commit()

    resp = guest_client.get("/api/me/candidates", headers={"X-Guest-Token": guest.token})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 1
    assert items[0]["band"] == "maybe"
    assert "/img/face/" in items[0]["crop"]
    assert resp.json()["event_public_id"] == event.public_id


def test_face_crop_is_served_for_a_real_candidate(db, guest_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    _photo_on_disk(db, event, v(0.58))
    matching.rematch_event(db, event.id)
    db.commit()

    url = guest_client.get("/api/me/candidates",
                           headers={"X-Guest-Token": guest.token}).json()["items"][0]["crop"]
    resp = guest_client.get(url)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(resp.content)) as img:
        # Exactly the target, not merely under it: thumbnail() only shrinks, so a
        # face that is small in the web-size image used to come back ~60px and the
        # browser upscaled it badly. The guest has to be able to recognise it.
        assert max(img.size) == 160


def test_tampered_crop_signature_is_refused(db, guest_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    _photo_on_disk(db, event, v(0.58))
    matching.rematch_event(db, event.id)
    db.commit()

    url = guest_client.get("/api/me/candidates",
                           headers={"X-Guest-Token": guest.token}).json()["items"][0]["crop"]
    assert guest_client.get(url.replace("s=", "s=x")).status_code == 403
    # Re-pointing a valid signature at a different face id must not work either.
    face_id = int(url.split("/img/face/")[1].split("?")[0])
    assert guest_client.get(url.replace(f"/img/face/{face_id}",
                                        f"/img/face/{face_id + 1}")).status_code == 403


def test_crop_of_a_face_that_is_not_your_candidate_is_404(db, guest_client):
    """A correctly signed URL is still not enough: the face has to actually be
    within this guest's maybe_threshold, or a guest could sign their way through
    every face at the event."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    _, stranger = _photo_on_disk(db, event, v(5.00))  # nowhere near this guest
    db.commit()

    url = signing.face_crop_url(stranger.id, guest.id)
    assert guest_client.get(url).status_code == 404


def test_me_confirms_the_match_and_records_a_reference_vector(db, guest_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo, face = _photo_on_disk(db, event, v(0.58))
    matching.rematch_event(db, event.id)
    db.commit()

    resp = guest_client.post(f"/api/me/candidates/{face.id}",
                             headers={"X-Guest-Token": guest.token}, data={"answer": "me"})
    assert resp.status_code == 200

    match = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo.id))
    db.refresh(match)
    assert match.confirmed and match.band == "strong"
    kinds = [r.kind for r in db.scalars(select(GuestVector).where(GuestVector.guest_id == guest.id)).all()]
    assert "confirmed" in kinds


def test_not_me_drops_the_match_and_blocks_that_face(db, guest_client):
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo, face = _photo_on_disk(db, event, v(0.58))
    matching.rematch_event(db, event.id)
    db.commit()

    resp = guest_client.post(f"/api/me/candidates/{face.id}",
                             headers={"X-Guest-Token": guest.token}, data={"answer": "not_me"})
    assert resp.status_code == 200

    assert db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo.id)) is None
    kinds = [r.kind for r in db.scalars(select(GuestVector).where(GuestVector.guest_id == guest.id)).all()]
    assert "negative" in kinds
    # And it stays gone through a later recompute.
    matching.rematch_event(db, event.id)
    db.commit()
    assert db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo.id)) is None


def test_maybe_photos_are_not_in_the_feed_or_behind_an_image_url(db, guest_client):
    """Rule 6: a maybe is never a photo the guest can see, only one they can be
    asked about."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo, _ = _photo_on_disk(db, event, v(0.58))
    matching.rematch_event(db, event.id)
    db.commit()

    feed = guest_client.get("/api/g/feed", headers={"X-Guest-Token": guest.token})
    assert feed.status_code == 200
    assert [i for i in feed.json()["items"] if i["id"] == photo.id] == []

    resp = guest_client.get(signing.image_url(photo.id, "web", guest.id))
    assert resp.status_code == 404


# --------------------------------------------------------------------------
# Feed removals (found live: broken-image question marks in a real gallery)
# --------------------------------------------------------------------------

def test_feed_reports_the_authoritative_id_list(db, guest_client):
    """`items` is incremental and only ever adds. `ids` is the full current set,
    which is the only way a client can learn a photo stopped being theirs."""
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    guest = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.10)])
    matching.rematch_event(db, event.id)
    db.commit()

    body = guest_client.get("/api/g/feed", headers={"X-Guest-Token": guest.token}).json()
    assert body["ids"] == [photo.id]


def test_a_nearer_late_guest_removes_the_photo_from_the_first_guests_feed(db, guest_client):
    """The exact bug seen live: guest 5 signed up later, "one face one guest" gave
    them photos guest 4 had already been shown, and guest 4's page kept the tiles
    pointing at image URLs the server then refused -- question marks in the grid.

    The image 404 is correct (the photo is not theirs). What was missing was any
    way for the client to know, which `ids` now provides.
    """
    make_organiser(db)
    event = make_event(db, match_threshold=0.55, maybe_threshold=0.60)
    early = add_guest(db, event, v(0.00))
    photo = add_photo(db, event, [v(0.50)])
    matching.rematch_event(db, event.id)
    db.commit()

    body = guest_client.get("/api/g/feed", headers={"X-Guest-Token": early.token}).json()
    assert body["ids"] == [photo.id]
    assert [i["id"] for i in body["items"]] == [photo.id]

    late = add_guest(db, event, v(0.48))  # clearly nearer -- takes the face
    db.commit()
    matching.rematch_guest(db, late.id)
    db.commit()

    body = guest_client.get("/api/g/feed", headers={"X-Guest-Token": early.token}).json()
    assert body["ids"] == [], "the feed must say the photo is gone, not just stop mentioning it"
    assert body["total"] == 0
    # And the image really is refused, which is what produced the question mark.
    assert guest_client.get(signing.image_url(photo.id, "thumb", early.id)).status_code == 404
    # The late guest has it instead.
    assert guest_client.get("/api/g/feed",
                            headers={"X-Guest-Token": late.token}).json()["ids"] == [photo.id]


# --------------------------------------------------------------------------
# Stored-original cap (5 Dec): the difference between 32.5 GB and 5.6 GB for a
# 4,000-photo event on a laptop that has to last the whole day.
# --------------------------------------------------------------------------

def test_stored_original_is_capped_and_dimensions_match_the_file(db, monkeypatch):
    """The reported width/height must describe the *stored* file, not the upload.

    Face boxes are recorded in the coordinate space of the image that gets
    detected -- which is this file -- and the face-crop route scales them by
    web.width / photo.width. Reporting the pre-cap size would skew every crop.
    """
    from app import storage
    from app.config import settings

    monkeypatch.setattr(settings, "original_max_side", 800)
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), color=(90, 120, 150)).save(buf, "JPEG")

    make_organiser(db)
    event = make_event(db)
    key, w, h, _ = storage.save_photo(event.id, buf.getvalue())

    assert (w, h) == (800, 533), "reported size must be the capped size"
    with Image.open(storage.photo_path(event.id, key, "original")) as stored:
        assert stored.size == (w, h), "and must match the file actually on disk"


def test_original_cap_can_be_turned_off(db, monkeypatch):
    """SNAP_ORIGINAL_MAX_SIDE=0 keeps the full resolution, for anyone who wants
    the working copy to be an archive too."""
    from app import storage
    from app.config import settings

    monkeypatch.setattr(settings, "original_max_side", 0)
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), color=(90, 120, 150)).save(buf, "JPEG")

    make_organiser(db)
    event = make_event(db)
    _, w, h, _ = storage.save_photo(event.id, buf.getvalue())
    assert (w, h) == (3000, 2000)
