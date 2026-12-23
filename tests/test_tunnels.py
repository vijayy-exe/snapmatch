"""app.tunnels switching rules, with fake tunnels: no cloudflared, no network."""
from __future__ import annotations

import json
import os
import threading
import time

import pytest

from app import publiccheck, tunnels


class FakeProc:
    def __init__(self):
        self.code = None
        self.pid = 999999

    def poll(self):
        return self.code


@pytest.fixture()
def t(monkeypatch, tmp_path):
    monkeypatch.setattr(tunnels.settings, "data_dir", tmp_path)
    counter = {"n": 0}

    def fake_start(self, guest_port):
        counter["n"] += 1
        self.proc = FakeProc()
        self.url = f"https://fake-{self.name}-{counter['n']}.trycloudflare.com"
        self.passes = self.fails = 0
        self.ever_ok = False
        self.started_at = time.time()

    def fake_stop(self):
        self.proc = None
        self.url = None
        self.passes = self.fails = 0

    monkeypatch.setattr(tunnels.Slot, "start", fake_start)
    monkeypatch.setattr(tunnels.Slot, "stop", fake_stop)
    up = {"internet": True, "app": True, "dead": set()}
    monkeypatch.setattr(publiccheck, "internet_up", lambda: up["internet"])
    monkeypatch.setattr(publiccheck, "healthz_public",
                        lambda url: (False, "no answer") if url in up["dead"] else (True, "ok"))
    obj = tunnels.Tunnels(guest_port=1)
    monkeypatch.setattr(obj, "app_answers", lambda: up["app"])
    sent = []
    monkeypatch.setattr(obj.relay, "sync", lambda target, spare, force=False: sent.append((target, spare)))
    obj.up, obj.sent = up, sent
    return obj


def warm(t, n=tunnels.WARM_PASSES):
    for _ in range(n):
        t.step()


def test_main_is_picked_once_warm_and_relay_gets_both(t):
    warm(t)
    assert t.main == "a"
    assert t.spare_name() == "b"
    main_url, spare_url = t.slots["a"].url, t.slots["b"].url
    assert t.sent[-1] == (main_url, spare_url)
    status = json.loads((tunnels.run_dir() / "tunnels.json").read_text())
    assert status["state"] == "online" and status["main_url"] == main_url


def test_nothing_is_sent_to_the_relay_before_an_address_has_worked(t):
    t.up["dead"] = {"https://fake-a-1.trycloudflare.com", "https://fake-b-2.trycloudflare.com"}
    warm(t, 5)
    assert t.main is None
    assert t.sent == []


def test_switches_to_the_spare_after_three_failures(t):
    warm(t)
    old_main = t.slots["a"].url
    spare = t.slots["b"].url
    t.last_switch = 0
    t.up["dead"].add(old_main)
    t.step()
    t.step()
    assert t.main == "a"  # two failures: not yet
    t.step()
    assert t.main == "b"
    assert t.sent[-1][0] == spare
    assert t.slots["a"].url is None  # failed one stopped, gets a new address shortly
    assert t.switches[-1]["from"] == "a"


def test_no_switch_when_the_internet_is_down(t):
    warm(t)
    t.up["internet"] = False
    t.up["dead"].add(t.slots["a"].url)
    for _ in range(5):
        t.step()
    assert t.main == "a"
    assert json.loads((tunnels.run_dir() / "tunnels.json").read_text())["state"] == "internet_down"


def test_no_switch_when_the_app_is_down(t):
    warm(t)
    t.up["app"] = False
    for _ in range(5):
        t.step()
    assert t.main == "a"
    assert json.loads((tunnels.run_dir() / "tunnels.json").read_text())["state"] == "app_down"


def test_no_rapid_switching_back_and_forth(t, monkeypatch):
    warm(t)
    t.up["dead"].add(t.slots["a"].url)
    for _ in range(3):
        t.step()
    assert t.main == "b"
    first_switch = t.last_switch
    # The new spare (a, fresh address) warms up, then b starts failing straight away.
    t.slots["a"].next_start = 0
    warm(t)
    assert t.spare_name() == "a"
    t.up["dead"].add(t.slots["b"].url)
    for _ in range(3):
        t.step()
    assert t.main == "b", "switched again within MIN_SWITCH_GAP"
    t.last_switch = first_switch - tunnels.MIN_SWITCH_GAP
    t.step()
    assert t.main == "a"


def test_a_dead_cloudflared_is_restarted_with_a_delay(t):
    warm(t)
    t.slots["b"].proc.code = 1
    t.step()
    assert t.slots["b"].proc is None
    assert t.slots["b"].next_start > time.time() + 20


def test_relay_sync_writes_only_on_change(monkeypatch, tmp_path):
    monkeypatch.setattr(tunnels.settings, "relay_url", "https://relay.example")
    r = tunnels.Relay()
    monkeypatch.setattr(r, "credentials", lambda: ("inst", "sec"))
    monkeypatch.setattr(r, "live_events", lambda: [("pub1", "Wedding")])
    calls = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok": true, "changed": true}'

    monkeypatch.setattr(tunnels.urllib.request, "urlopen", lambda req, **k: calls.append(req) or Resp())
    r.sync("https://m.trycloudflare.com", "https://s.trycloudflare.com")
    r.sync("https://m.trycloudflare.com", "https://s.trycloudflare.com")
    assert len(calls) == 1
    body = json.loads(calls[0].data)
    assert body["spare"] == "https://s.trycloudflare.com"
    assert "sec" not in calls[0].data.decode()  # secret signs, never travels
    r.sync("https://m.trycloudflare.com", None)
    assert len(calls) == 2


