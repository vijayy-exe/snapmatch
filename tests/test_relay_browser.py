"""The relay's pages in a real browser engine, against a local relay (wrangler dev).

Found 23 Dec 2026: the "Back in a moment" page never tried again, because its retry
<script> was inserted with innerHTML, and browsers never run scripts added that way.
A guest whose phone opened the QR while the laptop was down was stuck until they
rescanned. This test runs the real Worker locally (never the deployed one, and never
touching the live relay's KV), lets the "laptop" be down, then brings it back, and
checks the open page reaches the guest page by itself.

The tunnel address is faked inside the browser with page.route, so nothing leaves
this Mac. Slow (about 35 s per engine): the page waits 30 s between tries by design.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# SNAP_TEST_RELAY_DIR lets the test run against an older copy of the Worker, to show it fails there.
RELAY = Path(os.environ.get("SNAP_TEST_RELAY_DIR", ROOT / "relay"))
WRANGLER = ROOT / "relay" / "node_modules" / ".bin" / "wrangler"

pytestmark = pytest.mark.skipif(
    not WRANGLER.exists() or shutil.which("node") is None,
    reason="relay dependencies not installed (cd relay && npm ci)",
)

FAKE_TARGET = "https://snaptest-offline-retry.trycloudflare.com"
FAKE_SPARE = "https://snaptest-spare.trycloudflare.com"
PUBLIC_ID = "relaytest1"
SPARE_ID = "relaytest2"
REAL_PAGE_MARK = "REAL-GUEST-PAGE-7f3a"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(url: str, body: bytes, headers: dict | None = None) -> dict:
    req = urllib.request.Request(url, data=body, method="POST", headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


@pytest.fixture(scope="module")
def relay_url():
    port = _free_port()
    state = Path(tempfile.mkdtemp(prefix="relay-test-state-"))
    env = dict(os.environ, WRANGLER_SEND_METRICS="false", CI="1")
    proc = subprocess.Popen(
        [str(WRANGLER), "dev", "--ip", "127.0.0.1", "--port", str(port), "--persist-to", str(state)],
        cwd=RELAY, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                urllib.request.urlopen(base + "/nothing", timeout=2)
            except urllib.error.HTTPError:
                break  # the Worker answered (404 json): it is up
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        else:
            pytest.fail("local relay did not start")
        install = _post(base + "/api/install", b"")
        _register(base, install, PUBLIC_ID, FAKE_TARGET)
        _register(base, install, SPARE_ID, FAKE_TARGET, FAKE_SPARE)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(state, ignore_errors=True)


def _register(base: str, install: dict, public_id: str, target: str, spare: str = "") -> None:
    body = json.dumps({"install_id": install["install_id"], "public_id": public_id, "target": target,
                       "spare": spare, "title": "Relay Test", "ts": int(time.time())}).encode()
    sig = hmac.new(install["secret"].encode(), body, hashlib.sha256).hexdigest()
    assert _post(base + "/api/register", body, {"X-Sig": sig})["ok"] is True


def _fake_laptop(page, state: dict, target: str = FAKE_TARGET) -> None:
    def handle(route):
        url = route.request.url
        if not state["up"]:
            route.abort("connectionrefused")
        elif url.endswith("/healthz"):
            route.fulfill(status=200, content_type="application/json", body='{"ok": true}',
                          headers={"access-control-allow-origin": "*"})
        else:
            route.fulfill(status=200, content_type="text/html", body=f"<html><body>{REAL_PAGE_MARK}</body></html>")
    page.route(target + "/**", handle)


@pytest.mark.parametrize("engine", ["chromium", "webkit", "firefox"])
def test_offline_page_recovers_by_itself_when_the_laptop_returns(relay_url, engine):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            browser = getattr(p, engine).launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"{engine} not installed: {e}")
        try:
            page = browser.new_page(viewport={"width": 375, "height": 740})
            state = {"up": False}
            _fake_laptop(page, state)
            page.goto(f"{relay_url}/e/{PUBLIC_ID}")
            # Wait for the offline state, whatever its wording: the "checking" text is gone.
            page.wait_for_function(
                "() => !/Opening your photos|Connecting to the photo host/.test(document.body.innerText)",
                timeout=15000)
            # Laptop comes back. No tap, no rescan: the open page must get there itself.
            state["up"] = True
            page.wait_for_url(f"{FAKE_TARGET}/e/{PUBLIC_ID}*", timeout=45000)
            assert REAL_PAGE_MARK in page.content()
        finally:
            browser.close()


def test_unknown_event_offline_page_also_retries(relay_url):
    """The 404 page (event not registered yet) carries its own retry script."""
    with urllib.request.urlopen(relay_url + "/e/" + PUBLIC_ID, timeout=10) as r:
        assert r.status == 200
    try:
        urllib.request.urlopen(relay_url + "/e/notregistered", timeout=10)
    except urllib.error.HTTPError as e:
        html = e.read().decode()
        assert "Back in a moment" in html
        assert "location.reload" in html
    else:
        pytest.fail("expected 404 for an unknown event")


def _launch(p, engine):
    try:
        return getattr(p, engine).launch()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"{engine} not installed: {e}")


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_dead_main_tunnel_falls_back_to_the_spare(relay_url, engine):
    """The main tunnel is gone; the page must reach the spare on the first load, without
    waiting for the relay's stored address to change."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = _launch(p, engine)
        try:
            page = browser.new_page()
            _fake_laptop(page, {"up": False}, FAKE_TARGET)
            _fake_laptop(page, {"up": True}, FAKE_SPARE)
            t0 = time.time()
            page.goto(f"{relay_url}/e/{SPARE_ID}#g=tok123")
            page.wait_for_url(f"{FAKE_SPARE}/e/{SPARE_ID}#g=tok123", timeout=15000)
            assert time.time() - t0 < 10
        finally:
            browser.close()


