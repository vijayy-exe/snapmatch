"""T8: tunnel manager helpers (URL parsing, signing) and network-mode/Wi-Fi QR
helpers. The real subprocess+health-check loop is exercised live separately
(docs/16 B9/B8-adjacent, not unit-testable without spawning cloudflared), so
these focus on the pure logic: regex parsing, HMAC signing, Wi-Fi QR payload
format, LAN link construction, and db-backed settings persistence.
"""
from __future__ import annotations

import urllib.error

from app import network, tunnel
from app.config import settings

from .conftest import make_event, make_organiser


def test_tunnel_url_regex_matches_real_cloudflared_output():
    sample = (
        "2026-12-01T00:00:00Z INF +--------------------------------------------------------------------------------------------+\n"
        "2026-12-01T00:00:00Z INF |  Your quick Tunnel has been created! Visit it at (it may take some time to be reachable):  |\n"
        "2026-12-01T00:00:00Z INF |  https://some-random-words-here.trycloudflare.com                                          |\n"
        "2026-12-01T00:00:00Z INF +--------------------------------------------------------------------------------------------+\n"
    )
    m = tunnel.TUNNEL_URL_RE.search(sample)
    assert m and m.group(0) == "https://some-random-words-here.trycloudflare.com"


def test_tunnel_url_regex_rejects_non_trycloudflare_hosts():
    assert tunnel.TUNNEL_URL_RE.search("https://evil.example.com") is None
    assert tunnel.TUNNEL_URL_RE.search("https://trycloudflare.com.evil.com") is None


def test_sign_body_is_deterministic_and_secret_dependent():
    body = b'{"public_id":"abc","target":"https://x.trycloudflare.com"}'
    sig1 = tunnel.sign_body("secret-a", body)
    sig2 = tunnel.sign_body("secret-a", body)
    sig3 = tunnel.sign_body("secret-b", body)
    assert sig1 == sig2
    assert sig1 != sig3


def test_install_id_and_relay_secret_are_created_once_and_persist(db):
    make_organiser(db)
    first_id = tunnel.get_or_create_install_id()
    second_id = tunnel.get_or_create_install_id()
    assert first_id == second_id

    first_secret = tunnel.get_or_create_relay_secret()
    second_secret = tunnel.get_or_create_relay_secret()
    assert first_secret == second_secret
    assert first_secret != first_id


def test_network_mode_defaults_to_internet_and_persists(db):
    make_organiser(db)
    assert network.get_network_mode(db) == "internet"
    network.set_network_mode(db, "lan")
    db.commit()
    assert network.get_network_mode(db) == "lan"


def test_network_mode_rejects_invalid_value(db):
    make_organiser(db)
    import pytest
    with pytest.raises(ValueError):
        network.set_network_mode(db, "carrier-pigeon")


def test_wifi_credentials_round_trip(db):
    make_organiser(db)
    network.set_wifi_credentials(db, "VenueWiFi", "s3cret!")
    db.commit()
    ssid, password = network.get_wifi_credentials(db)
    assert ssid == "VenueWiFi"
    assert password == "s3cret!"


def test_wifi_qr_payload_format_and_escaping():
    payload = network.wifi_qr_payload("My Wifi", "pa;ss,word")
    assert payload.startswith("WIFI:T:WPA;S:")
    assert "pa\\;ss\\,word" in payload
    assert payload.endswith(";;")


def test_lan_ip_returns_a_plausible_address():
    ip = network.lan_ip()
    # Can be None in a sandboxed CI network namespace; if present it must look
    # like an IPv4 address, not e.g. a hostname or an error string.
    if ip is not None:
        parts = ip.split(".")
        assert len(parts) == 4
        assert all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)


def test_lan_guest_url_uses_configured_guest_port(db, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "guest_port", 9999)
    url = network.lan_guest_url("abc123")
    if url is not None:  # None only if lan_ip() itself returned None
        assert url.endswith(":9999/e/abc123")


def test_guest_link_prefers_relay_when_configured(db, monkeypatch):
    from app import links
    from app.config import settings
    make_organiser(db)
    event = make_event(db)
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    url = links.guest_link(event.public_id, db)
    assert url == f"https://my-relay.workers.dev/e/{event.public_id}"


def test_guest_link_uses_lan_url_in_lan_mode_even_with_relay_configured(db, monkeypatch):
    from app import links
    from app.config import settings
    make_organiser(db)
    event = make_event(db)
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    network.set_network_mode(db, "lan")
    db.commit()
    url = links.guest_link(event.public_id, db)
    assert "workers.dev" not in url
    assert f"/e/{event.public_id}" in url