def test_external_view_reports_stale_status_as_offline(monkeypatch, tmp_path):
    monkeypatch.setattr(tunnels.settings, "data_dir", tmp_path)
    view = tunnels.ExternalTunnelView()
    assert view.status == "offline"
    (tunnels.run_dir() / "tunnels.json").write_text(json.dumps(
        {"state": "online", "updated": time.time(), "last_public_ok": time.time(),
         "main_url": "https://x.trycloudflare.com", "relay_last_ok": 1}))
    assert view.status == "online" and view.current_url == "https://x.trycloudflare.com"
    (tunnels.run_dir() / "tunnels.json").write_text(json.dumps(
        {"state": "online", "updated": time.time() - 120, "main_url": "https://x.trycloudflare.com"}))
    assert view.status == "offline"
    assert "not reported" in view.last_error
    view.register_events()
    assert (tunnels.run_dir() / "tunnels.kick").exists()


def test_leftover_cloudflared_on_our_ports_is_stopped(monkeypatch, tmp_path):
    """A fake 'cloudflared' process with our exact command line is stopped; others are not."""
    import subprocess
    import sys
    monkeypatch.setattr(tunnels.settings, "data_dir", tmp_path)
    monkeypatch.setattr(tunnels.settings, "tunnel_metrics_port", 29871)
    fake = tmp_path / "cloudflared"
    fake.write_text("#!/bin/sh\nsleep 60\n")
    fake.chmod(0o755)
    ours = subprocess.Popen([str(fake), "tunnel", "--no-autoupdate", "--metrics", "127.0.0.1:29871", "--url", "x"])
    other = subprocess.Popen([str(fake), "tunnel", "--no-autoupdate", "--metrics", "127.0.0.1:29999", "--url", "x"])
    try:
        time.sleep(0.3)
        t = tunnels.Tunnels(guest_port=1)
        assert t.stop_leftovers() == 1
        assert ours.wait(5) is not None
        assert other.poll() is None
    finally:
        for p in (ours, other):
            if p.poll() is None:
                p.kill()


def test_external_view_is_not_green_on_an_old_public_check(monkeypatch, tmp_path):
    monkeypatch.setattr(tunnels.settings, "data_dir", tmp_path)
    view = tunnels.ExternalTunnelView()
    (tunnels.run_dir() / "tunnels.json").write_text(json.dumps(
        {"state": "online", "updated": time.time(), "last_public_ok": time.time() - 300,
         "main_url": "https://x.trycloudflare.com", "words": "Guests can reach this laptop."}))
    assert view.status == "offline"
    assert "300 s ago" in view.words or "s ago" in view.words


def test_dashboard_says_ready_to_scan_only_when_fresh(monkeypatch, tmp_path, admin_client):
    from app import tunnel as tunnel_mod
    import importlib
    admin_mod = importlib.import_module("app.admin.app")
    monkeypatch.setattr(tunnels.settings, "data_dir", tmp_path)
    view = tunnels.ExternalTunnelView()
    monkeypatch.setattr(tunnel_mod, "_active_manager", view)
    from app.db import SessionLocal
    (tunnels.run_dir() / "tunnels.json").write_text(json.dumps(
        {"state": "online", "updated": time.time(), "last_public_ok": time.time(),
         "main_url": "https://x.trycloudflare.com", "words": "Guests can reach this laptop."}))
    with SessionLocal() as db:
        assert admin_mod.link_health(db)["label"] == "Ready to scan"
    (tunnels.run_dir() / "tunnels.json").write_text(json.dumps(
        {"state": "internet_down", "updated": time.time(), "words": "The internet is down on this laptop."}))
    with SessionLocal() as db:
        h = admin_mod.link_health(db)
    assert h["label"] == "Not ready" and "internet is down" in h["help"]


def test_relay_reads_do_not_leak_open_files(db):
    """24 Dec 2026, live: "with sqlite3.connect()" never closed the file, and after 7
    minutes the tunnels process hit "Too many open files" and stopped checking."""
    from app.tunnels import Relay
    from .conftest import make_event

    make_event(db, status="live")
    relay = Relay()
    relay.live_events()
    before = len(os.listdir("/dev/fd"))
    for _ in range(300):
        relay.live_events()
        relay.credentials()
    assert len(os.listdir("/dev/fd")) <= before + 2


def test_tunnels_loop_exits_when_stuck(monkeypatch):
    from app import tunnels as T
    t = T.Tunnels.__new__(T.Tunnels)
    t.stopping = threading.Event()
    t.slots = {}
    monkeypatch.setattr(T, "CHECK_INTERVAL", 0)
    monkeypatch.setattr(t, "stop_leftovers", lambda: None, raising=False)
    monkeypatch.setattr(T, "cloudflared_path", lambda: "/bin/true")

    def boom():
        raise OSError(24, "Too many open files")
    monkeypatch.setattr(t, "step", boom, raising=False)
    with pytest.raises(SystemExit):
        t.run()
