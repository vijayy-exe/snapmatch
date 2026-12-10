"""Export/import a single event as a zip (docs/15 "Backup and export": "'Export
event' to a zip that another SnapMatch install can import, for moving to a
better laptop").

What's carried over: the event itself (including its public_id and status, so
a printed QR/poster and a relay registration both keep working unchanged after
the move), its photos (whichever of original/web/thumb exist, plus their rows),
faces (detection box, quality signals, embedding), guests (selfie embedding,
token, consent, email -- token is kept too, so a guest's already-saved gallery
link keeps working) and their matches (band/confirmed/hidden/distance).

What's deliberately left out: `GuestVector` rows of kind "confirmed"/"negative"
(see that class's docstring in app/db.py -- adaptive matching from a guest
saying "Me"/"Not me" to a specific photo). Each one is tied to a
`source_face_id`, and faces get new ids on import; re-linking them for a
refinement signal that only sharpens matching slightly isn't worth the added
complexity here. Matching still works from scratch from each guest's own
selfie vector (kind="selfie"), which is carried over.

Streaming convention matches app/guest/app.py's api_zip: one open ZipFile over
a growing BytesIO, flushed after each entry, ZIP_STORED since JPEGs don't
compress further.
"""
from __future__ import annotations

import base64
import io
import json
import zipfile
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import storage
from .db import Event, Face, Guest, GuestVector, Match, Photo

FORMAT = "snapmatch-event-export"
FORMAT_VERSION = 1
PHOTO_VARIANTS = ("original", "web", "thumb")


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def _parse_iso(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ImportError_(ValueError):
    """Raised for a zip that isn't a SnapMatch event export, or that was already
    imported on this install (public_id/token collision)."""


def export_event_zip(db: Session, event: Event):
    """Generator yielding zip bytes chunks for a single event."""
    photos = db.scalars(select(Photo).where(Photo.event_id == event.id).order_by(Photo.id)).all()
    photo_index = {p.id: i for i, p in enumerate(photos)}
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id).order_by(Guest.id)).all()
    guest_index = {g.id: i for i, g in enumerate(guests)}
    guest_ids = list(guest_index)
    faces = db.scalars(select(Face).where(Face.event_id == event.id).order_by(Face.id)).all()
    vectors = (db.scalars(select(GuestVector).where(GuestVector.guest_id.in_(guest_ids),
                                                     GuestVector.kind == "selfie")).all() if guest_ids else [])
    matches = db.scalars(select(Match).where(Match.guest_id.in_(guest_ids))).all() if guest_ids else []

    manifest = {
        "format": FORMAT, "version": FORMAT_VERSION, "exported_at": _iso(_now()),
        "event": {
            "public_id": event.public_id, "status": event.status,
            "name": event.name, "event_date": event.event_date, "subtitle": event.subtitle,
            "accent_color": event.accent_color, "welcome_line": event.welcome_line,
            "tamil_enabled": event.tamil_enabled, "show_branding_footer": event.show_branding_footer,
            "delivery_email": event.delivery_email, "guest_zip_size": event.guest_zip_size,
            "retention_days": event.retention_days, "guest_view_until": event.guest_view_until,
            "match_threshold": event.match_threshold, "maybe_threshold": event.maybe_threshold,
            "guests_open": event.guests_open,
            "pin_enabled": event.pin_enabled, "guest_pin": event.guest_pin,
        },
        "photos": [{
            "key": p.storage_key, "original_name": p.original_name, "sha1": p.sha1, "status": p.status,
            "error": p.error, "face_count": p.face_count, "width": p.width, "height": p.height,
            "source": p.source, "hidden": p.hidden, "seq": p.seq, "created_at": _iso(p.created_at),
        } for p in photos],
        "faces": [{
            "photo_index": photo_index[f.photo_id], "box": f.box,
            "embedding_b64": base64.b64encode(f.embedding).decode(),
            "height_px": f.height_px, "det_score": f.det_score, "sharpness": f.sharpness,
        } for f in faces if f.photo_id in photo_index],
        "guests": [{
            "token": g.token, "email": g.email, "email_opt_in": g.email_opt_in,
            "embedding_b64": base64.b64encode(g.embedding).decode() if g.embedding else None,
            "consent_text_version": g.consent_text_version, "consented_at": _iso(g.consented_at),
            "verified_at": _iso(g.verified_at), "last_seen_at": _iso(g.last_seen_at),
            "created_at": _iso(g.created_at),
        } for g in guests],
        "guest_vectors": [{
            "guest_index": guest_index[v.guest_id], "vector_b64": base64.b64encode(v.vector).decode(),
            "created_at": _iso(v.created_at),
        } for v in vectors if v.guest_id in guest_index],
        "matches": [{
            "guest_index": guest_index[m.guest_id], "photo_index": photo_index[m.photo_id],
            "distance": m.distance, "hidden": m.hidden, "band": m.band, "confirmed": m.confirmed,
            "seq": m.seq, "created_at": _iso(m.created_at),
        } for m in matches if m.guest_id in guest_index and m.photo_id in photo_index],
    }

    buf = io.BytesIO()
    pos = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        buf.seek(pos)
        chunk = buf.read()
        pos = buf.tell()
        if chunk:
            yield chunk

        for p in photos:
            for variant in PHOTO_VARIANTS:
                path = storage.photo_path(event.id, p.storage_key, variant)
                if not path.exists():
                    continue
                z.writestr(f"photos/{p.storage_key}/{variant}.jpg", path.read_bytes())
                buf.seek(pos)
                chunk = buf.read()
                pos = buf.tell()
                if chunk:
                    yield chunk

        for name in storage.BRANDING_NAMES:
            path = storage.branding_path(event.id, name)
            if not path.exists():
                continue
            z.writestr(f"branding/{name}.jpg", path.read_bytes())
            buf.seek(pos)
            chunk = buf.read()
            pos = buf.tell()
            if chunk:
                yield chunk

    buf.seek(pos)
    tail = buf.read()
    if tail:
        yield tail