def test_gallery_link_goes_through_relay_with_public_id_in_internet_mode(db, monkeypatch):
    from app import links
    from app.config import settings
    make_organiser(db)
    event = make_event(db)
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    url = links.gallery_link("tok123", event.public_id, db)
    assert url == f"https://my-relay.workers.dev/e/{event.public_id}#g=tok123"


def test_gallery_link_falls_back_to_direct_g_path_without_relay(db):
    from app import links
    make_organiser(db)
    event = make_event(db)
    url = links.gallery_link("tok123", event.public_id, db)
    assert url.endswith("/g#g=tok123")


# -- O10 system health: relay registration status (app/tunnel.py TunnelManager) --
# These call _register_with_relay() directly rather than running the real thread
# loop (see this file's module docstring on why the subprocess path isn't
# unit-tested), mocking only the one network call it makes.

def test_register_with_relay_sets_registered_and_clears_last_error(db, monkeypatch):
    make_organiser(db)
    make_event(db, status="live")
    # Seed credentials with relay_url still unset, so _ensure_relay_credentials finds
    # them already stored and skips its own network handshake -- leaving only the
    # /api/register call below for the mocked urlopen to handle.
    tunnel.get_or_create_install_id()
    tunnel.get_or_create_relay_secret()
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    manager = tunnel.TunnelManager()
    manager.current_url = "https://abc.trycloudflare.com"
    manager.relay_last_error = "stale error from a previous attempt"
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: None)

    manager._register_with_relay()

    assert manager.relay_registered is True
    assert manager.relay_last_error is None


def test_register_with_relay_records_last_error_on_network_failure(db, monkeypatch):
    make_organiser(db)
    event = make_event(db, status="live")
    tunnel.get_or_create_install_id()
    tunnel.get_or_create_relay_secret()
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    manager = tunnel.TunnelManager()
    manager.current_url = "https://abc.trycloudflare.com"

    def _raise(*a, **k):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", _raise)
    manager._register_with_relay()

    assert manager.relay_registered is False
    assert event.public_id in manager.relay_last_error
    assert "connection refused" in manager.relay_last_error


def test_register_with_relay_does_nothing_without_a_live_event(db, monkeypatch):
    make_organiser(db)
    make_event(db, status="draft")  # not live -- nothing to register
    tunnel.get_or_create_install_id()
    tunnel.get_or_create_relay_secret()
    monkeypatch.setattr(settings, "relay_url", "https://my-relay.workers.dev")
    manager = tunnel.TunnelManager()
    manager.current_url = "https://abc.trycloudflare.com"

    manager._register_with_relay()

    assert manager.relay_registered is False
    assert manager.relay_last_error is None


def test_register_with_relay_is_a_noop_with_no_relay_configured(db):
    make_organiser(db)
    make_event(db, status="live")
    manager = tunnel.TunnelManager()
    manager.current_url = "https://abc.trycloudflare.com"

    manager._register_with_relay()  # settings.relay_url is "" by default in tests

    assert manager.relay_registered is False
    assert manager.relay_last_error is None


# -- "Online" has to mean that a phone gets through --

def _watch(monkeypatch, answers):
    """Run the manager's watch loop against a fake cloudflared; returns the status after each check."""
    seen = []
    manager = tunnel.TunnelManager()

    class Proc:
        stdout = iter(["INF |  https://abc-def.trycloudflare.com  |\n"])
        terminated = False

        def poll(self):
            return None

        def terminate(self):
            self.terminated = True

    proc = Proc()
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(tunnel, "cloudflared_path", lambda: "cloudflared")
    monkeypatch.setattr(manager, "_register_with_relay", lambda: None)
    monkeypatch.setattr(manager, "_healthy", lambda: True)
    left = iter(answers)
    monkeypatch.setattr(tunnel, "answers_in_public", lambda url: next(left))

    def wait(_seconds):
        seen.append(manager.status)
        if len(seen) == len(answers) + 1:
            manager._stop_event.set()
    monkeypatch.setattr(manager._stop_event, "wait", wait)
    manager._start_cloudflared_and_watch()
    return seen, proc


def test_not_online_until_the_public_address_answers(monkeypatch):
    seen, proc = _watch(monkeypatch, [False, False, True])
    # Asked no further once it has answered, and never restarted for being slow.
    assert seen == ["starting", "starting", "online", "online"]
    assert not proc.terminated


def test_answers_in_public_is_false_without_a_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("no network")
    monkeypatch.setattr(tunnel.socket, "create_connection", refuse)
    assert tunnel.answers_in_public("https://abc.trycloudflare.com") is False
