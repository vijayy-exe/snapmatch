"""Guest-facing app: welcome, selfie, gallery. This is the only port given to the
tunnel (docs/11 architecture rule 1) -- it must never serve an admin route."""
from __future__ import annotations

import functools
import hashlib
import hmac
import io
import logging
import os
import re
import shutil
import threading
from contextlib import asynccontextmanager

import numpy as np
from PIL import Image
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.formparsers import MultiPartParser

from .. import importing, links, mailer, matching, network, pool, seq, signing
from .. import storage as storage_mod
from ..color import accent_tokens
from ..config import BASE_DIR, settings
from ..db import (Event, Face, Guest, GuestVector, Match, Organiser, Photo, get_db, get_setting, init_db,
                  new_token, utcnow)
from ..faces import from_bytes, to_bytes
from ..i18n_loader import DEFAULT_LANGUAGE, all_strings
from ..matching import match_guest
from ..web import rate_limit, record_hit, render
from ..zipstream import stream_zip

CONSENT_VERSION = "2026-12-v2"  # change this whenever the wording a guest agrees to changes
CONSENT_VERSION_EDGE = "2026-12-v3-edge"  # the edge page: the selfie waits online up to 24 h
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
# docs/17 "Open risk": the PIN is only 4 digits, so attempts must be capped hard
# enough that brute-forcing all 10,000 values is impractical -- a legitimate
# guest mistyping it a few times never comes close to this.
# Only wrong PINs count, and guests on one Wi-Fi share an address, so this leaves room for
# a table of people mistyping it.
PIN_RATE_LIMIT = 20
PIN_RATE_WINDOW = 600

# Starlette writes any upload above 1 MB to a temp file. A selfie must never touch the disk
# (CLAUDE.md rule 3), so uploads up to the selfie limit stay in memory. This is the only
# place the size can be set; it is shared with the organiser app, where it does no harm.
MultiPartParser.spool_max_size = MAX_SELFIE_BYTES + 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