def import_event_zip(db: Session, data: bytes) -> Event:
    """Returns the newly created Event. Raises ImportError_ if `data` isn't a
    SnapMatch event export, or if its public_id/guest tokens already exist on
    this install (most likely: the same export imported twice)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        manifest = json.loads(zf.read("manifest.json"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise ImportError_("That file is not a SnapMatch event export.") from exc
    if manifest.get("format") != FORMAT:
        raise ImportError_("That file is not a SnapMatch event export.")

    ev = manifest["event"]
    event = Event(
        public_id=ev["public_id"], status=ev["status"],
        name=ev["name"], event_date=ev["event_date"], subtitle=ev["subtitle"],
        accent_color=ev["accent_color"], welcome_line=ev["welcome_line"],
        tamil_enabled=ev["tamil_enabled"], show_branding_footer=ev["show_branding_footer"],
        delivery_email=ev["delivery_email"], guest_zip_size=ev["guest_zip_size"],
        retention_days=ev["retention_days"], guest_view_until=ev["guest_view_until"],
        match_threshold=ev["match_threshold"], maybe_threshold=ev["maybe_threshold"],
        guests_open=ev["guests_open"],
        # .get() with a default: older exports (before T19) never had these keys.
        pin_enabled=ev.get("pin_enabled", False), guest_pin=ev.get("guest_pin", ""),
    )
    db.add(event)
    try:
        db.flush()  # need event.id for photo/face rows and storage paths below
    except Exception as exc:  # noqa: BLE001 -- IntegrityError on a reused public_id
        db.rollback()
        raise ImportError_("This event has already been imported on this install.") from exc

    photos = []
    for p in manifest["photos"]:
        photo = Photo(event_id=event.id, original_name=p["original_name"], storage_key=p["key"],
                     sha1=p["sha1"], status=p["status"], error=p["error"], face_count=p["face_count"],
                     width=p["width"], height=p["height"], source=p["source"], hidden=p["hidden"],
                     seq=p["seq"], created_at=_parse_iso(p["created_at"]) or _now())
        db.add(photo)
        photos.append(photo)
    db.flush()

    for p, photo in zip(manifest["photos"], photos):
        for variant in PHOTO_VARIANTS:
            try:
                file_data = zf.read(f"photos/{p['key']}/{variant}.jpg")
            except KeyError:
                continue
            storage.write_photo_variant(event.id, p["key"], variant, file_data)

    for name in storage.BRANDING_NAMES:
        try:
            file_data = zf.read(f"branding/{name}.jpg")
        except KeyError:
            continue
        storage.save_branding_image(event.id, name, file_data)
        setattr(event, "cover_photo" if name == "cover" else "logo", name)

    for f in manifest["faces"]:
        photo = photos[f["photo_index"]]
        db.add(Face(photo_id=photo.id, event_id=event.id, embedding=base64.b64decode(f["embedding_b64"]),
                   box=f["box"], height_px=f["height_px"], det_score=f["det_score"], sharpness=f["sharpness"]))

    guests = []
    for g in manifest["guests"]:
        guest = Guest(event_id=event.id, email=g["email"], email_opt_in=g["email_opt_in"],
                      embedding=base64.b64decode(g["embedding_b64"]) if g["embedding_b64"] else b"",
                      token=g["token"], consent_text_version=g["consent_text_version"],
                      consented_at=_parse_iso(g["consented_at"]) or _now(),
                      verified_at=_parse_iso(g["verified_at"]), last_seen_at=_parse_iso(g["last_seen_at"]),
                      created_at=_parse_iso(g["created_at"]) or _now())
        db.add(guest)
        guests.append(guest)
    try:
        db.flush()  # need guest ids below; also where a reused token would collide
    except Exception as exc:  # noqa: BLE001 -- IntegrityError on a reused guest token
        db.rollback()
        raise ImportError_("This event has already been imported on this install.") from exc

    for v in manifest["guest_vectors"]:
        db.add(GuestVector(guest_id=guests[v["guest_index"]].id, kind="selfie",
                          vector=base64.b64decode(v["vector_b64"]),
                          created_at=_parse_iso(v["created_at"]) or _now()))

    for m in manifest["matches"]:
        db.add(Match(guest_id=guests[m["guest_index"]].id, photo_id=photos[m["photo_index"]].id,
                    distance=m["distance"], hidden=m["hidden"], band=m["band"], confirmed=m["confirmed"],
                    seq=m["seq"], created_at=_parse_iso(m["created_at"]) or _now()))

    db.commit()
    return event
