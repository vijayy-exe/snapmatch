"""Guest-facing app: welcome, selfie, gallery. This is the only port given to the
tunnel (docs/11 architecture rule 1) -- it must never serve an admin route."""
from __future__ import annotations

import io
import logging
import re
import threading
import zipfile
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import links, mailer, matching, pool, signing
from .. import storage as storage_mod
from ..color import accent_tokens
from ..config import BASE_DIR, settings
from ..db import Event, Face, Guest, GuestVector, Match, Organiser, Photo, get_db, init_db, new_token, utcnow
from ..i18n_loader import DEFAULT_LANGUAGE, all_strings
from ..matching import match_guest
from ..web import rate_limit, render

CONSENT_VERSION = "2026-11-v1"
MAX_SELFIE_BYTES = 12 * 1024 * 1024
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
log = logging.getLogger("snapmatch.guest")

# docs/14 "Zip downloads": max 2 building at once -- the rest see "Preparing, you
# are number N" rather than piling up unbounded memory/CPU work on the laptop.
MAX_CONCURRENT_ZIPS = 2
_zip_lock = threading.Lock()
_zip_active = 0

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
    organiser = db.get(Organiser, 1)
    return render(request, "guest_form.html", event=event, photo_count=photo_count,
                 i18n=all_strings(), default_lang=DEFAULT_LANGUAGE, accent_style=event_accent_style(event),
                 organiser_name=organiser.name if organiser else "")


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
    # guest_vectors is the source of truth matching reads (Guest.embedding is kept
    # only so a pre-phase-1 database still works) -- so the selfie has to land here
    # too, before matching runs.
    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=result.embedding))
    db.flush()
    found = match_guest(db, guest)
    for m in db.scalars(select(Match).where(Match.guest_id == guest.id)).all():
        m.notified = True
    db.commit()
    return JSONResponse({"token": guest.token, "matches_count": found,
                        "gallery_url": links.gallery_link(guest.token, event.public_id, db)})


def guest_by_token(token: str, db: Session) -> Guest:
    guest = db.scalar(select(Guest).where(Guest.token == token))
    if not guest:
        raise HTTPException(404, "This link has expired or the data was deleted.")
    return guest


def guest_by_header(request: Request, db: Session) -> Guest:
    """Every /api/g/* call authenticates with X-Guest-Token (docs/14), not a path or
    query token -- the gallery page itself (/g) never puts the token in the URL
    either, since it lives only in the fragment (never sent to any server)."""
    token = request.headers.get("X-Guest-Token", "")
    if not token:
        raise HTTPException(401, "Missing guest token.")
    return guest_by_token(token, db)


SHOWN_TO_GUEST = (Match.band == "strong") | (Match.confirmed.is_(True))
"""The one definition of "this photo is this guest's" (phase 1 part 1 rule 6).

A `maybe` match is never a photo the guest can see -- not in the gallery, the
feed, the zip, or behind a signed image URL. It only ever becomes an "Is this
you?" candidate, where the guest sees a face crop and decides. Anything they
confirm is shown regardless of band.
"""


def visible_matches(db: Session, guest: Guest, include_hidden: bool = False) -> list[Match]:
    # A photo the organiser hid (O5 bulk "hide", Photo.hidden) is excluded for every
    # guest unconditionally -- include_hidden only ever means "include the guest's
    # own 'Not me' choices", never an organiser-level hide.
    q = select(Match).join(Photo).where(Match.guest_id == guest.id, Photo.hidden.is_(False),
                                        SHOWN_TO_GUEST)
    if not include_hidden:
        q = q.where(Match.hidden.is_(False))
    return db.scalars(q.order_by(Match.seq)).all()


@app.get("/g", response_class=HTMLResponse)
def gallery_shell(request: Request):
    """The gallery page shell: no server-side guest data at all. The token lives in
    the URL fragment (never sent to this or any server) or localStorage, and
    app/static/js/gallery.js does everything else through the /api/g/* JSON API."""
    return render(request, "gallery.html", i18n=all_strings(), default_lang=DEFAULT_LANGUAGE)