# No /docs, /redoc or /openapi.json: they listed every guest API to anyone on the
# internet (found 24 Dec 2026).
app = FastAPI(title="SnapMatch guest", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")


@app.middleware("http")
async def private_by_default(request: Request, call_next):
    """Nothing a guest sees may be kept by Cloudflare or a shared cache (24 Dec 2026: guest
    pages and the gallery API had no Cache-Control at all). Responses that set their own
    (signed photos: private) keep it; static files may be cached for an hour."""
    response = await call_next(request)
    if "cache-control" not in response.headers:
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=3600"
        else:
            response.headers["Cache-Control"] = "no-store"
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
    return response


@app.exception_handler(HTTPException)
async def guest_facing_error(request: Request, exc: HTTPException) -> Response:
    # API calls still get a plain JSON error; guest pages (G1 "event not found"/
    # "event closed" etc, docs/13) get a real styled page instead of raw JSON.
    if request.url.path.startswith("/api/"):
        return JSONResponse({"error": "http_error", "message": str(exc.detail)}, status_code=exc.status_code)
    title = "Page not found" if exc.status_code == 404 else "Something went wrong"
    detail = str(exc.detail)
    if detail in ("Not Found", "Forbidden", "Method Not Allowed"):
        detail = "Check the link, or scan the QR code again."
    return render(request, "message.html", exc.status_code, title=title, body=detail,
                  icon="alert-circle")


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
    photo_count = db.scalar(select(func.count()).select_from(Photo).where(
        Photo.event_id == event.id, Photo.approval == "approved", Photo.hidden.is_(False))) or 0
    organiser = db.get(Organiser, 1)
    # The relay's address lets an open page find the laptop again after a tunnel change.
    relay_origin = settings.relay_url if settings.relay_url and network.get_network_mode(db) == "internet" else ""
    return render(request, "guest_form.html", event=event, photo_count=photo_count,
                 i18n=all_strings(), default_lang=DEFAULT_LANGUAGE, accent_style=event_accent_style(event),
                 organiser_name=organiser.name if organiser else "", relay_origin=relay_origin)


MAX_SELFIE_FRAMES = 5  # the client sends 3; this is just a bound on what is accepted

# Why these reasons, in this order: when every frame fails we have to pick one
# message, and the useful one is the most *actionable*. "More than one face" and
# "no face" tell the guest to change something real; "blurry" is the vaguest, so
# it only wins if nothing else did.
_FAIL_PRIORITY = ("many_faces", "no_face", "too_small", "blurry", "unreadable")

_FAIL_MESSAGES = {
    "no_face": "We could not see a face. Try again in better light, facing the camera.",
    "many_faces": "We found more than one face. Take a selfie with just you.",
    "too_small": "Move a little closer to the camera.",
    "blurry": "Move a little closer to the camera.",
    "unreadable": "We could not read that photo. Please take a new selfie.",
}


#: Two selfies closer than this are the same person signing up again, not two people.
#: The project's own measurement (CLAUDE.md): same person 0.06-0.38, different people
#: 0.71-1.01. Anything in that gap separates the two cases cleanly; 0.45 sits inside it
#: with room on both sides, and is deliberately *tighter* than any event match threshold
#: so merging is always a more confident claim than matching a photo.
SAME_PERSON_DISTANCE = float(os.environ.get("SNAP_SAME_PERSON_DISTANCE", "0.45"))


def _existing_guest(db: Session, event_id: int, embedding: bytes) -> Guest | None:
    """The guest in this event who already *is* this person, if any.

    Why this exists: matching awards each face to its single nearest guest, and only
    when that guest beats the runner-up by ``settings.match_margin``. Two rows for the
    same face are therefore each other's runner-up at a distance of nearly zero, so
    **neither** clears the margin and **both** galleries come back empty. Signing up a
    second time did not just fail to help, it silently emptied the first gallery too.

    v1 had a guard like this one (its own CLAUDE.md: "a same-event guest-signup guard so
    one face cannot register under two different emails"). v2 dropped email identity and
    the guard went with it, leaving only the client-side localStorage shortcut -- which
    cannot help a guest on a second device, in a private window, or after clearing data.

    Returns the nearest guest within :data:`SAME_PERSON_DISTANCE`, or None.
    """
    vec = from_bytes(embedding)
    rows = db.execute(
        select(GuestVector.guest_id, GuestVector.vector)
        .join(Guest, Guest.id == GuestVector.guest_id)
        .where(Guest.event_id == event_id, GuestVector.kind.in_(("selfie", "confirmed")))
    ).all()
    best: tuple[float, int] | None = None
    for guest_id, stored in rows:
        distance = float(np.linalg.norm(vec - from_bytes(stored)))
        if distance <= SAME_PERSON_DISTANCE and (best is None or distance < best[0]):
            best = (distance, guest_id)
    if best is None:
        return None
    return db.get(Guest, best[1])


def visible_match_count(db: Session, guest: Guest) -> int:
    """Photos this guest can actually see -- the same rule ``match_guest`` returns."""
    return db.scalar(
        select(func.count()).select_from(Match)
        .where(Match.guest_id == guest.id, Match.hidden.is_(False),
               (Match.band == "strong") | (Match.confirmed.is_(True)))
    ) or 0


def _check_frame(result) -> str | None:
    """The reason this frame is unusable, or None if it is fine.

    docs/14 "Matching rules": exactly one face, big enough, sharp enough -- reject
    rather than guess (the v1 draft took the largest face when there were several).
    """
    if result.faces_found == 0:
        return "no_face"
    if result.faces_found > 1:
        return "many_faces"
    if result.height_px < settings.selfie_min_face_px:
        return "too_small"
    if result.blur_score < settings.selfie_min_sharpness:
        return "blurry"
    return None


@app.post("/api/e/{public_id}/selfie")
async def api_selfie(public_id: str, request: Request, selfie: list[UploadFile] = File(...),
                     consent: str = Form("off"), adult: str = Form("off"), pin: str = Form(""),
                     db: Session = Depends(get_db)):
    """docs/14 API table. No email here -- docs/11: email is an optional extra
    captured later (G4/G8), never required to get a gallery. A new guest row (and
    token) is created every time; there is no longer an (event, email) identity to
    match against, by design (docs/11 data model: email is nullable, the per-event
    unique-email rule is gone). The "same person as before" case is handled entirely
    client side, via the returning-guest localStorage shortcut (G1).

    Takes one *or several* frames under the same `selfie` field (phase 1 part 2).
    The camera path sends 3 taken a third of a second apart; the file-input
    fallback sends 1. Frames that fail the checks are dropped, and the guest's
    stored vector is the mean of the ones that passed -- one blink or one
    motion-blurred frame then costs nothing instead of costing the guest a retake.
    No frame is ever written to disk (CLAUDE.md privacy rule 3).
    """
    # Everything that waits on the database runs on a worker thread. This function is on the
    # event loop, and one slow query here used to pause every other guest's gallery.
    event, problem = await run_in_threadpool(_check_selfie_request, public_id, request, consent, adult, pin, db)
    if problem:
        return problem

    good: list[np.ndarray] = []
    reasons: list[str] = []
    for upload in selfie[:MAX_SELFIE_FRAMES]:
        data = await upload.read(MAX_SELFIE_BYTES + 1)
        if len(data) > MAX_SELFIE_BYTES:
            del data
            return _selfie_fail(event, "too_large", "That photo is too large. Please try again.")
        try:
            result = await pool.detect_selfie(data)  # frame stays in memory only
        except Exception:  # noqa: BLE001
            reasons.append("unreadable")
            continue
        finally:
            del data
        reason = _check_frame(result)
        if reason:
            reasons.append(reason)
        else:
            good.append(from_bytes(result.embedding))

    if not good:
        # Report the most actionable reason among the frames, not just the last one.
        reason = next((r for r in _FAIL_PRIORITY if r in reasons), "no_face")
        return _selfie_fail(event, reason, _FAIL_MESSAGES[reason])

    # The mean of the usable frames. Same idea as dlib's own num_jitters averaging,
    # one level up: several real looks at the face beat one lucky or unlucky shot.
    embedding = to_bytes(np.mean(np.stack(good), axis=0))
    return await run_in_threadpool(_join_event, event, embedding, db)


def _selfie_fail(event: Event, reason: str, message: str, status: int = 400) -> JSONResponse:
    log.info("selfie rejected for event %s: %s", event.id, reason)
    return JSONResponse({"error": reason, "message": message}, status_code=status)


def _check_selfie_request(public_id: str, request: Request, consent: str, adult: str, pin: str,
                          db: Session) -> tuple[Event, JSONResponse | None]:
    """Everything that can be refused before looking at the photo."""
    event = open_event(public_id, db)
    wait = "Please wait a few minutes and try again."
    try:
        rate_limit(request, "selfie", settings.selfie_rate_limit, SELFIE_RATE_WINDOW)
    except HTTPException:
        return event, _selfie_fail(event, "rate_limit", wait, 429)
    if not event.guests_open:
        return event, _selfie_fail(event, "event_closed",
                                   "The photographer has closed photo requests for this event.", 403)
    if event.pin_enabled:
        # Rate-limited separately from the selfie limit above (docs/17 "Open risk"), and
        # only wrong guesses count: counting every correct PIN too locked out the eleventh
        # guest on the same Wi-Fi.
        try:
            rate_limit(request, "event-pin", PIN_RATE_LIMIT, PIN_RATE_WINDOW, count=False)
        except HTTPException:
            return event, _selfie_fail(event, "rate_limit", wait, 429)
        if not hmac.compare_digest(pin.strip().encode(), event.guest_pin.encode()):
            record_hit(request, "event-pin")
            return event, _selfie_fail(event, "wrong_pin",
                                       "That PIN is not right. Check your table card and try again.")
    if consent != "on" or adult != "on":
        return event, _selfie_fail(event, "consent_required", "Please tick both boxes to continue.")
    return event, None


def _join_event(event: Event, embedding: bytes, db: Session) -> JSONResponse:
    """Find or create the guest for this face, match them, and answer the phone."""
    # Held across the "do we know this face" check as well: two taps in a row would
    # otherwise both find nobody and create the same person twice.
    with matching.WRITE_LOCK:
        guest = _existing_guest(db, event.id, embedding)
        returning = guest is not None
        if returning:
            log.info("selfie matched existing guest %s in event %s; reusing it", guest.id, event.id)
            guest.last_seen_at = utcnow()
            found = visible_match_count(db, guest)
        else:
            guest = Guest(event_id=event.id, embedding=embedding, consent_text_version=CONSENT_VERSION)
            db.add(guest)
            db.flush()
            # guest_vectors is the source of truth matching reads (Guest.embedding is kept
            # only so a pre-phase-1 database still works) -- so the selfie has to land here
            # too, before matching runs.
            db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=embedding))
            db.flush()
            found = match_guest(db, guest)
            for m in db.scalars(select(Match).where(Match.guest_id == guest.id)).all():
                m.notified = True
        db.commit()
    body = {"token": guest.token, "matches_count": found,
            # Drives the "Is this you?" step (part 4): the client only shows it when there
            # is actually something uncertain to ask about.
            "candidates_count": candidate_count(db, guest),
            # next_url is where to go now (relative unless a relay is in play);
            # gallery_url is the absolute one worth saving or sharing. They are not
            # interchangeable -- see links.py.
            "next_url": links.gallery_redirect(guest.token, event.public_id, db),
            "gallery_url": links.gallery_link(guest.token, event.public_id, db)}
    if returning:
        body["returning"] = True
    return JSONResponse(body)


