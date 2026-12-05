"""SnapMatch web app: photographer dashboard and guest pages."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import os
import re
import time
import zipfile
from collections import defaultdict, deque
from contextlib import asynccontextmanager

import qrcode
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

import numpy as np
from PIL import Image, ImageOps

from . import links, mailer, storage
from .config import BASE_DIR, settings
from .db import Event, Face, Guest, Match, Photo, Photographer, Report, get_db, init_db, new_token, utcnow
from .faces import distances, from_bytes, get_engine, to_bytes
from .matching import Worker, event_stats, match_guest, match_photo

CONSENT_VERSION = "2026-11-v1"
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
MAX_SELFIE_BYTES = 12 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Selfie face detection is CPU bound (0.1-1s). Running it directly in an async route
# would block the one event loop for everyone else. Push it to a thread, capped to
# the number of CPUs so a burst of guests cannot run more detections at once than
# the machine has cores for.
_DETECT_LIMIT = asyncio.Semaphore(os.cpu_count() or 1)

_worker: Worker | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _worker
    init_db()
    if settings.start_worker:
        _worker = Worker()
        _worker.start()
    yield
    if _worker:
        _worker.stop()


app = FastAPI(title="SnapMatch", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                   https_only=settings.base_url.startswith("https"), max_age=14 * 24 * 3600)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "app" / "templates")


def render(request: Request, name: str, status_code: int = 200, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


# ---------- simple per IP rate limit for public endpoints ----------
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(request: Request, key: str, limit: int, window: int) -> None:
    ip = request.client.host if request.client else "unknown"
    q = _hits[f"{key}:{ip}"]
    now = time.time()
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a few minutes.")
    q.append(now)


# ---------- auth ----------
def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, dk = stored.split("$")
        test = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(test.hex(), dk)
    except ValueError:
        return False


def current_user(request: Request, db: Session = Depends(get_db)) -> Photographer:
    uid = request.session.get("uid")
    user = db.get(Photographer, uid) if uid else None
    if not user:
        raise HTTPException(303, headers={"Location": "/login"})
    return user


def owned_event(event_id: int, user: Photographer, db: Session) -> Event:
    event = db.get(Event, event_id)
    if not event or event.owner_id != user.id:
        raise HTTPException(404)
    return event


@app.get("/", response_class=HTMLResponse)
def landing(request: Request):
    return render(request, "landing.html", user_id=request.session.get("uid"))


@app.get("/signup", response_class=HTMLResponse)
def signup_form(request: Request):
    if not settings.allow_signup:
        raise HTTPException(403, "Sign up is closed.")
    return render(request, "auth.html", mode="signup")


@app.post("/signup")
def signup(request: Request, name: str = Form(...), email: str = Form(...), password: str = Form(...),
           db: Session = Depends(get_db)):
    if not settings.allow_signup:
        raise HTTPException(403, "Sign up is closed.")
    email = email.strip().lower()
    if not EMAIL_RE.match(email) or len(password) < 8:
        return render(request, "auth.html", 400, mode="signup", error="Use a valid email and a password of 8+ characters.")
    if db.scalar(select(Photographer).where(Photographer.email == email)):
        return render(request, "auth.html", 400, mode="signup", error="That email already has an account.")
    user = Photographer(name=name.strip()[:200], email=email, password_hash=hash_password(password))
    db.add(user)
    db.commit()
    request.session["uid"] = user.id
    return RedirectResponse("/dashboard", 303)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return render(request, "auth.html", mode="login")


@app.post("/login")
def login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    rate_limit(request, "login", 20, 600)
    user = db.scalar(select(Photographer).where(Photographer.email == email.strip().lower()))
    if not user or not check_password(password, user.password_hash):
        return render(request, "auth.html", 400, mode="login", error="Wrong email or password.")
    request.session["uid"] = user.id
    return RedirectResponse("/dashboard", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)


# ---------- photographer dashboard ----------
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, user: Photographer = Depends(current_user), db: Session = Depends(get_db)):
    events = db.scalars(select(Event).where(Event.owner_id == user.id).order_by(Event.id.desc())).all()
    return render(request, "dashboard.html", user=user, events=[(e, event_stats(db, e)) for e in events])


@app.post("/dashboard/events")
def create_event(name: str = Form(...), event_date: str = Form(""), user: Photographer = Depends(current_user),
                 db: Session = Depends(get_db)):
    event = Event(owner_id=user.id, name=name.strip()[:200] or "Untitled event", event_date=event_date[:20])
    db.add(event)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.get("/dashboard/events/{event_id}", response_class=HTMLResponse)
def event_page(event_id: int, request: Request, user: Photographer = Depends(current_user),
               db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    photos = db.scalars(select(Photo).where(Photo.event_id == event.id, Photo.source == "photographer")
                        .order_by(Photo.id.desc()).limit(300)).all()
    guest_photos = db.scalars(select(Photo).where(Photo.event_id == event.id, Photo.source == "guest")
                              .order_by(Photo.id.desc()).limit(300)).all()
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id).order_by(Guest.id.desc())).all()
    guest_url = links.guest_link(event.code)
    return render(request, "event.html", user=user, event=event, photos=photos, guest_photos=guest_photos,
                  guests=guests, stats=event_stats(db, event), guest_url=guest_url)


@app.get("/dashboard/events/{event_id}/status.json")
def event_status(event_id: int, user: Photographer = Depends(current_user), db: Session = Depends(get_db)):
    return event_stats(db, owned_event(event_id, user, db))


@app.post("/dashboard/events/{event_id}/photos")
async def upload_photos(event_id: int, request: Request, files: list[UploadFile] = File(...),
                        user: Photographer = Depends(current_user), db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    saved, rejected = 0, []
    for f in files:
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            rejected.append(f"{f.filename}: larger than 40 MB")
            continue
        try:
            key, w, h = storage.save_photo(event.id, data)
        except ValueError:
            rejected.append(f"{f.filename}: not an image")
            continue
        db.add(Photo(event_id=event.id, original_name=(f.filename or "photo")[:300], storage_key=key, width=w, height=h))
        saved += 1
    db.commit()
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"saved": saved, "rejected": rejected})
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/settings")
def update_settings(event_id: int, name: str = Form(...), event_date: str = Form(""),
                    match_threshold: float = Form(...), retention_days: int = Form(...),
                    guests_open: str = Form("off"), guest_uploads: str = Form("off"),
                    guest_uploads_need_approval: str = Form("off"), shared_album: str = Form("off"),
                    guest_upload_limit: int = Form(100), user: Photographer = Depends(current_user),
                    db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    event.name = name.strip()[:200] or event.name
    event.event_date = event_date[:20]
    event.match_threshold = min(0.7, max(0.35, match_threshold))
    event.retention_days = min(365, max(1, retention_days))
    event.guests_open = guests_open == "on"
    event.guest_uploads = guest_uploads == "on"
    event.guest_uploads_need_approval = guest_uploads_need_approval == "on"
    event.shared_album = shared_album == "on"
    event.guest_upload_limit = min(1000, max(1, guest_upload_limit))
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/delete")
def delete_event(event_id: int, user: Photographer = Depends(current_user), db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    storage.delete_event(event.id)
    db.query(Face).filter(Face.event_id == event.id).delete()
    db.delete(event)
    db.commit()
    return RedirectResponse("/dashboard", 303)


@app.post("/dashboard/events/{event_id}/photos/{photo_id}/delete")
def delete_photo(event_id: int, photo_id: int, user: Photographer = Depends(current_user),
                 db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    photo = db.get(Photo, photo_id)
    if not photo or photo.event_id != event.id:
        raise HTTPException(404)
    storage.delete_photo(event.id, photo.storage_key)
    db.delete(photo)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


def owned_event_photo(event: Event, photo_id: int, db: Session) -> Photo:
    photo = db.get(Photo, photo_id)
    if not photo or photo.event_id != event.id:
        raise HTTPException(404)
    return photo


@app.post("/dashboard/events/{event_id}/photos/{photo_id}/approve")
def approve_photo(event_id: int, photo_id: int, user: Photographer = Depends(current_user),
                  db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    photo = owned_event_photo(event, photo_id, db)
    if photo.source != "guest":
        raise HTTPException(404)  # only guest uploads go through approval
    photo.approved = True
    db.flush()
    match_photo(db, photo)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/photos/{photo_id}/hide")
def hide_photo(event_id: int, photo_id: int, user: Photographer = Depends(current_user),
              db: Session = Depends(get_db)):
    """Toggle a report takedown. A guest can report any visible photo (see /g/{token}/report),
    photographer or guest sourced, so this has to work on either."""
    event = owned_event(event_id, user, db)
    photo = owned_event_photo(event, photo_id, db)
    photo.reported = not photo.reported  # toggle: hide, or un-hide
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/guests/{guest_id}/block")
def block_uploader(event_id: int, guest_id: int, user: Photographer = Depends(current_user),
                   db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    guest = db.get(Guest, guest_id)
    if not guest or guest.event_id != event.id:
        raise HTTPException(404)
    guest.upload_blocked = not guest.upload_blocked  # toggle: block, or unblock
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.get("/dashboard/events/{event_id}/qr.png")
def event_qr(event_id: int, user: Photographer = Depends(current_user), db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    img = qrcode.make(links.guest_link(event.code), box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="qr-{event.code}.png"'})


@app.get("/dashboard/events/{event_id}/poster", response_class=HTMLResponse)
def event_poster(event_id: int, request: Request, user: Photographer = Depends(current_user),
                 db: Session = Depends(get_db)):
    event = owned_event(event_id, user, db)
    return render(request, "poster.html", event=event, guest_url=links.guest_link(event.code), user=user)


@app.get("/dashboard/photos/{photo_id}/{variant}")
def owner_photo(photo_id: int, variant: str, user: Photographer = Depends(current_user),
                db: Session = Depends(get_db)):
    photo = db.get(Photo, photo_id)
    if not photo or photo.event.owner_id != user.id or variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    return FileResponse(storage.photo_path(photo.event_id, photo.storage_key, variant), media_type="image/jpeg")


# ---------- guest pages ----------
def open_event(code: str, db: Session) -> Event:
    event = db.scalar(select(Event).where(Event.code == code))
    if not event:
        raise HTTPException(404, "This event link is not valid.")
    return event


@app.get("/e/{code}", response_class=HTMLResponse)
def guest_form(code: str, request: Request, db: Session = Depends(get_db)):
    event = open_event(code, db)
    return render(request, "guest_form.html", event=event)


@app.post("/e/{code}", response_class=HTMLResponse)
async def guest_submit(code: str, request: Request, email: str = Form(...), selfie: UploadFile = File(...),
                       consent: str = Form("off"), adult: str = Form("off"), db: Session = Depends(get_db)):
    event = open_event(code, db)
    rate_limit(request, "guest", settings.guest_rate_limit, settings.guest_rate_window_seconds)

    def fail(msg: str):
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
        async with _DETECT_LIMIT:
            faces = await run_in_threadpool(get_engine().detect_bytes, data)  # selfie stays in memory only
    except Exception:  # noqa: BLE001
        return fail("We could not read that photo. Please take a new selfie.")
    finally:
        del data
    if not faces:
        return fail("We could not find a face. Face the camera in good light and try again.")
    face = max(faces, key=lambda f: f.area)  # if friends are in the background, use the biggest face

    others = db.scalars(select(Guest).where(Guest.event_id == event.id, Guest.email != email)).all()
    if others:
        other_matrix = np.stack([from_bytes(o.embedding) for o in others])
        other_dist = distances(face.embedding, other_matrix)
        if other_dist.min() <= event.match_threshold:
            return fail("This face is already registered with a different email for this event. "
                       "If that's you, use that email to get your photos, or ask the photographer for help.")

    guest = db.scalar(select(Guest).where(Guest.event_id == event.id, Guest.email == email))
    if guest:  # same person trying again: replace their face and start over
        guest.embedding = to_bytes(face.embedding)
        guest.token = new_token()
        guest.consented_at = utcnow()
        guest.consent_text_version = CONSENT_VERSION
        guest.verified_at = None
        for m in list(guest.matches):
            db.delete(m)
    else:
        guest = Guest(event_id=event.id, email=email, embedding=to_bytes(face.embedding),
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
    try:
        mailer.send_confirm(email, event.name, guest.token, found, db=db)
    except mailer.MailCapReached:
        # Rare (needs SNAP_MAIL_DAILY_CAP signups in one UTC day): the guest's matches are
        # saved, but with no email sent they have no way to get their link until they retry
        # tomorrow. Leaving matches un-notified means a retry still shows "no new photos"
        # if they got lucky and verified some other way, but there is no good fix here
        # that does not risk emailing twice; tell the photographer via the dashboard instead.
        db.commit()
        return render(request, "guest_sent.html", event=event, email=email)
    for m in db.scalars(select(Match).where(Match.guest_id == guest.id)).all():
        m.notified = True
    db.commit()
    return render(request, "guest_sent.html", event=event, email=email)


def guest_by_token(token: str, db: Session) -> Guest:
    guest = db.scalar(select(Guest).where(Guest.token == token))
    if not guest:
        raise HTTPException(404, "This link has expired or the data was deleted.")
    return guest


def visible_photos(db: Session, guest: Guest) -> list[Photo]:
    """Photos this guest should see: everything they matched, plus (if the event turns on
    "shared album") every approved, non-reported photo a guest uploaded. Always excludes
    unapproved or reported photos, even if an old Match row points at one (defense in depth
    against a photo being reported or un-approved after it was already matched)."""
    matched = select(Match.photo_id).where(Match.guest_id == guest.id, Match.hidden.is_(False))
    where = [Photo.event_id == guest.event_id, Photo.approved.is_(True), Photo.reported.is_(False),
            Photo.id.in_(matched)]
    if guest.event.shared_album:
        shared = select(Photo.id).where(Photo.event_id == guest.event_id, Photo.source == "guest",
                                        Photo.approved.is_(True), Photo.reported.is_(False))
        return db.scalars(select(Photo).where(Photo.event_id == guest.event_id, Photo.approved.is_(True),
                                              Photo.reported.is_(False),
                                              Photo.id.in_(matched) | Photo.id.in_(shared))
                          .order_by(Photo.id)).all()
    return db.scalars(select(Photo).where(*where).order_by(Photo.id)).all()


def my_uploads(db: Session, guest: Guest) -> list[Photo]:
    return db.scalars(select(Photo).where(Photo.uploader_guest_id == guest.id).order_by(Photo.id.desc())).all()


def match_confidence(db: Session, guest: Guest) -> dict[int, int]:
    """How sure the match is for each photo this guest matched, as a 0-100 score:
    100 at distance 0 (identical), 0 right at the event's match threshold (the cutoff
    for being shown at all). Photos only visible via the shared album (no Match row for
    this guest) are not included -- they were not matched to this guest's face at all.
    """
    threshold = guest.event.match_threshold
    rows = db.execute(select(Match.photo_id, Match.distance).where(Match.guest_id == guest.id)).all()
    return {photo_id: max(0, min(100, round(100 * (1 - dist / threshold)))) for photo_id, dist in rows}


@app.get("/g/{token}", response_class=HTMLResponse)
def gallery(token: str, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    if not guest.verified_at:
        guest.verified_at = utcnow()
        guest.last_notified_at = utcnow()
        db.commit()
    return render(request, "gallery.html", guest=guest, event=guest.event, photos=visible_photos(db, guest),
                  my_uploads=my_uploads(db, guest), confidence=match_confidence(db, guest))


def guest_photo_or_404(db: Session, guest: Guest, photo_id: int) -> Photo:
    photo = db.get(Photo, photo_id)
    if not photo or photo.event_id != guest.event_id:
        raise HTTPException(404)
    if photo.reported:
        raise HTTPException(404)  # hidden for everyone, including the uploader, until the host clears the report
    if photo.uploader_guest_id == guest.id:
        return photo  # guests can always see their own (non-reported) uploads, even while awaiting approval
    if photo.id not in {p.id for p in visible_photos(db, guest)}:
        raise HTTPException(404)
    return photo


@app.get("/g/{token}/p/{photo_id}/{variant}")
def guest_photo(token: str, photo_id: int, variant: str, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    photo = guest_photo_or_404(db, guest, photo_id)
    if variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    headers = {"Content-Disposition": f'attachment; filename="{photo.id}.jpg"'} if variant == "original" else {}
    return FileResponse(storage.photo_path(photo.event_id, photo.storage_key, variant),
                        media_type="image/jpeg", headers=headers)


@app.get("/g/{token}/download.zip")
def guest_zip(token: str, variant: str = "web", db: Session = Depends(get_db)):
    if variant not in ("web", "original"):
        raise HTTPException(404)
    guest = guest_by_token(token, db)
    photos = visible_photos(db, guest)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # JPEGs do not compress further
        for i, p in enumerate(photos, 1):
            z.write(storage.photo_path(p.event_id, p.storage_key, variant), f"photo-{i:04d}.jpg")
    buf.seek(0)
    name = re.sub(r"[^A-Za-z0-9]+", "-", guest.event.name).strip("-") or "photos"
    suffix = "-original" if variant == "original" else ""
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}{suffix}.zip"'})


@app.post("/g/{token}/hide/{photo_id}")
def guest_hide(token: str, photo_id: int, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    m = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo_id))
    if m:
        m.hidden = True
        db.commit()
    return RedirectResponse(f"/g/{token}", 303)


@app.post("/g/{token}/report/{photo_id}")
def guest_report(token: str, photo_id: int, reason: str = Form(""), db: Session = Depends(get_db)):
    """Anyone who can see a photo (matched, their own upload, or via the shared album) can
    report it. A report hides it for everyone right away, not just this guest."""
    guest = guest_by_token(token, db)
    photo = guest_photo_or_404(db, guest, photo_id)
    db.add(Report(photo_id=photo.id, guest_id=guest.id, reason=reason.strip()[:500]))
    photo.reported = True
    db.commit()
    return RedirectResponse(f"/g/{token}", 303)


# ---------- guest uploads (docs/09-guest-uploads.md) ----------
MAX_GUEST_UPLOAD_BYTES = 25 * 1024 * 1024
PHASH_DUPLICATE_DISTANCE = 6


@app.post("/g/{token}/uploads")
async def guest_upload(token: str, request: Request, files: list[UploadFile] = File(...),
                       rights: str = Form("off"), db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    event = guest.event

    def fail(msg: str, status: int = 400):
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse({"error": msg}, status_code=status)
        return render(request, "gallery.html", status, guest=guest, event=event, error=msg,
                      photos=visible_photos(db, guest), my_uploads=my_uploads(db, guest))

    rate_limit(request, "guest_upload", 30, 3600)
    if not guest.verified_at:
        return fail("Open your gallery link first.", 403)
    if not event.guest_uploads:
        return fail("The host has turned off guest uploads for this event.", 403)
    if guest.upload_blocked:
        return fail("You are no longer able to upload photos to this event.", 403)
    if rights != "on":
        return fail("Please confirm you have the right to share these photos.")

    already = db.scalar(select(func.count()).select_from(Photo).where(Photo.uploader_guest_id == guest.id)) or 0
    existing_phashes = db.scalars(select(Photo.phash).where(Photo.event_id == event.id, Photo.phash != "")).all()

    saved, skipped, rejected = 0, 0, []
    for f in files:
        if already + saved >= event.guest_upload_limit:
            rejected.append(f"{f.filename}: upload limit reached ({event.guest_upload_limit} photos)")
            continue
        data = await f.read(MAX_GUEST_UPLOAD_BYTES + 1)
        if len(data) > MAX_GUEST_UPLOAD_BYTES:
            rejected.append(f"{f.filename}: larger than 25 MB")
            continue
        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        except Exception:  # noqa: BLE001
            rejected.append(f"{f.filename}: not an image")
            continue
        phash = storage.dhash(img)
        if any(storage.hamming_distance(phash, h) <= PHASH_DUPLICATE_DISTANCE for h in existing_phashes):
            skipped += 1
            continue
        try:
            key, w, h = storage.save_photo(event.id, data)  # also strips EXIF/GPS, as photographer uploads do
        except ValueError:
            rejected.append(f"{f.filename}: not an image")
            continue
        db.add(Photo(event_id=event.id, original_name=(f.filename or "photo")[:300], storage_key=key, width=w, height=h,
                    source="guest", uploader_guest_id=guest.id, approved=not event.guest_uploads_need_approval,
                    phash=phash))
        existing_phashes.append(phash)
        saved += 1
    db.commit()
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"saved": saved, "skipped_duplicates": skipped, "rejected": rejected})
    return RedirectResponse(f"/g/{token}", 303)


@app.post("/g/{token}/uploads/{photo_id}/delete")
def guest_delete_upload(token: str, photo_id: int, db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    photo = db.get(Photo, photo_id)
    if not photo or photo.uploader_guest_id != guest.id:
        raise HTTPException(404)
    storage.delete_photo(photo.event_id, photo.storage_key)
    db.delete(photo)
    db.commit()
    return RedirectResponse(f"/g/{token}", 303)


@app.post("/g/{token}/delete", response_class=HTMLResponse)
def guest_delete(token: str, request: Request, delete_uploads: str = Form("off"), db: Session = Depends(get_db)):
    guest = guest_by_token(token, db)
    event_name = guest.event.name
    if delete_uploads == "on":
        for photo in db.scalars(select(Photo).where(Photo.uploader_guest_id == guest.id)).all():
            storage.delete_photo(photo.event_id, photo.storage_key)
            db.delete(photo)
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
