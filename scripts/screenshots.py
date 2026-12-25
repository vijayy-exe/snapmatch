"""Screenshot every screen in docs/13 on phone and laptop sizes, light and dark, and in
Tamil, into screenshots/ (gitignored). Run it any time and look at the result.

    python scripts/screenshots.py                          # the test pictures
    python scripts/screenshots.py --photos ~/Pictures/x    # your own, for a fairer look
    python scripts/screenshots.py --only G5,O4             # just some screens

Starts its own servers with a temporary data folder, so it never touches real events.
"""
from __future__ import annotations

import argparse
import io
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "screenshots"
SHAPES = [(3, 2), (2, 3), (4, 3), (3, 2), (1, 1), (2, 3), (16, 9), (3, 2), (4, 5)]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pictures(folder: Path | None) -> list[bytes]:
    """Up to 18 pictures, cropped to a mix of shapes the way an event's photos are."""
    from PIL import Image, ImageOps

    source = folder or ROOT / "tests" / "fixtures"
    files = sorted(p for p in source.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".heic"})[:18]
    out = []
    for i in range(18 if files else 0):
        with Image.open(files[i % len(files)]) as img:
            w, h = SHAPES[i % len(SHAPES)]
            img = ImageOps.fit(img.convert("RGB"), (1200 * w // max(w, h), 1200 * h // max(w, h)))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        out.append(buf.getvalue())
    return out


def seed(pictures: list[bytes]) -> dict:
    from app import seq, storage
    from app.db import Event, Face, Guest, Match, Organiser, Photo, SessionLocal, new_token, utcnow

    def event_day(days: int) -> str:
        return (utcnow() + timedelta(days=days)).date().isoformat()

    with SessionLocal() as db:
        db.add(Organiser(id=1, name="Demo Studio", password_hash=None))
        event = Event(name="Priya and Arjun", subtitle="Chennai", accent_color="#7A1F2B",
                      event_date=event_day(3), status="live", tamil_enabled=True, guest_uploads=True, delivery_email=True,
                      pin_enabled=False)
        plain = Event(name="Meera turns sixty", accent_color="#1F6F78", event_date=event_day(40))
        old = Event(name="Office family day", accent_color="#2F6B4F", event_date=event_day(-9), status="closed",
                    guests_open=False)
        db.add_all([event, plain, old])
        db.commit()
        storage.save_branding_image(event.id, "cover", pictures[0])
        event.cover_photo = "cover"
        guests = [Guest(event_id=event.id, embedding=b"\0" * 512, token=new_token(), consent_text_version="demo",
                        created_at=utcnow() - timedelta(minutes=7 * i)) for i in range(6)]
        db.add_all(guests)
        db.commit()
        me = guests[0]
        for i in range(54):
            key, w, h, sha = storage.save_photo(event.id, pictures[i % len(pictures)])
            photo = Photo(event_id=event.id, original_name=f"DSC_{4100 + i}.jpg", storage_key=key, width=w, height=h,
                          sha1=f"{sha[:30]}{i}", status="pending" if i > 48 else "done", face_count=0 if i % 9 == 8 else 3,
                          seq=seq.next_photo_seq(db, event.id), source="guest" if i % 7 == 3 else "photographer")
            if i in (50, 51, 52):
                photo.source, photo.approval, photo.uploader_guest_id = "guest", "waiting", me.id
            db.add(photo)
            db.flush()
            db.add(Face(photo_id=photo.id, event_id=event.id, embedding=b"\0" * 512, height_px=200, box="100,100,300,300"))
            for n, g in enumerate(guests[:5]):
                if i < 49 and i % (n + 1) == 0:
                    db.add(Match(guest_id=g.id, photo_id=photo.id, distance=0.3, seq=seq.next_match_seq(db, event.id)))
        db.commit()
        return {"event": event.id, "public": event.public_id, "token": me.token, "plain": plain.public_id, "empty": plain.id,
                "closed": old.public_id}


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("--photos", type=Path)
    args.add_argument("--only", default="", help="comma separated starts of screen names")
    args.add_argument("--sharp", action="store_true", help="twice the pixels, for showing to people")
    args.add_argument("--engine", default="chromium", choices=("chromium", "webkit", "firefox"),
                      help="browser engine: webkit is Safari on iPhone, chromium is Chrome on Android")
    opts = args.parse_args()
    only = tuple(s for s in opts.only.split(",") if s)

    data_dir = Path(tempfile.mkdtemp(prefix="snapmatch2-screenshots-"))
    guest_port, admin_port = _free_port(), _free_port()
    os.environ.update(SNAP_DATA_DIR=str(data_dir), SNAP_GUEST_PORT=str(guest_port), SNAP_ADMIN_PORT=str(admin_port),
                      SNAP_START_WORKER="0", SNAP_SMTP_HOST="", SNAP_RELAY_URL="https://photos.example.com", SNAP_SECRET_KEY="screenshots-secret")

    import uvicorn

    from app.admin.app import app as admin_app
    from app.db import init_db
    from app.guest.app import app as guest_app

    init_db()
    for app, port in ((admin_app, admin_port), (guest_app, guest_port)):
        threading.Thread(target=uvicorn.run, args=(app,), kwargs=dict(host="127.0.0.1", port=port, log_level="warning"),
                         daemon=True).start()
    time.sleep(2)

    from playwright.sync_api import sync_playwright

    admin, guest = f"http://127.0.0.1:{admin_port}", f"http://127.0.0.1:{guest_port}"
    out_dir = OUT_DIR if opts.engine == "chromium" else OUT_DIR / opts.engine
    out_dir.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []

    with sync_playwright() as p:
        if opts.engine == "chromium":
            browser = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        else:
            browser = getattr(p, opts.engine).launch()
        mobile_ok = opts.engine != "firefox"  # Firefox has no is_mobile emulation

        def shot(name, url, act=None, widths=(390, 1280), schemes=("light", "dark"), full=True, lang="en", asked=True):
            if only and not name.startswith(only):
                return
            for width in widths:
                for scheme in schemes:
                    label = f"{name}-{width}-{scheme}"
                    ctx = browser.new_context(viewport={"width": width, "height": 844 if width < 700 else 860}, color_scheme=scheme,
                                              has_touch=width < 700, **({"is_mobile": width < 700} if mobile_ok else {}),
                                              device_scale_factor=2 if opts.sharp else 1)
                    page = ctx.new_page()
                    page.set_default_timeout(5000)
                    page.on("pageerror", lambda e, label=label: problems.append(f"{label}: {e}"))
                    page.on("console", lambda m, label=label: problems.append(f"{label}: {m.text}") if m.type == "error" else None)
                    page.add_init_script(f"localStorage.setItem('snapmatch-lang', '{lang}')")
                    if asked and "#g=" in url:  # already answered "Is this you?"
                        page.add_init_script(f"localStorage.setItem('snapmatch-asked-{url.split('#g=')[1][:12]}', '1')")
                    try:
                        page.goto(url, wait_until="load", timeout=15000)
                        page.wait_for_timeout(700)
                        if act:
                            act(page)
                            page.wait_for_timeout(600)
                        page.screenshot(path=str(out_dir / f"{label}.png"), full_page=full)
                        wide = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                        if wide > 1:
                            problems.append(f"{label}: {wide}px too wide")
                    except Exception as exc:  # noqa: BLE001
                        problems.append(f"{label}: {str(exc).splitlines()[0]}")
                    finally:
                        ctx.close()

        # Setup only shows before there is an organiser.
        shot("O1-welcome", f"{admin}/setup", schemes=("light",))
        shot("O1-profile", f"{admin}/setup/profile", schemes=("light",))
        shot("O1-password", f"{admin}/setup/password", schemes=("light",), widths=(1280,))
        shot("O1-connection", f"{admin}/setup/connection", schemes=("light",), widths=(1280,))
        ids = seed(_pictures(opts.photos))
        ev = f"{admin}/dashboard/events/{ids['event']}"
        g5 = f"{guest}/g#g={ids['token']}"

        def click(*selectors):
            def go(page):
                for s in selectors:
                    page.locator(s).first.click()
                    page.wait_for_timeout(500)
            return go

        phone = dict(widths=(390,), full=False, schemes=("light",))
        shot("G1-welcome", f"{guest}/e/{ids['public']}")
        shot("G1-tamil", f"{guest}/e/{ids['public']}", lang="ta", widths=(360,))
        shot("G1-plain", f"{guest}/e/{ids['plain']}", schemes=("light",))
        shot("G1-closed", f"{guest}/e/{ids['closed']}", schemes=("light",), widths=(390,))
        shot("G2-selfie", f"{guest}/e/{ids['public']}", click("label:has(#consentBox)", "label:has(#adultBox)", "#startSelfieBtn"), **phone)
        shot("G5-gallery", g5, full=False, schemes=("light",))
        shot("G5-scrolled", g5, lambda page: page.evaluate("scrollTo(0, 900)"), **phone)
        shot("G5-tamil", g5, lang="ta", **phone)
        shot("G5-gone", f"{guest}/g#g=nothing", **phone)
        shot("G6-viewer", g5, click(".tile:nth-child(3)"), full=False, schemes=("light",))
        shot("G7-download", g5, click("#downloadAllBtn"), full=False, schemes=("light",))
        shot("G8-menu", g5, click("#menuBtn"), **phone)
        shot("G8-delete", g5, click("#menuBtn", "#menuSheetBody .danger"), **phone)
        shot("G4-save", g5, click("#menuBtn", "#menuSheetBody [data-sheet-open=saveLinkSheet]"), **phone)
        shot("G9-ask", g5, asked=False, **phone)
        shot("G9-add", g5, click("#addPhotosBtn"), **phone)
        shot("G9-mine", g5, click("[data-tab=mine]"), **phone)
        shot("privacy", f"{guest}/privacy", schemes=("light",))
        shot("O2-events", f"{admin}/dashboard")
        shot("O3-new", f"{admin}/dashboard", click("[data-sheet-open=newEvent]"), schemes=("light",), full=False)
        shot("O4-event", ev)
        shot("O4-empty", f"{admin}/dashboard/events/{ids['empty']}", schemes=("light",), widths=(1280,))
        shot("O5-photos", f"{ev}/photos")
        shot("O5-select", f"{ev}/photos", click(".pick >> nth=1", ".pick >> nth=2"), schemes=("light",), widths=(1280,))
        shot("O6-guests", f"{ev}/guests")
        shot("O7-approvals", f"{ev}/approvals", schemes=("light",))
        shot("O8-share", f"{ev}/share", schemes=("light",))
        shot("O8-poster", f"{ev}/poster", schemes=("light",), widths=(1280,))
        shot("O8-cards", f"{ev}/cards", schemes=("light",), widths=(1280,))
        shot("O9-edit", f"{ev}/edit")
        shot("O9-confirm", f"{ev}/edit", click("text=Delete event"), schemes=("light",), widths=(1280,), full=False)
        shot("O10-settings", f"{admin}/dashboard/settings")
        shot("O11-health", f"{admin}/dashboard/health")
        shot("styleguide", f"{admin}/styleguide")
        browser.close()

    print(f"Screenshots are in {out_dir}")
    print("\n".join(problems) if problems else "No page errors and nothing too wide.")
    shutil.rmtree(data_dir, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)  # uvicorn's threads can keep the interpreter alive


if __name__ == "__main__":
    main()