@app.get("/api/g/feed")
def api_feed(request: Request, since: int = 0, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    if not guest.verified_at:
        guest.verified_at = utcnow()
        guest.last_notified_at = utcnow()
    guest.last_seen_at = utcnow()
    db.commit()

    matches = visible_matches(db, guest)
    total = len(matches)
    max_seq = matches[-1].seq if matches else 0
    etag = f'W/"{guest.id}-{max_seq}-{total}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})

    allow_original = guest.event.guest_zip_size == "original"
    items = []
    for m in matches:
        if m.seq <= since:
            continue
        p = m.photo
        items.append({
            "id": p.id, "seq": m.seq, "w": p.width, "h": p.height, "source": p.source,
            "thumb": signing.image_url(p.id, "thumb", guest.id),
            "web": signing.image_url(p.id, "web", guest.id),
            "original": signing.image_url(p.id, "original", guest.id) if allow_original else None,
        })
    pending = db.scalar(select(func.count()).select_from(Photo)
                        .where(Photo.event_id == guest.event_id, Photo.status == "pending")) or 0
    return JSONResponse({
        "cursor": max_seq,
        "total": total,
        "items": items,
        "processing": {"pending": pending},
        "event": {"status": guest.event.status, "guest_view_until": guest.event.guest_view_until,
                  "name": guest.event.name, "delivery_email": guest.event.delivery_email,
                  "email_opt_in": guest.email_opt_in, "allow_original": allow_original},
    }, headers={"ETag": etag})


@app.post("/api/g/hide/{photo_id}")
def api_hide(photo_id: int, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    m = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo_id))
    if not m:
        raise HTTPException(404, "No such photo.")
    m.hidden = True
    m.confirmed = False  # "Not me" overrides an earlier "Me" on the same photo
    # Learn from it, not just hide it: the face that matched becomes a negative, so
    # the same lookalike stops matching this guest in *other* photos too.
    face = matching.nearest_face(db, guest, photo_id)
    if face is not None:
        matching.add_guest_vector(db, guest.id, "negative", face.embedding, source_face_id=face.id)
        db.flush()
        matching.rematch_guest(db, guest.id)
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/api/g/unhide/{photo_id}")
def api_unhide(photo_id: int, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    m = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == photo_id))
    if not m:
        raise HTTPException(404, "No such photo.")
    m.hidden = False
    # Drop the negative that hiding created, otherwise it keeps rejecting this face
    # and the restore would not survive the next recompute.
    for face in db.scalars(select(Face).where(Face.photo_id == photo_id)).all():
        matching.drop_guest_vectors(db, guest.id, "negative", face.id)
    db.flush()
    matching.rematch_guest(db, guest.id)
    db.commit()
    return JSONResponse({"ok": True})


@app.get("/api/g/hidden")
def api_hidden(request: Request, db: Session = Depends(get_db)):
    """G8 "Not me list": the guest's own hidden photos, to offer restoring one."""
    guest = guest_by_header(request, db)
    hidden = [m for m in visible_matches(db, guest, include_hidden=True) if m.hidden]
    return JSONResponse({"items": [
        {"id": m.photo.id, "thumb": signing.image_url(m.photo.id, "thumb", guest.id)} for m in hidden
    ]})


@app.post("/api/g/reset-link")
def api_reset_link(request: Request, db: Session = Depends(get_db)):
    """G8 "Reset my link": issues a fresh token, old one stops working immediately --
    the response carries the new token/link since the caller has no other way to
    learn it once this commits."""
    guest = guest_by_header(request, db)
    guest.token = new_token()
    db.commit()
    return JSONResponse({"token": guest.token,
                        "gallery_url": links.gallery_link(guest.token, guest.event.public_id, db)})


@app.post("/api/g/email")
def api_g_email(request: Request, email: str = Form(...), db: Session = Depends(get_db)):
    """G4/G8 "Email me the link" (docs/14): opts a guest in to email, when the event
    has turned that extra on, and sends the "right away" confirmation email --
    which also doubles as proof the address actually works."""
    guest = guest_by_header(request, db)
    if not guest.event.delivery_email:
        raise HTTPException(403, "This event does not use email.")
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Please enter a valid email address.")
    guest.email = email
    guest.email_opt_in = True
    matches_count = db.scalar(select(func.count()).select_from(Match)
                              .where(Match.guest_id == guest.id, Match.hidden.is_(False))) or 0
    db.commit()
    sent = mailer.send_confirm(db, guest, matches_count)
    db.commit()
    return JSONResponse({"ok": True, "emailed": sent})


@app.post("/api/g/email-opt-out")
def api_g_email_opt_out(request: Request, db: Session = Depends(get_db)):
    """G8's email checkbox, unticked -- same effect as the one-click stop link,
    just from inside the gallery instead of an email footer."""
    guest = guest_by_header(request, db)
    guest.email_opt_in = False
    db.commit()
    return JSONResponse({"ok": True})