def test_main_tunnel_is_preferred_when_both_answer(relay_url):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = _launch(p, "chromium")
        try:
            page = browser.new_page()
            _fake_laptop(page, {"up": True}, FAKE_TARGET)
            _fake_laptop(page, {"up": True}, FAKE_SPARE)
            page.goto(f"{relay_url}/e/{SPARE_ID}")
            page.wait_for_url(f"{FAKE_TARGET}/e/{SPARE_ID}*", timeout=15000)
        finally:
            browser.close()


def test_phone_without_abortsignal_timeout_still_gets_through(relay_url):
    """iPhones before iOS 16 have no AbortSignal.timeout. The old page called it and
    stopped on "Opening your photos" for good."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = _launch(p, "webkit")
        try:
            page = browser.new_page()
            page.add_init_script("delete AbortSignal.timeout; AbortSignal.timeout = undefined;")
            _fake_laptop(page, {"up": True}, FAKE_TARGET)
            page.goto(f"{relay_url}/e/{PUBLIC_ID}")
            page.wait_for_url(f"{FAKE_TARGET}/e/{PUBLIC_ID}*", timeout=15000)
        finally:
            browser.close()


def test_wifi_hint_appears_when_the_phone_keeps_failing(relay_url):
    """The relay has the laptop's address but this phone cannot reach it twice in a row
    (a venue Wi-Fi blocking tunnels looks exactly like this): say to try mobile data."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 375, "height": 740})
            _fake_laptop(page, {"up": False})
            page.goto(f"{relay_url}/e/{PUBLIC_ID}")
            page.wait_for_selector("#wifiHint", state="attached", timeout=15000)
            assert page.locator("#wifiHint").is_hidden()  # first failure: no hint yet
            page.wait_for_selector("#wifiHint:not([hidden])", timeout=30000)  # after the reload
            assert "mobile data" in page.inner_text("#wifiHint")
        finally:
            browser.close()
