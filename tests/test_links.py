"""Guest/gallery link style: plain paths by default, ?e=/?g= with SNAP_LINK_STYLE=redirect."""
from __future__ import annotations

from app import links
from app.config import settings


def test_path_style_by_default():
    assert settings.link_style == "path"
    assert links.guest_link("abc123").endswith("/e/abc123")
    assert links.gallery_link("tok456").endswith("/g/tok456")


def test_redirect_style(monkeypatch):
    monkeypatch.setattr(settings, "link_style", "redirect")
    assert links.guest_link("abc123").endswith("/?e=abc123")
    assert links.gallery_link("tok456").endswith("/?g=tok456")
