"""Organiser dashboard: event management, photo upload, settings. Never tunnelled --
binds to 127.0.0.1 only (docs/11 architecture rule 1)."""
from __future__ import annotations

import io
import logging
import os
import secrets
import shutil
from contextlib import asynccontextmanager
from datetime import datetime

import psutil
import qrcode
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from .. import backup, export_import, importing, lifecycle, links, mailer, network, pool, rate, storage, tunnel, updates

log = logging.getLogger("snapmatch.admin")


from ..auth import check_password, current_organiser, get_organiser, hash_password
from ..config import BASE_DIR, settings
from ..db import Event, Face, Guest, Match, Organiser, Photo, get_db, init_db
from ..web import rate_limit, render

MAX_UPLOAD_BYTES = 40 * 1024 * 1024
DISK_WARNING_FRACTION = 0.90
DISK_REFUSE_FREE_BYTES = 200 * 1024 * 1024  # under 200MB free: refuse rather than risk corruption


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="SnapMatch admin", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax", max_age=14 * 24 * 3600)
app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")


# ---------- organiser setup and login ----------
@app.get("/", response_class=HTMLResponse)
def root(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if not organiser.setup_complete:
        # Resumes mid-wizard. Profile is always the first thing saved (it's what
        # creates the organiser row at all), so anything short of setup_complete
        # means only password/connection are left -- resuming at password is
        # harmless even if they'd already gotten past it once.
        return RedirectResponse("/setup/password", 303)
    if organiser.password_hash and not request.session.get("authenticated"):
        return RedirectResponse("/login", 303)
    return RedirectResponse("/dashboard", 303)


# ---------- O1 first run wizard (docs/13): welcome, profile, password, connect ----------
WIZARD_STEPS = ["Welcome", "Profile", "Password", "Connect"]


@app.get("/setup", response_class=HTMLResponse)
def setup_welcome(request: Request, db: Session = Depends(get_db)):
    if get_organiser(db):
        return RedirectResponse("/", 303)
    return render(request, "setup_welcome.html", steps=WIZARD_STEPS)


@app.get("/setup/profile", response_class=HTMLResponse)
def setup_profile_form(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if organiser and organiser.setup_complete:
        return RedirectResponse("/", 303)
    return render(request, "setup_profile.html", steps=WIZARD_STEPS, organiser=organiser)


@app.post("/setup/profile")
async def setup_profile(request: Request, name: str = Form(...), accent_color: str = Form("#7A4E2D"),
                        logo: UploadFile | None = File(None), db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if organiser and organiser.setup_complete:
        return RedirectResponse("/", 303)
    if logo is not None and logo.filename:
        data = await logo.read(MAX_UPLOAD_BYTES + 1)
        try:
            storage.save_organiser_logo(data)
        except ValueError:
            return render(request, "setup_profile.html", 400, steps=WIZARD_STEPS, organiser=organiser,
                         error="That doesn't look like an image. Try a JPEG, PNG or WebP.")
    accent = accent_color.strip()[:20] or "#7A4E2D"
    if organiser:
        organiser.name = name.strip()[:200] or "Organiser"
        organiser.default_accent_color = accent
    else:
        organiser = Organiser(id=1, name=name.strip()[:200] or "Organiser",
                              default_accent_color=accent, setup_complete=False)
        db.add(organiser)
    db.commit()
    # Logged in immediately, same as the old single-page setup -- there is no
    # password yet to check, and the remaining wizard steps are admin routes.
    request.session["authenticated"] = True
    return RedirectResponse("/setup/password", 303)


@app.get("/setup/password", response_class=HTMLResponse)
def setup_password_form(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if organiser.setup_complete:
        return RedirectResponse("/", 303)
    return render(request, "setup_password.html", steps=WIZARD_STEPS)


@app.post("/setup/password")
def setup_password(request: Request, password: str = Form(""), db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if organiser.setup_complete:
        return RedirectResponse("/", 303)
    if password and len(password) < 8:
        return render(request, "setup_password.html", 400, steps=WIZARD_STEPS,
                     error="Password must be 8+ characters, or leave it blank.")
    organiser.password_hash = hash_password(password) if password else None
    db.commit()
    return RedirectResponse("/setup/connection", 303)


@app.get("/setup/connection", response_class=HTMLResponse)
def setup_connection(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if organiser.setup_complete:
        return RedirectResponse("/", 303)
    return render(request, "setup_connection.html", steps=WIZARD_STEPS, link=link_health(db))


@app.post("/setup/finish")
def setup_finish(db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    organiser.setup_complete = True
    db.commit()
    return RedirectResponse("/dashboard", 303)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if not organiser.password_hash:
        return RedirectResponse("/dashboard", 303)
    # Not passed as `organiser` -- base.html's nav block shows the full
    # authenticated dashboard nav (Events/Settings/Health/Log out) whenever
    # that variable is truthy, which must never happen before login succeeds.
    return render(request, "login.html", studio_name=organiser.name)


@app.post("/login")
def login(request: Request, password: str = Form(...), db: Session = Depends(get_db)):
    rate_limit(request, "admin-login", 20, 600)
    organiser = get_organiser(db)
    if not organiser or not organiser.password_hash or not check_password(password, organiser.password_hash):
        return render(request, "login.html", 400, studio_name=organiser.name if organiser else "",
                     error="Wrong password.")
    request.session["authenticated"] = True
    return RedirectResponse("/dashboard", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)


@app.post("/dashboard/stop")
def stop_app(request: Request, organiser: Organiser = Depends(current_organiser)):
    """"Stop SnapMatch" (docs/15). Only the packaged launcher registers a stop handler
    (app.lifecycle); under dev mode (python -m app.run) there is none, so this 404s --
    there is nothing for it to do, and the normal way to stop is Ctrl+C."""
    if not lifecycle.request_stop():
        raise HTTPException(404, "Nothing to stop: this process was not started by the launcher.")
    return render(request, "stopping.html")


# ---------- shared helpers ----------
def event_stats(db: Session, event: Event) -> dict:
    by_status = dict(db.execute(select(Photo.status, func.count()).where(Photo.event_id == event.id)
                                .group_by(Photo.status)).all())
    pending = by_status.get("pending", 0)
    return {
        "photos": sum(by_status.values()),
        "pending": pending,
        "failed": by_status.get("failed", 0),
        "faces": db.scalar(select(func.count()).select_from(Face).where(Face.event_id == event.id)) or 0,
        "guests": db.scalar(select(func.count()).select_from(Guest).where(Guest.event_id == event.id)) or 0,
        "verified": db.scalar(select(func.count()).select_from(Guest)
                              .where(Guest.event_id == event.id, Guest.verified_at.is_not(None))) or 0,
        "matches": db.scalar(select(func.count()).select_from(Match).join(Guest)
                             .where(Guest.event_id == event.id)) or 0,
        "guests_with_matches": db.scalar(select(func.count(func.distinct(Match.guest_id))).select_from(Match)
                                         .join(Guest).where(Guest.event_id == event.id)) or 0,
        "rate_per_minute": rate.photos_per_minute(),
        "eta_seconds": rate.eta_seconds(pending),
    }


def event_or_404(event_id: int, db: Session) -> Event:
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(404)
    return event


def generate_guest_pin() -> str:
    """A plain 4-digit code (docs/17) -- not secret-strength on purpose, it is
    printed in the open on table cards; see Event.guest_pin's docstring."""
    return f"{secrets.randbelow(10000):04d}"


def disk_status() -> dict:
    try:
        usage = shutil.disk_usage(settings.data_dir)
    except OSError:
        return {"fraction": None, "free_bytes": None}
    return {"fraction": usage.used / usage.total if usage.total else None, "free_bytes": usage.free}


def link_health(db: Session) -> dict:
    """O2 header dot (docs/13): Online, Starting, Offline, or Local only -- the
    last one covers both "LAN mode on purpose" and "no tunnel configured at all"
    (settings.start_tunnel off), since neither is reachable from the internet."""
    if network.get_network_mode(db) == "lan":
        return {"state": "local", "label": "Local only", "url": network.lan_ip()}
    manager = tunnel.get_active_manager()
    if not manager:
        return {"state": "local", "label": "Local only", "url": None}
    if manager.status == "online":
        return {"state": "online", "label": "Online", "url": manager.current_url}
    if manager.status == "starting":
        return {"state": "starting", "label": "Starting", "url": None}
    return {"state": "offline", "label": "Offline", "url": None}


def system_health(db: Session) -> dict:
    load = None
    try:
        load = os.getloadavg()[0]  # 1-minute load average; not available on Windows
    except (OSError, AttributeError):
        pass
    cpu_count = os.cpu_count() or 1
    return {
        "cpu_fraction": min(1.0, load / cpu_count) if load is not None else None,
        "disk": disk_status(),
        "link": link_health(db),
    }


def system_health_full(db: Session) -> dict:
    """O10 (docs/13): everything on the full system health page. Unlike
    system_health() above (the O2 header dot, kept untouched to avoid touching a
    screen that already works), CPU here uses psutil.cpu_percent, which also works
    on Windows -- os.getloadavg() does not exist there at all, and O10 is a T12
    packaging-era screen meant to run on both platforms.

    Returns only aggregate counts and status strings: no guest emails, tokens,
    vectors or filenames, so the whole dict is safe to serialise verbatim for the
    "Copy diagnostics" button (docs/13 O10: "a redacted report -- no tokens, no
    emails")."""
    manager = tunnel.get_active_manager()
    photo_workers, selfie_workers = pool.pool_sizes()
    disk = disk_status()
    mem = psutil.virtual_memory()
    pending = db.scalar(select(func.count()).select_from(Photo).where(Photo.status == "pending")) or 0
    failed = db.scalar(select(func.count()).select_from(Photo).where(Photo.status == "failed")) or 0
    return {
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "cpu_count": os.cpu_count() or 1,
        "memory_percent": mem.percent,
        "memory_used_gb": round(mem.used / (1024 ** 3), 1),
        "memory_total_gb": round(mem.total / (1024 ** 3), 1),
        "disk_fraction": disk["fraction"],
        "disk_free_gb": round(disk["free_bytes"] / (1024 ** 3), 1) if disk["free_bytes"] is not None else None,
        "photo_workers": photo_workers,
        "selfie_workers": selfie_workers,
        "queue_pending": pending,
        "queue_failed": failed,
        "link": link_health(db),
        "tunnel_last_error": manager.last_error if manager else None,
        "relay_configured": bool(settings.relay_url),
        "relay_registered": bool(manager and manager.relay_registered),
        "relay_last_error": manager.relay_last_error if manager else None,
    }


# ---------- O2 events home ----------
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    events = db.scalars(select(Event).order_by(Event.id.desc())).all()
    total_pending = db.scalar(select(func.count()).select_from(Photo).where(Photo.status == "pending")) or 0
    # docs/15 "Updates": "hide the prompt while an event is Live" -- an update
    # means stopping and restarting the app, which would drop guests mid-event.
    any_live = any(e.status == "live" for e in events)
    update = updates.update_status(db) if not any_live else None
    return render(request, "dashboard.html", organiser=organiser,
                  events=[(e, event_stats(db, e)) for e in events],
                  health=system_health(db), queue_length=total_pending, update=update)


@app.post("/dashboard/events")
def create_event(name: str = Form(...), event_date: str = Form(""),
                 organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    # Studio defaults (docs/13 O1 step 2): a new event starts with the accent and
    # logo chosen during first run, not the schema's own hardcoded fallback --
    # the organiser can still override either from O3 "Look" afterward.
    event = Event(name=name.strip()[:200] or "Untitled event", event_date=event_date[:20],
                 accent_color=organiser.default_accent_color)
    db.add(event)
    db.commit()
    logo_path = storage.organiser_logo_path()
    if logo_path.exists():
        storage.save_branding_image(event.id, "logo", logo_path.read_bytes())
        event.logo = "logo"
        db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/import")
async def import_event(request: Request, file: UploadFile = File(...),
                       organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    # docs/15 "Export event ... another SnapMatch install can import, for moving
    # to a better laptop" -- no size cap here (unlike MAX_UPLOAD_BYTES for a single
    # photo): a whole event's export is a trusted, local, admin-only operation, and
    # truncating a large zip mid-read would silently corrupt the import instead of
    # failing cleanly.
    data = await file.read()
    try:
        event = export_import.import_event_zip(db, data)
    except export_import.ImportError_ as exc:
        return render(request, "dashboard.html", 400, organiser=organiser,
                     events=[(e, event_stats(db, e)) for e in db.scalars(select(Event).order_by(Event.id.desc())).all()],
                     health=system_health(db),
                     queue_length=db.scalar(select(func.count()).select_from(Photo).where(Photo.status == "pending")) or 0,
                     error=str(exc))
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


# ---------- O4 event dashboard ----------
ACTIVITY_LIMIT = 20


def activity_feed(db: Session, event: Event) -> list[dict]:
    """O4 "Activity feed": no emails or names shown (docs/13) -- just what happened
    and when, newest first. Built from Guest/Photo rows rather than a separate log
    table, grouping consecutive photo imports into one "batch of N" line."""
    items: list[dict] = []
    for g in db.scalars(select(Guest).where(Guest.event_id == event.id, Guest.verified_at.is_not(None))
                        .order_by(Guest.verified_at.desc()).limit(ACTIVITY_LIMIT)).all():
        found = db.scalar(select(func.count()).select_from(Match)
                          .where(Match.guest_id == g.id, Match.hidden.is_(False))) or 0
        items.append({"at": g.verified_at, "text": f"Guest joined, {found} photo{'s' if found != 1 else ''} found"})

    batch_rows = db.execute(
        select(func.date(Photo.created_at), Photo.source, func.count())
        .where(Photo.event_id == event.id).group_by(func.date(Photo.created_at), Photo.source)
        .order_by(func.date(Photo.created_at).desc()).limit(ACTIVITY_LIMIT)
    ).all()
    for day, source, count in batch_rows:
        label = "From guests" if source != "photographer" else "Batch of photos added"
        items.append({"at": day, "text": f"{label}, {count} photo{'s' if count != 1 else ''}"})

    items.sort(key=lambda i: str(i["at"]), reverse=True)
    return items[:ACTIVITY_LIMIT]


@app.get("/dashboard/events/{event_id}", response_class=HTMLResponse)
def event_page(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
               db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    stats = event_stats(db, event)
    net_mode = network.get_network_mode(db)
    wifi_ssid, _wifi_password = network.get_wifi_credentials(db)
    return render(request, "event.html", organiser=organiser, event=event, stats=stats,
                  guest_url=links.guest_link(event.public_id, db), activity=activity_feed(db, event),
                  zero_match_guests=stats["guests"] - stats["guests_with_matches"],
                  network_mode=net_mode, wifi_ssid=wifi_ssid, link=link_health(db))


@app.get("/dashboard/events/{event_id}/status.json")
def event_status(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    stats = event_stats(db, event)
    stats["zero_match_guests"] = stats["guests"] - stats["guests_with_matches"]
    return stats


@app.get("/dashboard/events/{event_id}/status.html", response_class=HTMLResponse)
def event_status_fragment(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                          db: Session = Depends(get_db)):
    """htmx polls this (O4 "refresh every 3s") and swaps it straight into the page --
    an HTML fragment rather than event_status's JSON, so no client JS template logic
    is needed for the numbers themselves."""
    event = event_or_404(event_id, db)
    stats = event_stats(db, event)
    return render(request, "fragments/stats.html", event=event, stats=stats,
                  zero_match_guests=stats["guests"] - stats["guests_with_matches"])


# ---------- O3 create/edit event ----------
@app.get("/dashboard/events/{event_id}/edit", response_class=HTMLResponse)
def event_edit_form(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                    db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    return render(request, "event_edit.html", organiser=organiser, event=event,
                  guest_url=links.guest_link(event.public_id, db))


EVENT_STATUSES = ("draft", "live", "closed", "archived")


@app.post("/dashboard/events/{event_id}/settings")
def update_settings(event_id: int, name: str = Form(...), event_date: str = Form(""),
                    status: str = Form("draft"), subtitle: str = Form(""), accent_color: str = Form("#7A4E2D"),
                    welcome_line: str = Form(""), tamil_enabled: str = Form("off"),
                    show_branding_footer: str = Form("on"), delivery_email: str = Form("off"),
                    guest_zip_size: str = Form("web"), retention_days: int = Form(60),
                    guest_view_until: str = Form(""), match_threshold: float = Form(0.55),
                    guests_open: str = Form("off"), pin_enabled: str = Form("off"),
                    organiser: Organiser = Depends(current_organiser),
                    db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    previous_status = event.status
    event.name = name.strip()[:200] or event.name
    event.event_date = event_date[:20]
    if status in EVENT_STATUSES:
        event.status = status
    event.subtitle = subtitle.strip()[:300]
    if accent_color.strip():
        event.accent_color = accent_color.strip()[:20]
    event.welcome_line = (welcome_line.strip() or event.welcome_line)[:2000]
    event.tamil_enabled = tamil_enabled == "on"
    event.show_branding_footer = show_branding_footer == "on"
    event.delivery_email = delivery_email == "on"
    event.guest_zip_size = "original" if guest_zip_size == "original" else "web"
    event.retention_days = min(365, max(1, retention_days))
    event.guest_view_until = guest_view_until[:20]
    event.match_threshold = min(0.7, max(0.35, match_threshold))
    # The maybe band has to move with it. Phase 1 added maybe_threshold as a
    # column with a sensible default but never wired it to this form, so an
    # organiser who tightened strictness left the maybe line where it was --
    # seen live at match=0.43 with maybe=0.60, a 0.17-wide band instead of 0.05,
    # which dumped hundreds of weak matches into "Is this you?" candidates.
    event.maybe_threshold = min(0.75, event.match_threshold + settings.maybe_gap)
    event.guests_open = guests_open == "on"
    event.pin_enabled = pin_enabled == "on"
    if event.pin_enabled and not event.guest_pin:
        event.guest_pin = generate_guest_pin()
    became_live = event.status == "live" and previous_status != "live"
    db.commit()
    if became_live:
        # The relay maps one public_id to one target, and until now it only ever
        # learned that mapping at tunnel start-up -- so an event switched to live
        # afterwards had a QR pointing at a public_id the relay had never heard of.
        # Registering here is what makes "set it live" actually mean live.
        manager = tunnel.get_active_manager()
        if manager and not manager.register_events():
            log.warning("event %s went live but relay registration did not succeed: %s",
                        event.id, manager.relay_last_error)
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/pin/regenerate")
def regenerate_pin(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    event.guest_pin = generate_guest_pin()
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/edit", 303)


@app.post("/dashboard/events/{event_id}/branding/{name}")
async def upload_branding(event_id: int, name: str, image: UploadFile = File(...),
                          organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    if name not in storage.BRANDING_NAMES:
        raise HTTPException(404)
    data = await image.read(MAX_UPLOAD_BYTES + 1)
    try:
        storage.save_branding_image(event.id, name, data)
    except ValueError:
        return RedirectResponse(f"/dashboard/events/{event.id}/edit?error=image", 303)
    setattr(event, "cover_photo" if name == "cover" else "logo", name)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/edit", 303)


@app.get("/dashboard/events/{event_id}/branding/{name}")
def admin_branding(event_id: int, name: str, organiser: Organiser = Depends(current_organiser),
                   db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    if name not in storage.BRANDING_NAMES:
        raise HTTPException(404)
    path = storage.branding_path(event.id, name)
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="image/jpeg")


# ---------- O5 photos ----------
PHOTO_FILTERS = ("all", "processing", "no_faces", "failed", "guests", "hidden")


def filtered_photos_query(event: Event, filter_name: str):
    q = select(Photo).where(Photo.event_id == event.id)
    if filter_name == "processing":
        q = q.where(Photo.status == "pending")
    elif filter_name == "no_faces":
        q = q.where(Photo.status == "done", Photo.face_count == 0)
    elif filter_name == "failed":
        q = q.where(Photo.status == "failed")
    elif filter_name == "guests":
        q = q.where(Photo.source != "photographer")
    elif filter_name == "hidden":
        q = q.where(Photo.hidden.is_(True))
    return q.order_by(Photo.id.desc())


def _import_result(request: Request) -> dict | None:
    """Parse the import outcome out of the query string, or None if this is a plain view."""
    q = request.query_params
    if "error" in q:
        reasons = {"not_a_folder": "That folder does not exist, or is not a folder."}
        return {"kind": "error", "text": reasons.get(q["error"], f"Import failed: {q['error']}")}
    if "saved" not in q:
        return None
    def n(key: str) -> int:
        try:
            return int(q.get(key, 0))
        except ValueError:
            return 0
    saved, duplicate, invalid = n("saved"), n("duplicate"), n("invalid")
    parts = [f"{saved} imported"]
    if duplicate:
        parts.append(f"{duplicate} already there")
    if invalid:
        parts.append(f"{invalid} could not be read")
    kind = "success" if saved else ("warning" if duplicate or invalid else "info")
    if not saved and not duplicate and not invalid:
        return {"kind": "warning", "text": "No images found in that folder."}
    return {"kind": kind, "text": ", ".join(parts) + "."}


@app.get("/dashboard/events/{event_id}/photos", response_class=HTMLResponse)
def event_photos_page(event_id: int, request: Request, filter: str = "all",
                      organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    if filter not in PHOTO_FILTERS:
        filter = "all"
    photos = db.scalars(filtered_photos_query(event, filter).limit(300)).all()
    counts = {name: db.scalar(select(func.count()).select_from(filtered_photos_query(event, name).subquery())) or 0
             for name in PHOTO_FILTERS}
    # Import result, carried back from the redirect. Until 2026-12-18 import-folder
    # redirected here with ?saved=&duplicate=&invalid= (or ?error=) and the page showed
    # none of it: a successful import of 300 photos and a mistyped path looked exactly
    # the same -- the page simply reloaded. "It isn't working" was the reasonable
    # conclusion, and it was wrong; the import had worked every time.
    return render(request, "event_photos.html", organiser=organiser, event=event, photos=photos,
                  active_filter=filter, counts=counts, disk=disk_status(),
                  import_result=_import_result(request))


@app.post("/dashboard/events/{event_id}/photos")
async def upload_photos(event_id: int, request: Request, files: list[UploadFile] = File(...),
                        organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    disk = disk_status()
    if disk["free_bytes"] is not None and disk["free_bytes"] < DISK_REFUSE_FREE_BYTES:
        message = "This laptop's disk is almost full. Free up space before uploading more photos."
        if "application/json" in request.headers.get("accept", ""):
            return JSONResponse({"saved": 0, "rejected": [message]}, status_code=507)
        return render(request, "message.html", 507, title="Disk almost full", body=message)

    saved, duplicate, rejected = 0, 0, []
    for f in files:
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            rejected.append(f"{f.filename}: larger than 40 MB")
            continue
        result = importing.import_photo_bytes(db, event, data, f.filename or "photo")
        if result == "saved":
            saved += 1
        elif result == "duplicate":
            duplicate += 1
        else:
            rejected.append(f"{f.filename}: not an image")
    db.commit()
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"saved": saved, "duplicate": duplicate, "rejected": rejected})
    return RedirectResponse(f"/dashboard/events/{event.id}/photos", 303)


@app.post("/dashboard/events/{event_id}/photos/import-folder")
def import_folder(event_id: int, folder: str = Form(...), organiser: Organiser = Depends(current_organiser),
                  db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    result = importing.import_from_folder(db, event, folder.strip())
    msg = (f"error={result['error']}" if "error" in result
          else f"saved={result['saved']}&duplicate={result['duplicate']}&invalid={result['invalid']}")
    return RedirectResponse(f"/dashboard/events/{event.id}/photos?{msg}", 303)


@app.post("/dashboard/events/{event_id}/watch-folder")
def set_watch_folder(event_id: int, folder: str = Form(""), organiser: Organiser = Depends(current_organiser),
                     db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    event.watch_folder = folder.strip()[:1000]
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/photos", 303)


@app.post("/dashboard/events/{event_id}/photos/bulk")
def bulk_photos(event_id: int, action: str = Form(...), ids: str = Form(""),
                organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    photo_ids = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    photos = db.scalars(select(Photo).where(Photo.event_id == event.id, Photo.id.in_(photo_ids))).all()
    for p in photos:
        if action == "hide":
            p.hidden = True
        elif action == "unhide":
            p.hidden = False
        elif action == "delete":
            storage.delete_photo(event.id, p.storage_key)
            db.delete(p)
        elif action == "retry" and p.status == "failed":
            p.status = "pending"
            p.error = ""
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/photos", 303)


@app.post("/dashboard/events/{event_id}/photos/{photo_id}/delete")
def delete_photo(event_id: int, photo_id: int, organiser: Organiser = Depends(current_organiser),
                 db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    photo = db.get(Photo, photo_id)
    if not photo or photo.event_id != event.id:
        raise HTTPException(404)
    storage.delete_photo(event.id, photo.storage_key)
    db.delete(photo)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/photos", 303)


@app.get("/dashboard/photos/{photo_id}/{variant}")
def admin_photo(photo_id: int, variant: str, organiser: Organiser = Depends(current_organiser),
               db: Session = Depends(get_db)):
    photo = db.get(Photo, photo_id)
    if not photo or variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    return FileResponse(storage.photo_path(photo.event_id, photo.storage_key, variant), media_type="image/jpeg")


# ---------- O6 guests ----------
@app.get("/dashboard/events/{event_id}/guests", response_class=HTMLResponse)
def event_guests_page(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                      db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id).order_by(Guest.id.desc())).all()
    # One grouped count rather than touching guest.matches per guest. That was an
    # N+1 that also pulled every Match row into Python just to test a boolean:
    # measured 243ms for 150 guests over 28,000 matches, against single-digit ms
    # for every other admin page. It grew with the event, which is exactly when
    # the organiser is most likely to be looking at this page.
    counts = dict(db.execute(
        select(Match.guest_id, func.count())
        .join(Guest).where(Guest.event_id == event.id, Match.hidden.is_(False))
        .group_by(Match.guest_id)
    ).all())
    zero_match = sum(1 for g in guests if not counts.get(g.id))
    return render(request, "event_guests.html", organiser=organiser, event=event, guests=guests,
                  match_counts=counts, zero_match=zero_match)


@app.post("/dashboard/events/{event_id}/guests/{guest_id}/delete")
def delete_guest(event_id: int, guest_id: int, organiser: Organiser = Depends(current_organiser),
                 db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    guest = db.get(Guest, guest_id)
    if not guest or guest.event_id != event.id:
        raise HTTPException(404)
    db.delete(guest)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}/guests", 303)


# ---------- O8 share kit ----------
WHATSAPP_TEMPLATE_EN = "Tap to see and save your photos from {name}: {url}"
WHATSAPP_TEMPLATE_TA = "{name} படங்களைப் பார்க்க, சேமிக்க தட்டவும்: {url}"


@app.get("/dashboard/events/{event_id}/share", response_class=HTMLResponse)
def event_share_page(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                     db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    guest_url = links.guest_link(event.public_id, db)
    return render(request, "event_share.html", organiser=organiser, event=event, guest_url=guest_url,
                  whatsapp_en=WHATSAPP_TEMPLATE_EN.format(name=event.name, url=guest_url),
                  whatsapp_ta=WHATSAPP_TEMPLATE_TA.format(name=event.name, url=guest_url))


@app.get("/dashboard/events/{event_id}/poster", response_class=HTMLResponse)
def event_poster(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                 db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    return render(request, "poster.html", event=event, guest_url=links.guest_link(event.public_id, db),
                  organiser=organiser)


@app.get("/dashboard/events/{event_id}/cards", response_class=HTMLResponse)
def event_cards(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    return render(request, "cards.html", event=event, guest_url=links.guest_link(event.public_id, db),
                  organiser=organiser)


@app.get("/dashboard/events/{event_id}/qr.png")
def event_qr(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    img = qrcode.make(links.guest_link(event.public_id, db), box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="qr-{event.public_id}.png"'})


# ---------- O9 settings (network mode docs/15; email docs/14) ----------
@app.get("/dashboard/settings", response_class=HTMLResponse)
def settings_page(request: Request, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    ssid, password = network.get_wifi_credentials(db)
    smtp = mailer.get_smtp_config(db)
    return render(request, "settings.html", organiser=organiser, network_mode=network.get_network_mode(db),
                  wifi_ssid=ssid, wifi_password=password, relay_url=settings.relay_url,
                  tunnel=tunnel.get_active_manager(), smtp=smtp,
                  sent_today=mailer.sent_in_last_24h(db))


@app.get("/dashboard/settings/backup")
def backup_now(organiser: Organiser = Depends(current_organiser)):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return StreamingResponse(backup.backup_zip_stream(settings.photos_dir), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="snapmatch-backup-{stamp}.zip"'})


@app.post("/dashboard/settings/network")
def update_network_settings(network_mode: str = Form("internet"), wifi_ssid: str = Form(""),
                            wifi_password: str = Form(""), organiser: Organiser = Depends(current_organiser),
                            db: Session = Depends(get_db)):
    network.set_network_mode(db, network_mode if network_mode in ("internet", "lan") else "internet")
    network.set_wifi_credentials(db, wifi_ssid.strip()[:200], wifi_password[:200])
    db.commit()
    return RedirectResponse("/dashboard/settings", 303)


@app.post("/dashboard/settings/smtp")
def update_smtp_settings(smtp_host: str = Form(""), smtp_port: int = Form(587), smtp_user: str = Form(""),
                         smtp_password: str = Form(""), mail_from: str = Form(""), mail_daily_cap: int = Form(400),
                         organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    mailer.set_smtp_config(db, host=smtp_host, port=smtp_port, user=smtp_user, password=smtp_password,
                           mail_from=mail_from or "SnapMatch <photos@example.com>", daily_cap=mail_daily_cap)
    db.commit()
    return RedirectResponse("/dashboard/settings", 303)


@app.post("/dashboard/settings/smtp/test")
def send_test_email(request: Request, test_email: str = Form(...),
                    organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    try:
        mailer.send_test(db, test_email.strip())
        db.commit()
        error = None
    except Exception as exc:  # noqa: BLE001
        error = str(exc)
    ssid, password = network.get_wifi_credentials(db)
    smtp = mailer.get_smtp_config(db)
    return render(request, "settings.html", organiser=organiser, network_mode=network.get_network_mode(db),
                 wifi_ssid=ssid, wifi_password=password, relay_url=settings.relay_url,
                 tunnel=tunnel.get_active_manager(), smtp=smtp, sent_today=mailer.sent_in_last_24h(db),
                 test_email_error=error, test_email_sent=(error is None), test_email_to=test_email)


@app.get("/dashboard/health", response_class=HTMLResponse)
def health_page(request: Request, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    return render(request, "health.html", organiser=organiser, health=system_health_full(db))


@app.get("/dashboard/wifi-qr.png")
def wifi_qr(organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    ssid, password = network.get_wifi_credentials(db)
    if not ssid:
        raise HTTPException(404, "No Wi-Fi network configured yet (Settings).")
    img = qrcode.make(network.wifi_qr_payload(ssid, password), box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.post("/dashboard/events/{event_id}/delete")
def delete_event(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    freed_bytes = storage.delete_event(event.id)
    db.query(Face).filter(Face.event_id == event.id).delete()
    db.delete(event)
    db.commit()
    freed_mb = round(freed_bytes / (1024 * 1024), 1)
    return RedirectResponse(f"/dashboard?deleted_mb={freed_mb}", 303)


@app.get("/dashboard/events/{event_id}/export")
def export_event(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    name = "".join(c if c.isalnum() else "-" for c in event.name).strip("-") or "event"
    return StreamingResponse(export_import.export_event_zip(db, event), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}-export.zip"'})


@app.get("/styleguide", response_class=HTMLResponse)
def styleguide(request: Request):
    """Every design-system component in every state (docs/12). Not behind
    current_organiser on purpose -- useful to check even before setup."""
    return render(request, "styleguide.html")


@app.get("/healthz")
def healthz():
    return {"ok": True}
