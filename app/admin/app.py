"""Organiser dashboard: event management, photo upload, settings. Never tunnelled --
binds to 127.0.0.1 only (docs/11 architecture rule 1)."""
from __future__ import annotations

import io
from contextlib import asynccontextmanager

import qrcode
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

from .. import links, seq, storage
from ..auth import check_password, current_organiser, get_organiser, hash_password
from ..config import BASE_DIR, settings
from ..db import Event, Face, Guest, Match, Organiser, Photo, get_db, init_db
from ..web import rate_limit, render

MAX_UPLOAD_BYTES = 40 * 1024 * 1024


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
    if organiser.password_hash and not request.session.get("authenticated"):
        return RedirectResponse("/login", 303)
    return RedirectResponse("/dashboard", 303)


@app.get("/setup", response_class=HTMLResponse)
def setup_form(request: Request, db: Session = Depends(get_db)):
    if get_organiser(db):
        return RedirectResponse("/", 303)
    return render(request, "setup.html")


@app.post("/setup")
def setup(request: Request, name: str = Form(...), password: str = Form(""), db: Session = Depends(get_db)):
    if get_organiser(db):
        return RedirectResponse("/", 303)
    if password and len(password) < 8:
        return render(request, "setup.html", 400, error="Password must be 8+ characters, or leave it blank.")
    organiser = Organiser(id=1, name=name.strip()[:200] or "Organiser",
                          password_hash=hash_password(password) if password else None)
    db.add(organiser)
    db.commit()
    request.session["authenticated"] = True
    return RedirectResponse("/dashboard", 303)


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, db: Session = Depends(get_db)):
    organiser = get_organiser(db)
    if not organiser:
        return RedirectResponse("/setup", 303)
    if not organiser.password_hash:
        return RedirectResponse("/dashboard", 303)
    return render(request, "login.html")


@app.post("/login")
def login(request: Request, password: str = Form(...), db: Session = Depends(get_db)):
    rate_limit(request, "admin-login", 20, 600)
    organiser = get_organiser(db)
    if not organiser or not organiser.password_hash or not check_password(password, organiser.password_hash):
        return render(request, "login.html", 400, error="Wrong password.")
    request.session["authenticated"] = True
    return RedirectResponse("/dashboard", 303)


@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)


# ---------- organiser dashboard ----------
def event_stats(db: Session, event: Event) -> dict:
    by_status = dict(db.execute(select(Photo.status, func.count()).where(Photo.event_id == event.id)
                                .group_by(Photo.status)).all())
    return {
        "photos": sum(by_status.values()),
        "pending": by_status.get("pending", 0),
        "failed": by_status.get("failed", 0),
        "faces": db.scalar(select(func.count()).select_from(Face).where(Face.event_id == event.id)) or 0,
        "guests": db.scalar(select(func.count()).select_from(Guest).where(Guest.event_id == event.id)) or 0,
        "verified": db.scalar(select(func.count()).select_from(Guest)
                              .where(Guest.event_id == event.id, Guest.verified_at.is_not(None))) or 0,
        "matches": db.scalar(select(func.count()).select_from(Match).join(Guest)
                             .where(Guest.event_id == event.id)) or 0,
    }


def event_or_404(event_id: int, db: Session) -> Event:
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(404)
    return event


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    events = db.scalars(select(Event).order_by(Event.id.desc())).all()
    return render(request, "dashboard.html", organiser=organiser,
                  events=[(e, event_stats(db, e)) for e in events])


@app.post("/dashboard/events")
def create_event(name: str = Form(...), event_date: str = Form(""),
                 organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = Event(name=name.strip()[:200] or "Untitled event", event_date=event_date[:20])
    db.add(event)
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.get("/dashboard/events/{event_id}", response_class=HTMLResponse)
def event_page(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
               db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    photos = db.scalars(select(Photo).where(Photo.event_id == event.id).order_by(Photo.id.desc()).limit(300)).all()
    guests = db.scalars(select(Guest).where(Guest.event_id == event.id).order_by(Guest.id.desc())).all()
    guest_url = links.guest_link(event.public_id)
    return render(request, "event.html", organiser=organiser, event=event, photos=photos, guests=guests,
                  stats=event_stats(db, event), guest_url=guest_url)


@app.get("/dashboard/events/{event_id}/status.json")
def event_status(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    return event_stats(db, event_or_404(event_id, db))


@app.post("/dashboard/events/{event_id}/photos")
async def upload_photos(event_id: int, request: Request, files: list[UploadFile] = File(...),
                        organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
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
        db.add(Photo(event_id=event.id, original_name=(f.filename or "photo")[:300], storage_key=key, width=w, height=h,
                    seq=seq.next_photo_seq(db, event.id)))
        saved += 1
    db.commit()
    if "application/json" in request.headers.get("accept", ""):
        return JSONResponse({"saved": saved, "rejected": rejected})
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/settings")
def update_settings(event_id: int, name: str = Form(...), event_date: str = Form(""),
                    match_threshold: float = Form(...), retention_days: int = Form(...),
                    guests_open: str = Form("off"), organiser: Organiser = Depends(current_organiser),
                    db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    event.name = name.strip()[:200] or event.name
    event.event_date = event_date[:20]
    event.match_threshold = min(0.7, max(0.35, match_threshold))
    event.retention_days = min(365, max(1, retention_days))
    event.guests_open = guests_open == "on"
    db.commit()
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.post("/dashboard/events/{event_id}/delete")
def delete_event(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    storage.delete_event(event.id)
    db.query(Face).filter(Face.event_id == event.id).delete()
    db.delete(event)
    db.commit()
    return RedirectResponse("/dashboard", 303)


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
    return RedirectResponse(f"/dashboard/events/{event.id}", 303)


@app.get("/dashboard/events/{event_id}/qr.png")
def event_qr(event_id: int, organiser: Organiser = Depends(current_organiser), db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    img = qrcode.make(links.guest_link(event.public_id), box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="qr-{event.public_id}.png"'})


@app.get("/dashboard/events/{event_id}/poster", response_class=HTMLResponse)
def event_poster(event_id: int, request: Request, organiser: Organiser = Depends(current_organiser),
                 db: Session = Depends(get_db)):
    event = event_or_404(event_id, db)
    return render(request, "poster.html", event=event, guest_url=links.guest_link(event.public_id),
                  organiser=organiser)


@app.get("/dashboard/photos/{photo_id}/{variant}")
def admin_photo(photo_id: int, variant: str, organiser: Organiser = Depends(current_organiser),
               db: Session = Depends(get_db)):
    photo = db.get(Photo, photo_id)
    if not photo or variant not in ("thumb", "web", "original"):
        raise HTTPException(404)
    return FileResponse(storage.photo_path(photo.event_id, photo.storage_key, variant), media_type="image/jpeg")


@app.get("/styleguide", response_class=HTMLResponse)
def styleguide(request: Request):
    """Every design-system component in every state (docs/12). Not behind
    current_organiser on purpose -- useful to check even before setup."""
    return render(request, "styleguide.html")


@app.get("/healthz")
def healthz():
    return {"ok": True}
