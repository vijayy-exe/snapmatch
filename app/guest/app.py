"""Guest-facing app: welcome, selfie, gallery. This is the only port given to the
tunnel (docs/11 architecture rule 1) -- it must never serve an admin route."""
from __future__ import annotations

import io
import logging
import re
import zipfile
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import mailer, pool
from .. import storage as storage_mod
from ..config import BASE_DIR, settings
from ..db import Event, Guest, Match, Photo, get_db, init_db, new_token, utcnow
from ..matching import match_guest
from ..web import rate_limit, render

CONSENT_VERSION = "2026-11-v1"
MAX_SELFIE_BYTES = 12 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
log = logging.getLogger("snapmatch.guest")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="SnapMatch guest", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")


def open_event(public_id: str, db: Session) -> Event:
    event = db.scalar(select(Event).where(Event.public_id == public_id))
    if not event:
        raise HTTPException(404, "This event link is not valid.")
    return event


@app.get("/e/{public_id}", response_class=HTMLResponse)
def guest_form(public_id: str, request: Request, db: Session = Depends(get_db)):
    event = open_event(public_id, db)
    return render(request, "guest_form.html", event=event)


@app.post("/e/{public_id}", response_class=HTMLResponse)
async def guest_submit(public_id: str, request: Request, email: str = Form(...), selfie: UploadFile = File(...),
                       consent: str = Form("off"), adult: str = Form("off"), db: Session = Depends(get_db)):
    event = open_event(public_id, db)
    rate_limit(request, "guest", 8, 3600)

    def fail(msg: str, reason: str = ""):
        if reason:
            log.info("selfie rejected for event %s: %s", event.id, reason)
        return render(request, "guest_form.html", 400, event=event, error=msg, email=email)

    if not event.guests_open:
        return fail("The photographer has closed photo requests for this event.")
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        return fail("Please enter a valid email address.")
    if consent != "on" or adult != "on":
        return fail("Please tick both boxes to continue.")
    data = await selfie.read(MAX_SELFIE_BYTES + 1)
    if len(data) > MAX_SELFIE_BYTES:
        return fail("That photo is too large. Please try again.")
    try:
        result = await pool.detect_selfie(data)  # selfie stays in memory only
    except Exception:  # noqa: BLE001
        return fail("We could not read that photo. Please take a new selfie.")
    finally:
        del data

    # docs/14 "Matching rules": exactly one face, big enough, sharp enough -- reject
    # rather than guess (the v1 draft took the largest face when there were several).
    if result.faces_found == 0:
        return fail("We could not see a face. Try again in better light, facing the camera.", "no_face")
    if result.faces_found > 1:
        return fail("We found more than one face. Take a selfie with just you.", "many_faces")
    if result.height_px < settings.selfie_min_face_px:
        return fail("Move a little closer to the camera.", "too_small")
    if result.blur_score < settings.selfie_min_sharpness:
        return fail("Move a little closer to the camera.", "blurry")

    guest = db.scalar(select(Guest).where(Guest.event_id == event.id, Guest.email == email))
    if guest:  # same person trying again: replace their face and start over
        guest.embedding = result.embedding
        guest.token = new_token()
        guest.consented_at = utcnow()
        guest.consent_text_version = CONSENT_VERSION
        guest.verified_at = None
        for m in list(guest.matches):
            db.delete(m)
    else:
        guest = Guest(event_id=event.id, email=email, embedding=result.embedding,
                      consent_text_version=CONSENT_VERSION)
        db.add(guest)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return fail("Please try again.")
    found = match_guest(db, guest)
    db.flush()
    # Everything found so far is covered by the confirmation email
    for m in db.scalars(select(Match).where(Match.guest_id == guest.id)).all():
        m.notified = True
    db.commit()
    if event.delivery_email:
        guest.email_opt_in = True
        db.commit()
        mailer.send_confirm(email, event.name, guest.token, found)
    return render(request, "guest_sent.html", event=event, email=email)


def guest_by_token(token: str, db: Session) -> Guest:
    guest = db.scalar(select(Guest).where(Guest.token == token))
    if not guest:
        raise HTTPException(404, "This link has expired or the data was deleted.")
    return guest


def visible_photos(db: Session, guest: Guest) -> list[Photo]:
    return db.scalars(select(Photo).join(Match).where(Match.guest_id == guest.id, Match.hidden.is_(False))
                      .order_by(Photo.id)).all()


@app.get("/g/{token}", response_class=HTMLResponse)
def gallery(token: str, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    if not guest.verified_at:
        guest.verified_at = utcnow()
        guest.last_notified_at = utcnow()
    guest.last_seen_at = utcnow()
    db.commit()
    return render(request, "gallery.html", guest=guest, event=guest.event, photos=visible_photos(db, guest))


def guest_photo_or_404(db: Session, guest: Guest, photo_id: int) -> Photo:
    m = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo_id, Match.hidden.is_(False)))
    if not m:
        raise HTTPException(404)
    return m.photo


@app.get("/g/{token}/p/{photo_id}/{variant}")
def guest_photo(token: str, photo_id: int, variant: str, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    photo = guest_photo_or_404(db, guest, photo_id)
    if variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    headers = {"Content-Disposition": f'attachment; filename="{photo.id}.jpg"'} if variant == "original" else {}
    return FileResponse(storage_mod.photo_path(photo.event_id, photo.storage_key, variant),
                        media_type="image/jpeg", headers=headers)


@app.get("/g/{token}/download.zip")
def guest_zip(token: str, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    photos = visible_photos(db, guest)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # JPEGs do not compress further
        for i, p in enumerate(photos, 1):
            z.write(storage_mod.photo_path(p.event_id, p.storage_key, "original"), f"photo-{i:04d}.jpg")
    buf.seek(0)
    name = re.sub(r"[^A-Za-z0-9]+", "-", guest.event.name).strip("-") or "photos"
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.post("/g/{token}/hide/{photo_id}")
def guest_hide(token: str, photo_id: int, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    m = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo_id))
    if m:
        m.hidden = True
        db.commit()
    return RedirectResponse(f"/g/{token}", 303)


@app.post("/g/{token}/delete", response_class=HTMLResponse)
def guest_delete(token: str, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    event_name = guest.event.name
    db.delete(guest)  # removes face vector, email and matches
    db.commit()
    return render(request, "message.html", title="Your data is deleted",
                  body=f"We removed your email and face data for {event_name}. Photos taken by the photographer are not affected.")


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return render(request, "privacy.html")


@app.get("/healthz")
def healthz():
    return {"ok": True}