def holds_match_lock(fn):
    """For routes that change who matches what; see matching.WRITE_LOCK. FastAPI runs these
    plain functions on worker threads, so waiting here blocks nobody else."""
    @functools.wraps(fn)
    def inner(*args, **kwargs):
        with matching.WRITE_LOCK:
            return fn(*args, **kwargs)
    return inner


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


def open_gallery(request: Request, db: Session) -> Guest:
    """guest_by_header for anything that shows photos: also refuses once the organiser's
    "guests can view until" date has passed. Deleting your data keeps working after it."""
    guest = guest_by_header(request, db)
    if guest.event.gallery_closed:
        raise HTTPException(410, "This gallery has closed.")
    return guest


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
    guest = open_gallery(request, db)
    event = guest.event
    if not guest.verified_at:
        guest.verified_at = utcnow()
        guest.last_notified_at = utcnow()
    guest.last_seen_at = utcnow()
    db.commit()

    matches = visible_matches(db, guest)
    total = len(matches)
    max_seq = matches[-1].seq if matches else 0
    pending = db.scalar(select(func.count()).select_from(Photo).where(
        Photo.event_id == event.id, Photo.status == "pending", Photo.approval == "approved")) or 0
    # Everything the page shows goes into the tag. It used to be only the newest photo and
    # the count, so "photos are being processed" stayed on screen after the last one was
    # done, and one photo swapped for another went unnoticed.
    state = "|".join(map(str, (
        [m.photo_id for m in matches], pending, event.status, event.name, event.accent_color,
        event.guest_view_until, event.guest_zip_size, event.guest_uploads, event.delivery_email,
        event.show_branding_footer, event.tamil_enabled,
        guest.email_opt_in, signing.today_day_number(), since)))
    etag = f'W/"{guest.id}-{hashlib.sha1(state.encode()).hexdigest()[:16]}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})

    allow_original = event.guest_zip_size == "original"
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
    accent = accent_tokens(event.accent_color)
    return JSONResponse({
        "cursor": max_seq,
        "total": total,
        # The authoritative set of photos that are this guest's *right now*.
        # `items` is incremental (seq > since) and only ever adds, which was fine
        # when a match could never be withdrawn. Phase 1 changed that: "one face,
        # one guest" means a guest who signs up later and is clearly nearer takes
        # a photo away, and a "Not me" removes one. Without this list the client
        # had no way to learn a tile had gone and left a broken image behind.
        # Ids only -- a few bytes each even for a whole wedding.
        "ids": [m.photo_id for m in matches],
        "items": items,
        "processing": {"pending": pending},
        # "Help us find you": uncertain faces the guest has not been asked about yet.
        "candidates": min(CANDIDATE_LIMIT, db.scalar(select(func.count()).select_from(Match).join(Photo).where(
            Match.guest_id == guest.id, Match.band == "maybe", Match.confirmed.is_(False),
            Match.hidden.is_(False), Photo.hidden.is_(False))) or 0),
        # The link worth saving: through the relay when there is one, never the tunnel's
        # own address, which stops working the next time the laptop restarts.
        "link": links.gallery_link(guest.token, event.public_id, db),
        "event": {"status": event.status, "guest_view_until": event.guest_view_until,
                  "name": event.name, "delivery_email": event.delivery_email,
                  "email_opt_in": guest.email_opt_in, "allow_original": allow_original,
                  "public_id": event.public_id, "tamil": event.tamil_enabled,
                  "guest_uploads": event.guest_uploads, "footer": event.show_branding_footer,
                  "accent": accent.accent, "on_accent": accent.on_accent},
    }, headers={"ETag": etag})


