"""T16 "Backup and export" (docs/15): export an event to a zip, import it back
(on the same install, simulating a move to another one) and check that photos,
faces, guests and matches all survive with matching intact."""
from __future__ import annotations

import io
import zipfile

from sqlalchemy import select

from app import export_import, storage
from app.db import Event, Face, Guest, GuestVector, Match, Photo

from .conftest import FIXTURES, make_event, make_organiser


def _build_full_event(db):
    event = make_event(db, name="Priya and Arjun", accent_color="#1F3A5F")
    data = (FIXTURES / "obama2.jpg").read_bytes()
    key, width, height, sha1 = storage.save_photo(event.id, data)
    photo = Photo(event_id=event.id, original_name="obama2.jpg", storage_key=key, sha1=sha1,
                 status="done", face_count=1, width=width, height=height)
    db.add(photo)
    db.flush()
    db.add(Face(photo_id=photo.id, event_id=event.id, embedding=b"\x01\x02\x03\x04",
               box="10,10,50,50", height_px=40, det_score=0.9, sharpness=80.0))

    guest = Guest(event_id=event.id, email="guest@example.com", embedding=b"\x05\x06\x07\x08",
                 consent_text_version="v1")
    db.add(guest)
    db.flush()
    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=b"\x05\x06\x07\x08"))
    db.add(Match(guest_id=guest.id, photo_id=photo.id, distance=0.3, band="strong", confirmed=True))
    db.commit()
    storage.save_branding_image(event.id, "logo", data)
    event.logo = "logo"
    db.commit()
    return event


def test_export_zip_contains_manifest_and_photo_files(db):
    event = _build_full_event(db)
    chunks = list(export_import.export_event_zip(db, event))
    buf = io.BytesIO(b"".join(chunks))
    with zipfile.ZipFile(buf) as z:
        names = z.namelist()
        assert "manifest.json" in names
        assert any(n.startswith("photos/") and n.endswith("original.jpg") for n in names)
        assert "branding/logo.jpg" in names


def _delete_event_like_the_real_route(db, event):
    """Mirrors app/admin/app.py delete_event exactly -- public_id and guest tokens
    are unique across the whole install, so a test that imports an export on the
    *same* database (standing in for "a different install" below) must first get
    the source event fully out of the way, the same way an organiser actually
    moving an event to a new laptop would delete it from the old one."""
    storage.delete_event(event.id)
    db.query(Face).filter(Face.event_id == event.id).delete()
    db.delete(event)
    db.commit()


def test_import_recreates_event_photos_faces_guests_and_matches(db):
    make_organiser(db)
    source_event = _build_full_event(db)
    source_public_id, source_token = source_event.public_id, db.scalars(
        select(Guest).where(Guest.event_id == source_event.id)).one().token
    data = b"".join(export_import.export_event_zip(db, source_event))
    _delete_event_like_the_real_route(db, source_event)

    imported = export_import.import_event_zip(db, data)

    assert imported.name == "Priya and Arjun"
    assert imported.accent_color == "#1F3A5F"
    assert imported.public_id == source_public_id  # QR/relay registration keeps working
    assert imported.logo == "logo"

    photos = db.scalars(select(Photo).where(Photo.event_id == imported.id)).all()
    assert len(photos) == 1
    assert storage.photo_path(imported.id, photos[0].storage_key, "original").exists()

    faces = db.scalars(select(Face).where(Face.event_id == imported.id)).all()
    assert len(faces) == 1
    assert faces[0].embedding == b"\x01\x02\x03\x04"

    guests = db.scalars(select(Guest).where(Guest.event_id == imported.id)).all()
    assert len(guests) == 1
    assert guests[0].token == source_token

    vectors = db.scalars(select(GuestVector).where(GuestVector.guest_id == guests[0].id)).all()
    assert len(vectors) == 1 and vectors[0].kind == "selfie"

    matches = db.scalars(select(Match).where(Match.guest_id == guests[0].id)).all()
    assert len(matches) == 1
    assert matches[0].confirmed is True
    assert matches[0].photo_id == photos[0].id  # relinked to the *new* photo row, not the old id


def test_import_rejects_a_non_export_zip(db):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "not an export")
    try:
        export_import.import_event_zip(db, buf.getvalue())
        assert False, "should have raised"
    except export_import.ImportError_ as exc:
        assert "not a SnapMatch event export" in str(exc)


def test_importing_the_same_export_twice_fails_cleanly(db):
    event = _build_full_event(db)
    data = b"".join(export_import.export_event_zip(db, event))
    _delete_event_like_the_real_route(db, event)
    export_import.import_event_zip(db, data)  # first import: fine, standing in for a different install

    try:
        export_import.import_event_zip(db, data)
        assert False, "should have raised on the public_id collision"
    except export_import.ImportError_ as exc:
        assert "already been imported" in str(exc)


def test_export_route_streams_a_zip(db, admin_client):
    make_organiser(db)
    event = _build_full_event(db)
    resp = admin_client.get(f"/dashboard/events/{event.id}/export")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        assert "manifest.json" in z.namelist()


def test_import_route_creates_an_event_from_an_uploaded_zip(db, admin_client):
    make_organiser(db)
    event = _build_full_event(db)
    zip_bytes = b"".join(export_import.export_event_zip(db, event))
    _delete_event_like_the_real_route(db, event)

    resp = admin_client.post("/dashboard/events/import",
                             files={"file": ("export.zip", zip_bytes, "application/zip")})
    assert resp.status_code == 200
    assert "Priya and Arjun" in resp.text


def test_import_route_shows_a_friendly_error_for_a_bad_file(db, admin_client):
    make_organiser(db)
    resp = admin_client.post("/dashboard/events/import",
                             files={"file": ("notes.txt", b"not a zip at all", "text/plain")})
    assert resp.status_code == 400
    assert "not a SnapMatch event export" in resp.text
