"""Older phones (step 4, 24 Dec 2026). The oldest supported browsers are iOS 15.4 and
Chrome 111. Older ones get a readable message instead of a blank page, and every rule
that uses color-mix() has a plain-colour fallback, because browsers without color-mix
drop the whole declaration (fields lost their borders)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("playwright")

from .test_gallery_playwright import browser, live_guest_server, page  # noqa: F401  (fixtures)

CSS = Path(__file__).resolve().parents[1] / "app" / "static" / "css"
FALLBACK_AT = "@supports not (color: color-mix(in srgb, red 50%, blue))"


def _rules(text: str):
    """(selector, body) pairs, outside the fallback block, for rules that use color-mix."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    main = text.split(FALLBACK_AT)[0]
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", main):
        sel, body = m.group(1).strip(), m.group(2)
        if "color-mix(" in body and not sel.startswith(("0%", "100%")) and "%" not in sel:
            yield sel, body


def _fallback(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    assert FALLBACK_AT in text
    return text.split(FALLBACK_AT, 1)[1]


@pytest.mark.parametrize("name", ["app.css", "guest.css"])
def test_every_color_mix_rule_has_a_fallback(name):
    text = (CSS / name).read_text()
    fallback = _fallback(text)
    missing = []
    for sel, body in _rules(text):
        props = re.findall(r"([\w-]+)\s*:\s*[^;]*color-mix\(", body)
        first = sel.split(",")[0].strip()
        block = re.search(re.escape(first) + r"[^{]*\{([^}]*)\}", fallback)
        if not block:
            missing.append(f"{sel}: no fallback rule")
            continue
        for prop in props:
            if not re.search(r"(^|[;\s])" + re.escape(prop) + r"\s*:", block.group(1)):
                missing.append(f"{sel}: {prop}")
    assert not missing, missing


def test_tokens_have_fallbacks():
    fallback = _fallback((CSS / "app.css").read_text())
    for token in ("--accent-soft", "--accent-ink"):
        assert token in fallback


def test_modern_browser_shows_no_old_browser_message(live_guest_server, page):  # noqa: F811
    page.goto(f"{live_guest_server}/g#g=not-a-real-token")
    page.wait_for_selector("#galleryGone:not([hidden])", timeout=10000)
    assert page.locator("#oldBrowser").count() == 0


def test_old_browser_gets_a_readable_message(live_guest_server, page):  # noqa: F811
    # What a phone before iOS 15.4 / Chrome 108 reports for dvh.
    page.add_init_script("CSS.supports = function () { return false; };")
    page.goto(f"{live_guest_server}/g#g=not-a-real-token")
    box = page.wait_for_selector("#oldBrowser", timeout=10000)
    assert "too old" in box.inner_text()