@app.post("/api/g/hide/{photo_id}")
@holds_match_lock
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
@holds_match_lock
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


# ---------------------------------------------------------------------------
# "Is this you?" (phase 1 part 4)
#
# The guest is shown up to 3 small face crops out of the event's photos and taps
# Me or Not me on each. Both answers are worth far more than one selfie: "Me"
# adds a reference vector taken in this venue's light, at this angle, in what
# they are actually wearing, and "Not me" permanently rules out a lookalike.
#
# Privacy note carried from the spec: this does mean a guest can briefly see a
# face crop that turns out to be someone else. Only ever a crop -- never the
# whole photo -- and only of faces already close enough to be plausible.
# ---------------------------------------------------------------------------
CANDIDATE_LIMIT = 3
FACE_CROP_PX = 160
FACE_CROP_PADDING = 0.35  # of the box's own size, so the crop is a face not a nose


def _candidate_matches(db: Session, guest: Guest, limit: int = CANDIDATE_LIMIT) -> list[tuple[Match, Face]]:
    """Up to `limit` (match, face) pairs worth asking the guest about.

    The nearest strong match comes first and acts as a check on the selfie itself:
    if the guest says "Not me" to the photo we were *most* sure about, their selfie
    probably did not work, and the screen offers a retake rather than carrying on.
    After that, the nearest `maybe` faces -- the genuinely uncertain ones, which is
    where a human answer buys the most. If there are not enough maybes, it falls
    back to the *least* confident strong matches (nearest the threshold), since
    those are the ones most likely to be wrong.

    Already-answered matches are skipped: confirmed ones are settled, and hidden
    ones were dismissed.
    """
    rows = db.scalars(
        select(Match).join(Photo).where(
            Match.guest_id == guest.id, Match.hidden.is_(False),
            Match.confirmed.is_(False), Photo.hidden.is_(False))
    ).all()
    strong = sorted([m for m in rows if m.band == "strong"], key=lambda m: m.distance)
    maybes = sorted([m for m in rows if m.band == "maybe"], key=lambda m: m.distance)

    chosen: list[Match] = []
    if strong:
        chosen.append(strong[0])
    chosen.extend(maybes[:2])
    if len(chosen) < limit:
        picked = {m.id for m in chosen}
        # Nearest the threshold = largest distance = least confident.
        fill = sorted((m for m in strong if m.id not in picked), key=lambda m: -m.distance)
        chosen.extend(fill[:limit - len(chosen)])

    out: list[tuple[Match, Face]] = []
    for match in chosen[:limit]:
        face = matching.nearest_face(db, guest, match.photo_id)
        if face is not None:
            out.append((match, face))
    return out


