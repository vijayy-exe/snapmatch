"""Render the guest pages to static files for the edge (docs/20-edge.md).

    python scripts/build_edge_site.py [--out relay/edge-site] [--organiser NAME] [--contact TEXT]

One guest front end: the same Jinja templates and the same JS as the laptop's guest app.
The selfie page is rendered once for every event (the Worker's static assets serve it for
/e/<id> as the single-page fallback, without running the Worker); app/static/js/edge-boot.js
fills in the event's own details from /api/e/<id>.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.guest.app import DEFAULT_LANGUAGE  # noqa: E402
from app.i18n_loader import all_strings  # noqa: E402
from app.web import _icon_sprite, templates  # noqa: E402

# A stand-in event: everything optional shown, so edge-boot.js only ever removes or fills.
EDGE_EVENT = SimpleNamespace(
    public_id="", name="", subtitle="", welcome_line="", cover_photo=None, logo=None,
    tamil_enabled=True, guests_open=True, pin_enabled=True, show_branding_footer=False,
)

HEADERS = """/*
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  X-Robots-Tag: noindex, nofollow
  Permissions-Policy: camera=(self), geolocation=(), microphone=()
/static/*
  Cache-Control: public, max-age=3600
/
  Cache-Control: no-cache
/index.html
  Cache-Control: no-cache
/g
  Cache-Control: no-cache
/privacy
  Cache-Control: no-cache
"""


def render(name: str, **ctx) -> str:
    request = SimpleNamespace(url=SimpleNamespace(path="/"))
    ctx.setdefault("icon_sprite", _icon_sprite())
    ctx.setdefault("launcher_active", False)
    ctx.setdefault("guest_local", "")
    return templates.env.get_template(name).render(request=request, **ctx)


def build(out: Path, organiser: str = "", contact: str = "") -> list[str]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    shutil.copytree(ROOT / "app" / "static", out / "static",
                    ignore=shutil.ignore_patterns("admin-*.js", ".DS_Store"))
    strings = all_strings()
    pages = {
        "index.html": render("guest_form.html", event=EDGE_EVENT, photo_count=0, i18n=strings,
                             default_lang=DEFAULT_LANGUAGE, accent_style="", organiser_name=organiser,
                             relay_origin="", edge=True),
        "g.html": render("gallery.html", i18n=strings, default_lang=DEFAULT_LANGUAGE, edge=True),
        "privacy.html": render("privacy.html", organiser_name=organiser, contact=contact, edge=True),
    }
    for name, html in pages.items():
        (out / name).write_text(html, encoding="utf-8")
    (out / "_headers").write_text(HEADERS, encoding="utf-8")
    return sorted(pages)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "relay" / "edge-site"))
    ap.add_argument("--organiser", default="")
    ap.add_argument("--contact", default="")
    args = ap.parse_args(argv)
    pages = build(Path(args.out), args.organiser, args.contact)
    files = sum(1 for p in Path(args.out).rglob("*") if p.is_file())
    print(f"edge site: {', '.join(pages)}; {files} files in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
