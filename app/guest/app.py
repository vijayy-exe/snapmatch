"""Guest-facing app: welcome, selfie, gallery. This is the only port given to the
tunnel (docs/11 architecture rule 1) -- it must never serve an admin route."""
from __future__ import annotations

import io
import logging
import re
import zipfile
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import links, pool
from .. import storage as storage_mod
from ..color import accent_tokens
from ..config import BASE_DIR, settings
from ..db import Event, Guest, Match, Photo, get_db, init_db, utcnow
from ..i18n_loader import DEFAULT_LANGUAGE, all_strings
from ..matching import match_guest
from ..web import rate_limit, render

CONSENT_VERSION = "2026-11-v1"
MAX_SELFIE_BYTES = 12 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
log = logging.getLogger("snapmatch.guest")

# docs/14 API table: "Rate limit 6 per 10 min per IP, max 12 MB". docs/15 separately
# notes that shared venue Wi-Fi means many guests behind one IP, suggesting a much
# higher number (60 per 10 min) tuned in doc 16 -- SNAP_GUEST_RATE_LIMIT lets the
# organiser raise it for that case without a code change.
SELFIE_RATE_WINDOW = 600


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="SnapMatch guest", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")


@app.exception_handler(HTTPException)
async def guest_facing_error(request: Request, exc: HTTPException) -> Response:
    # API calls still get a plain JSON error; guest pages (G1 "event not found"/
    # "event closed" etc, docs/13) get a real styled page instead of raw JSON.
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "http_error", "message": str(exc.detail)}, status_code=exc.status_code)
    title = "Not found" if exc.status_code == 404 else "Something went wrong"
    return render(request, "message.html", exc.status_code, title=title, body=str(exc.detail))


def open_event(public_id: str, db: Session) -> Event:
    event = db.scalar(select(Event).where(Event.public_id == public_id))
    if not event:
        raise HTTPException(404, "This event link is not valid.")
    return event


def event_accent_style(event: Event) -> str:
    tokens = accent_tokens(event.accent_color)
    return f"--accent:{tokens.accent};--on-accent:{tokens.on_accent}"


@app.get("/e/{public_id}", response_class=HTMLResponse)
def guest_form(public_id: str, request: Request, db: Session = Depends(get_db)):
    event = open_event(public_id, db)
    photo_count = db.scalar(select(func.count()).select_from(Photo).where(Photo.event_id == event.id)) or 0
    return render(request, "guest_form.html", event=event, photo_count=photo_count,
                 i18n=all_strings(), default_lang=DEFAULT_LANGUAGE, accent_style=event_accent_style(event))


@app.post("/api/e/{public_id}/selfie")
async def api_selfie(public_id: str, request: Request, selfie: UploadFile = File(...),
                     consent: str = Form("off"), adult: str = Form("off"), db: Session = Depends(get_db)):
    """docs/14 API table. No email here -- docs/11: email is an optional extra
    captured later (G4/G8), never required to get a gallery. A new guest row (and
    token) is created every time; there is no longer an (event, email) identity to
    match against, by design (docs/11 data model: email is nullable, the per-event
    unique-email rule is gone). The "same person as before" case is handled entirely
    client side, via the returning-guest localStorage shortcut (G1)."""
    event = open_event(public_id, db)

    def fail(reason: str, message: str, status: int = 400) -> JSONResponse:
        log.info("selfie rejected for event %s: %s", event.id, reason)
        return JSONResponse({"error": reason, "message": message}, status_code=status)

    try:
        rate_limit(request, "selfie", settings.selfie_rate_limit, SELFIE_RATE_WINDOW)
    except HTTPException:
        return fail("rate_limit", "Please wait a few minutes and try again.", 429)

    if not event.guests_open:
        return fail("event_closed", "The photographer has closed photo requests for this event.", 403)
    if consent != "on" or adult != "on":
        return fail("consent_required", "Please tick both boxes to continue.")
    data = await selfie.read(MAX_SELFIE_BYTES + 1)
    if len(data) > MAX_SELFIE_BYTES:
        return fail("too_large", "That photo is too large. Please try again.")
    try:
        result = await pool.detect_selfie(data)  # selfie stays in memory only
    except Exception:  # noqa: BLE001
        return fail("unreadable", "We could not read that photo. Please take a new selfie.")
    finally:
        del data

    # docs/14 "Matching rules": exactly one face, big enough, sharp enough -- reject
    # rather than guess (the v1 draft took the largest face when there were several).
    if result.faces_found == 0:
        return fail("no_face", "We could not see a face. Try again in better light, facing the camera.")
    if result.faces_found > 1:
        return fail("many_faces", "We found more than one face. Take a selfie with just you.")
    if result.height_px < settings.selfie_min_face_px:
        return fail("too_small", "Move a little closer to the camera.")
    if result.blur_score < settings.selfie_min_sharpness:
        return fail("blurry", "Move a little closer to the camera.")

    guest = Guest(event_id=event.id, embedding=result.embedding, consent_text_version=CONSENT_VERSION)
    db.add(guest)
    db.flush()
    found = match_guest(db, guest)
    for m in db.scalars(select(Match).where(Match.guest_id == guest.id)).all():
        m.notified = True
    db.commit()
    return JSONResponse({"token": guest.token, "matches_count": found,
                        "gallery_url": links.gallery_link(guest.token)})


@app.post("/api/g/{token}/email")
def api_email(token: str, email: str = Form(...), db: Session = Depends(get_db)):
    """G4/G8 "Email me the link" (docs/14): opts a guest in to email, when the event
    has turned that extra on. Does not itself send anything yet -- queued delivery
    with the daily cap and templates is T9's job; this just records the address."""
    guest = guest_by_token(token, db)
    if not guest.event.delivery_email:
        raise HTTPException(403, "This event does not use email.")
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Please enter a valid email address.")
    guest.email = email
    guest.email_opt_in = True
    db.commit()
    return JSONResponse({"ok": True})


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