def candidate_count(db: Session, guest: Guest) -> int:
    return len(_candidate_matches(db, guest))


@app.get("/api/me/candidates")
def api_candidates(request: Request, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    items = [
        {"face_id": face.id, "crop": signing.face_crop_url(face.id, guest.id),
         "band": match.band}
        for match, face in _candidate_matches(db, guest)
    ]
    # event_public_id is here so the "your selfie may not have worked, retake?"
    # offer has somewhere to send the guest: the gallery shell itself is served
    # with no event context at all (the token lives only in the fragment), so it
    # has no other way to know which entry page to go back to.
    return JSONResponse({"items": items, "event_public_id": guest.event.public_id})


@app.get("/img/face/{face_id}")
def img_face(face_id: int, g: int, d: int, s: str, db: Session = Depends(get_db)):
    """One face crop, cut from the web-size image on the fly and never stored.

    Two independent checks, both required: the signature has to verify (so a crop
    URL cannot be guessed or edited to point at another face), and the face has to
    actually be within this guest's maybe_threshold (so a *validly signed* URL for
    one guest still cannot be used to fish through faces that were never theirs to
    be asked about).
    """
    if not signing.verify_face(face_id, g, d, s):
        raise HTTPException(403, "Invalid or expired link.")
    guest = db.get(Guest, g)
    face = db.get(Face, face_id)
    if not guest or not face or face.event_id != guest.event_id:
        raise HTTPException(404)
    photo = db.get(Photo, face.photo_id)
    if not photo or photo.hidden:
        raise HTTPException(404)

    vecs = matching._guest_vectors(db, guest.event_id).get(guest.id)
    if vecs is None:
        raise HTTPException(404)
    dist = matching._face_to_guest_distance(from_bytes(face.embedding), vecs)
    if dist is None or dist > guest.event.maybe_threshold:
        raise HTTPException(404)

    path = storage_mod.photo_path(photo.event_id, photo.storage_key, "web")
    if not path.exists():
        raise HTTPException(404)
    try:
        left, top, right, bottom = (int(v) for v in face.box.split(","))
    except ValueError:
        raise HTTPException(404)

    with Image.open(path) as image:
        image = image.convert("RGB")
        # face.box is in *original* pixels; the web variant is capped at 1600 long
        # side, so the box has to be brought into that image's own scale first.
        scale = (image.width / photo.width) if photo.width else 1.0
        left, top, right, bottom = (v * scale for v in (left, top, right, bottom))
        pad = max(right - left, bottom - top) * FACE_CROP_PADDING
        box = (max(0, int(left - pad)), max(0, int(top - pad)),
               min(image.width, int(right + pad)), min(image.height, int(bottom + pad)))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise HTTPException(404)
        crop = image.crop(box)
        # Resized to the target, not thumbnail()'d: thumbnail only ever shrinks, so
        # a face that is small in the web-size image stayed ~60px and the browser
        # then upscaled it badly in an 80px card. The guest has to be able to
        # actually recognise the face for this question to mean anything, so scale
        # up to the target too. Measured on a real photo: a 186px face in a 4000px
        # original is only ~60px once the image is capped at 1600.
        long_side = max(crop.width, crop.height)
        if long_side and long_side != FACE_CROP_PX:
            ratio = FACE_CROP_PX / long_side
            crop = crop.resize((max(1, round(crop.width * ratio)),
                                max(1, round(crop.height * ratio))), Image.LANCZOS)
        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=85)
    return Response(buf.getvalue(), media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400",
                             "Referrer-Policy": "no-referrer"})