@app.post("/api/g/delete")
def api_delete(request: Request, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    # Cascade removes every face vector (guest_vectors: selfie, confirmed and
    # negative alike), the email, matches and mail_log rows along with the row itself.
    db.delete(guest)
    db.commit()
    return JSONResponse({"ok": True})


@app.get("/api/g/zip")
def api_zip(request: Request, size: str = "web", db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    if size not in ("web", "original"):
        raise HTTPException(400, "Invalid size.")
    if size == "original" and guest.event.guest_zip_size != "original":
        raise HTTPException(403, "Original quality is not available for this event.")
    matches = visible_matches(db, guest)
    event_id, storage_keys = guest.event_id, [m.photo.storage_key for m in matches]
    name = re.sub(r"[^A-Za-z0-9]+", "-", guest.event.name).strip("-") or "photos"

    global _zip_active
    with _zip_lock:
        if _zip_active >= MAX_CONCURRENT_ZIPS:
            return JSONResponse({"status": "waiting", "position": _zip_active + 1}, status_code=202)
        _zip_active += 1

    def stream():
        # Built incrementally into one growing buffer and flushed as each photo is
        # added (docs/14 "Stream the zip as it is built... no temp files") -- JPEGs
        # do not compress further, hence ZIP_STORED rather than spending CPU on DEFLATE.
        global _zip_active
        buf = io.BytesIO()
        pos = 0
        try:
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
                for i, key in enumerate(storage_keys, 1):
                    path = storage_mod.photo_path(event_id, key, size)
                    z.writestr(f"{name}-{i:04d}.jpg", path.read_bytes())
                    buf.seek(pos)
                    chunk = buf.read()
                    pos = buf.tell()
                    if chunk:
                        yield chunk
            buf.seek(pos)
            tail = buf.read()
            if tail:
                yield tail
        finally:
            with _zip_lock:
                _zip_active -= 1

    return StreamingResponse(stream(), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})


@app.get("/i/{photo_id}/{variant}")
def signed_image(photo_id: int, variant: str, request: Request, g: int, d: int, s: str,
                 db: Session = Depends(get_db)):
    """Signed image URL (docs/14): no guest-token header, no session -- the HMAC
    signature over (photo id, variant, guest id, day) is the only credential, so a
    plain <img src> works. Still checks the match exists and is not hidden, so a
    guest who deletes their data or hides a photo loses access immediately even
    though the signature itself would otherwise still verify until it expires."""
    if variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    if not signing.verify(photo_id, variant, g, d, s):
        raise HTTPException(403, "Invalid or expired link.")
    guest = db.get(Guest, g)
    if not guest:
        raise HTTPException(404)
    m = db.scalar(select(Match).join(Photo).where(Match.guest_id == guest.id, Match.photo_id == photo_id,
                                                  Match.hidden.is_(False), Photo.hidden.is_(False),
                                                  SHOWN_TO_GUEST))
    if not m:
        raise HTTPException(404)
    if variant == "original" and guest.event.guest_zip_size != "original":
        raise HTTPException(403, "Original quality is not available for this event.")
    headers = {"Cache-Control": "private, max-age=86400", "Referrer-Policy": "no-referrer"}
    if variant == "original":
        headers["Content-Disposition"] = f'attachment; filename="{photo_id}.jpg"'
    return FileResponse(storage_mod.photo_path(m.photo.event_id, m.photo.storage_key, variant),
                        media_type="image/jpeg", headers=headers)


@app.get("/g-asset/{public_id}/{name}")
def guest_asset(public_id: str, name: str, db: Session = Depends(get_db)):
    """Event branding (O3 "Look": cover photo, logo) -- public, unauthenticated, like
    the rest of G1's own page, since it is shown on the public invite screen."""
    if name not in storage_mod.BRANDING_NAMES:
        raise HTTPException(404)
    event = open_event(public_id, db)
    path = storage_mod.branding_path(event.id, name)
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=300"})


@app.get("/unsubscribe/{guest_id}", response_class=HTMLResponse)
def unsubscribe(guest_id: int, request: Request, s: str = "", db: Session = Depends(get_db)):
    """One-click "stop emails" link (docs/14), present on every email. No token
    needed -- just the signed guest id -- so it works straight from an email
    client with no login step."""
    if not mailer.verify_unsubscribe(guest_id, s):
        raise HTTPException(403, "Invalid or expired link.")
    guest = db.get(Guest, guest_id)
    if not guest:
        raise HTTPException(404, "This guest no longer exists.")
    guest.email_opt_in = False
    db.commit()
    return render(request, "message.html", title="Unsubscribed",
                 body="You will not get any more emails for this event. Your gallery link still works.")


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return render(request, "privacy.html")


@app.get("/healthz")
def healthz():
    # Access-Control-Allow-Origin is set on this one route (never globally --
    # a blanket CORS policy would let any page cross-origin-read the gallery
    # API) because the relay's /e/<public_id> page fetches this from the
    # guest's browser, on the relay's own origin, to decide whether the laptop
    # is reachable before redirecting. Found live 3 Dec: without this the
    # browser blocked that read, so the relay showed "the photo host is
    # offline" to every guest no matter how healthy the tunnel was. The body
    # is a fixed {"ok": true} and reveals nothing about the event or guests.
    return JSONResponse({"ok": True}, headers={"Access-Control-Allow-Origin": "*"})
