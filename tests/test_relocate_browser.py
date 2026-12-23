"""relocate.js: an open guest page whose tunnel address died finds the new one via the relay,
keeping the token in the fragment. Real WebKit, all addresses faked inside the browser."""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
JS = (ROOT / "app" / "static" / "js" / "relocate.js").read_text()
OLD = "https://old-dead.trycloudflare.com"
NEW = "https://new-alive.trycloudflare.com"
RELAY = "https://relay.example.test"


def _run(where_body: str, new_up: bool = True):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = p.webkit.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"webkit not installed: {e}")
        try:
            page = browser.new_page()
            page.add_init_script("AbortSignal.timeout = undefined;")  # like iOS 15
            page.route(OLD + "/**", lambda r: r.fulfill(
                status=200, content_type="text/html",
                body=f"<html><body>old<script>{JS}</script></body></html>") if r.request.url.endswith("/page")
                else r.abort("connectionrefused"))
            page.route(RELAY + "/api/where/**", lambda r: r.fulfill(
                status=200, content_type="application/json", body=where_body,
                headers={"access-control-allow-origin": "*"}))
            page.route(NEW + "/**", lambda r: (r.fulfill(
                status=200, content_type="application/json", body='{"ok":true}',
                headers={"access-control-allow-origin": "*"}) if r.request.url.endswith("/healthz")
                else r.fulfill(status=200, content_type="text/html", body="<html><body>LANDED</body></html>"))
                if new_up else r.abort("connectionrefused"))
            page.goto(OLD + "/page")
            moved = page.evaluate(f"window.snapRelocate({RELAY!r}, 'ev1', '/g#g=tok123')")
            if moved:
                page.wait_for_url(NEW + "/g#g=tok123", timeout=10000)
            return moved, page.url
        finally:
            browser.close()


def test_moves_to_the_new_address_with_the_token():
    moved, url = _run(f'{{"addresses": ["{OLD}", "{NEW}"]}}')
    assert moved is True
    assert url == NEW + "/g#g=tok123"


def test_stays_put_when_the_relay_knows_only_this_address():
    moved, url = _run(f'{{"addresses": ["{OLD}"]}}')
    assert moved is False and url == OLD + "/page"


def test_stays_put_when_the_new_address_does_not_answer():
    moved, url = _run(f'{{"addresses": ["{NEW}"]}}', new_up=False)
    assert moved is False and url == OLD + "/page"