@app.post("/api/me/candidates/{face_id}")
@holds_match_lock
def api_answer_candidate(face_id: int, request: Request, answer: str = Form(...),
                         db: Session = Depends(get_db)):
    """"Me" or "Not me" on one candidate face."""
    guest = guest_by_header(request, db)
    if answer not in ("me", "not_me"):
        raise HTTPException(400, "Invalid answer.")
    face = db.get(Face, face_id)
    if not face or face.event_id != guest.event_id:
        raise HTTPException(404)
    match = db.scalar(select(Match).where(Match.guest_id == guest.id, Match.photo_id == face.photo_id))
    # The same rule img_face applies to showing the crop. Without it a guest could claim any
    # face in the event as "Me" by counting through ids, and open that person's photos.
    if match is None:
        vecs = matching._guest_vectors(db, guest.event_id).get(guest.id)
        dist = matching._face_to_guest_distance(from_bytes(face.embedding), vecs) if vecs else None
        if dist is None or dist > guest.event.maybe_threshold:
            raise HTTPException(404)

    if answer == "me":
        matching.add_guest_vector(db, guest.id, "confirmed", face.embedding, source_face_id=face.id)
        if match is None:
            match = Match(guest_id=guest.id, photo_id=face.photo_id, distance=0.0,
                          seq=seq.next_match_seq(db, guest.event_id))
            db.add(match)
        match.confirmed = True
        match.band = "strong"
        match.hidden = False
    else:
        matching.add_guest_vector(db, guest.id, "negative", face.embedding, source_face_id=face.id)
        if match is not None:
            # A rejected candidate is dropped outright rather than hidden: it was
            # never shown to the guest, so there is nothing for the "Not me list"
            # to offer restoring, and the negative stops it coming back anyway.
            db.delete(match)

    db.flush()
    matching.rematch_guest(db, guest.id)
    db.commit()
    return JSONResponse({"ok": True, "remaining": candidate_count(db, guest)})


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
    db.commit()
    sent = mailer.send_confirm(db, guest, len(visible_matches(db, guest)))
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
@holds_match_lock
def api_delete(request: Request, uploads: str = Form("on"), db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    # Photos this guest added go too unless they chose to leave them for the others.
    mine = db.scalars(select(Photo).where(Photo.uploader_guest_id == guest.id)).all()
    for photo in mine:
        if uploads == "on" or photo.approval != "approved":
            storage_mod.delete_photo(photo.event_id, photo.storage_key)
            db.delete(photo)
        else:
            photo.uploader_guest_id = None
    # Cascade removes every face vector (guest_vectors: selfie, confirmed and
    # negative alike), the email, matches and mail_log rows along with the row itself.
    db.delete(guest)
    db.commit()
    return JSONResponse({"ok": True})


@app.get("/api/g/zip-info")
def api_zip_info(request: Request, db: Session = Depends(get_db)):
    """What "Download all" would save, in real bytes: guests on mobile data decide by it."""
    guest = open_gallery(request, db)
    matches = visible_matches(db, guest)
    sizes = ["web"] + (["original"] if guest.event.guest_zip_size == "original" else [])

    def total(variant: str) -> int:
        size = 0
        for m in matches:
            try:
                size += storage_mod.photo_path(guest.event_id, m.photo.storage_key, variant).stat().st_size
            except OSError:
                pass
        return size
    return JSONResponse({"count": len(matches), "bytes": {v: total(v) for v in sizes}})


@app.get("/api/g/zip")
def api_zip(request: Request, size: str = "web", db: Session = Depends(get_db)):
    guest = open_gallery(request, db)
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
        global _zip_active
        try:
            yield from stream_zip(
                (f"{name}-{i:04d}.jpg", storage_mod.photo_path(event_id, key, size))
                for i, key in enumerate(storage_keys, 1))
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
    if guest.event.gallery_closed:
        raise HTTPException(410, "This gallery has closed.")
    photo = db.get(Photo, photo_id)
    if not photo or photo.event_id != guest.event_id:
        raise HTTPException(404)
    if photo.uploader_guest_id != guest.id:  # their own upload is always theirs to see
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
    return FileResponse(storage_mod.photo_path(photo.event_id, photo.storage_key, variant),
                        media_type="image/jpeg", headers=headers)


# ---------- G9 "Add your photos" (docs/09, docs/13) ----------
MAX_GUEST_PHOTO_BYTES = 25 * 1024 * 1024
UPLOAD_REFUSE_FREE_BYTES = 2 * 1024 ** 3  # the photographer's photos come first


def _my_uploads(db: Session, guest: Guest) -> list[Photo]:
    return db.scalars(select(Photo).where(Photo.uploader_guest_id == guest.id).order_by(Photo.id.desc())).all()


@app.get("/api/g/uploads")
def api_uploads(request: Request, db: Session = Depends(get_db)):
    guest = open_gallery(request, db)
    photos = _my_uploads(db, guest)
    return JSONResponse({
        "enabled": guest.event.guest_uploads and guest.event.status != "archived",
        "left": max(0, settings.guest_upload_limit - len(photos)),
        "items": [{"id": p.id, "approval": p.approval, "thumb": signing.image_url(p.id, "thumb", guest.id)}
                  for p in photos],
    })


@app.post("/api/g/uploads")
def api_upload(request: Request, photo: UploadFile = File(...), rights: str = Form("off"),
               db: Session = Depends(get_db)):
    """One photo per request, so each has its own progress and a dropped connection costs
    one photo. Saving re-encodes it, which leaves location and camera details behind."""
    guest = open_gallery(request, db)

    def fail(code: str, message: str, status: int = 400) -> JSONResponse:
        return JSONResponse({"error": code, "message": message}, status_code=status)

    if not guest.event.guest_uploads:
        return fail("uploads_off", "This event is not taking photos from guests.", 403)
    if rights != "on":
        return fail("rights", "Please tick the box first.")
    if len(_my_uploads(db, guest)) >= settings.guest_upload_limit:
        return fail("limit", "You have added the most photos allowed for one guest.", 403)
    if shutil.disk_usage(settings.data_dir).free < UPLOAD_REFUSE_FREE_BYTES:
        return fail("full", "The host cannot take more photos right now.", 507)
    data = photo.file.read(MAX_GUEST_PHOTO_BYTES + 1)
    if len(data) > MAX_GUEST_PHOTO_BYTES:
        return fail("too_large", "That photo is too large.")
    # Never the phone's own file name: it can hold a person's name or a date and place.
    result = importing.import_photo_bytes(db, guest.event, data, "guest photo", source="guest",
                                          approval="waiting", uploader_guest_id=guest.id)
    if result == "invalid":
        return fail("invalid", "That file is not a photo we can read.")
    return JSONResponse({"result": result})


@app.post("/api/g/uploads/{photo_id}/delete")
def api_delete_upload(photo_id: int, request: Request, db: Session = Depends(get_db)):
    guest = guest_by_header(request, db)
    photo = db.get(Photo, photo_id)
    if not photo or photo.uploader_guest_id != guest.id:
        raise HTTPException(404, "No such photo.")
    storage_mod.delete_photo(photo.event_id, photo.storage_key)
    db.delete(photo)
    db.commit()
    return JSONResponse({"ok": True})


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
def privacy(request: Request, db: Session = Depends(get_db)):
    organiser = db.get(Organiser, 1)
    return render(request, "privacy.html", organiser_name=organiser.name if organiser else "",
                  contact=get_setting(db, "privacy_contact"))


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
