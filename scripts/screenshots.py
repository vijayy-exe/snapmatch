"""Screenshot the styleguide and every page in docs/13-screens.md, at 360px and
1280px, light and dark, into screenshots/ (gitignored). The visual test for T3 and
for each screen task after it -- re-run any time and diff by eye.

Usage:
    python scripts/screenshots.py

Starts its own isolated server (a temp data dir, random high ports) so this never
touches real data, seeds one organiser/event/guest directly in the database (no need
for a real selfie image), then drives both apps with Playwright.
"""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT_DIR = ROOT / "screenshots"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    data_dir = Path(tempfile.mkdtemp(prefix="snapmatch2-screenshots-"))
    guest_port = _free_port()
    admin_port = _free_port()
    os.environ["SNAP_DATA_DIR"] = str(data_dir)
    os.environ["SNAP_GUEST_PORT"] = str(guest_port)
    os.environ["SNAP_ADMIN_PORT"] = str(admin_port)
    os.environ["SNAP_START_WORKER"] = "0"
    os.environ["SNAP_SMTP_HOST"] = ""
    os.environ["SNAP_SECRET_KEY"] = "screenshots-secret"

    import uvicorn

    from app.admin.app import app as admin_app
    from app.db import Event, Guest, Organiser, SessionLocal, init_db, new_token
    from app.guest.app import app as guest_app

    init_db()  # organiser is created further down, *after* the O1-setup screenshot --
               # otherwise /setup just redirects to /dashboard and the shot is useless.

    def _run(app, port):
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")

    admin_thread = threading.Thread(target=_run, args=(admin_app, admin_port), daemon=True)
    guest_thread = threading.Thread(target=_run, args=(guest_app, guest_port), daemon=True)
    admin_thread.start()
    guest_thread.start()
    time.sleep(2)

    from playwright.sync_api import sync_playwright

    admin = f"http://127.0.0.1:{admin_port}"
    guest = f"http://127.0.0.1:{guest_port}"

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)

    widths = [360, 1280]
    schemes = ["light", "dark"]

    def capture(browser, pages: dict[str, str]) -> None:
        for name, url in pages.items():
            for width in widths:
                for scheme in schemes:
                    page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
                    try:
                        page.goto(url, wait_until="networkidle", timeout=15000)
                        page.wait_for_timeout(150)
                        out = OUT_DIR / f"{name}-{width}-{scheme}.png"
                        page.screenshot(path=str(out), full_page=True)
                        print(f"  {out.name}", flush=True)
                    except Exception as exc:  # noqa: BLE001
                        print(f"  FAILED {name} ({url}): {exc}", file=sys.stderr, flush=True)
                    finally:
                        page.close()

    with sync_playwright() as p:
        browser = p.chromium.launch()

        # O1-setup only shows real content before an Organiser exists at all.
        capture(browser, {"styleguide": f"{admin}/styleguide", "O1-setup": f"{admin}/setup"})

        with SessionLocal() as db:
            db.add(Organiser(id=1, name="Demo Studio", password_hash=None))
            event = Event(name="Priya and Arjun's wedding", subtitle="27 Jan 2027", accent_color="#7A1F2B")
            db.add(event)
            db.commit()
            guest_row = Guest(event_id=event.id, email="demo-guest@example.com", embedding=b"\x00" * 512,
                              token=new_token(), consent_text_version="screenshots")
            db.add(guest_row)
            db.commit()
            public_id, token, event_id = event.public_id, guest_row.token, event.id

        # docs/13 screen id -> url. Screens not yet built just capture whatever exists
        # today at the closest matching route -- re-running this script after each
        # later task picks up the real rebuild for free.
        capture(browser, {
            "G1-welcome": f"{guest}/e/{public_id}",
            "G5-gallery": f"{guest}/g#g={token}",
            "O2-dashboard": f"{admin}/dashboard",
            "O4-event-dashboard": f"{admin}/dashboard/events/{event_id}",
            "O8-poster": f"{admin}/dashboard/events/{event_id}/poster",
            "privacy": f"{guest}/privacy",
        })

        browser.close()

    print(f"\nWrote screenshots to {OUT_DIR}")
    shutil.rmtree(data_dir, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)  # the uvicorn server threads are daemons but uvicorn installs signal
                 # handlers that can keep the interpreter alive otherwise


if __name__ == "__main__":
    main()
