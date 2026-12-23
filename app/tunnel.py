"""Tunnel manager (docs/15 "One click start" steps 4-5, 8): starts cloudflared's
free quick tunnel pointed at the guest port, parses the trycloudflare.com address
out of its output, health-checks through it, restarts on failure, and registers
the address with the relay (docs/15 "Relay spec") when one is configured.

Quick tunnels need no Cloudflare account -- the relay is what makes the printed
QR stable across tunnel restarts, but it is optional: with no relay configured,
the dashboard just shows the current (changing) trycloudflare.com address
directly, which still works end to end, it just means re-printing the QR after
a restart.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import logging
import platform
import re
import secrets
import socket
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

from .config import BASE_DIR, settings
from .db import SessionLocal, get_setting, set_setting

log = logging.getLogger("snapmatch.tunnel")


def _ssl_context() -> ssl.SSLContext:
    # Some Python.org builds on macOS ship with no trusted CA bundle wired up,
    # which makes every HTTPS request fail with CERTIFICATE_VERIFY_FAILED --
    # found live while testing this module against a real quick tunnel (every
    # *.trycloudflare.com health check failed this way until this was added).
    # Same fix as scripts/fetch_models.py.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()

TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
HEALTH_CHECK_INTERVAL = 10
HEALTH_CHECK_TIMEOUT = 4
FAILURES_BEFORE_RESTART = 3
# cloudflared's own "it may take some time to be reachable" warning on a fresh
# quick tunnel is real -- found live 3 Dec: a brand-new trycloudflare.com
# subdomain can take longer than HEALTH_CHECK_INTERVAL*FAILURES_BEFORE_RESTART
# to actually resolve/route, so without this grace period the manager was
# killing and re-requesting a brand-new tunnel before the first one ever had
# a chance to become reachable -- a self-inflicted restart loop that burned
# through Cloudflare's quick-tunnel rate limit for no reason.
STARTUP_GRACE_SECONDS = 45
# Cloudflare's bot protection on *.workers.dev rejects urllib's default
# User-Agent outright (error 1010) before the request reaches the relay's own
# code -- found live while testing the relay against a real deployment, every
# register call 403'd until this was added.
USER_AGENT = "SnapMatch-relay-client/1.0"


def answers_in_public(url: str) -> bool:
    """Would a phone get through to us at this address yet?

    cloudflared reports itself connected within a second, but Cloudflare took close to four
    minutes to start serving a new address when measured on 23 Dec 2026, and every scan fails
    until then. This asks Cloudflare's own servers, naming our address in the TLS handshake,
    so it does not depend on this computer's name lookups (see TunnelManager._healthy)."""
    host = url.removeprefix("https://")
    try:
        with socket.create_connection(("trycloudflare.com", 443), timeout=HEALTH_CHECK_TIMEOUT) as raw:
            conn = http.client.HTTPConnection(host, timeout=HEALTH_CHECK_TIMEOUT)
            conn.sock = _ssl_context().wrap_socket(raw, server_hostname=host)
            try:
                conn.request("GET", "/healthz", headers={"User-Agent": USER_AGENT})
                return conn.getresponse().status == 200
            finally:
                conn.close()
    except (OSError, http.client.HTTPException):
        return False


_active_manager: "TunnelManager | None" = None


def set_active_manager(manager: "TunnelManager | None") -> None:
    global _active_manager
    _active_manager = manager


def get_active_manager() -> "TunnelManager | None":
    return _active_manager


def cloudflared_path():
    name = "cloudflared.exe" if platform.system() == "Windows" else "cloudflared"
    path = BASE_DIR / "bin" / name
    return path if path.exists() else None


def _install_with_relay() -> tuple[str, str]:
    """POST /api/install once -- the relay only recognises install_id/secret
    pairs it issued itself (install:<id> in its KV), so a locally-invented
    pair always 401s. Found live: every register call failed until this
    handshake was added."""
    req = urllib.request.Request(
        f"{settings.relay_url}/api/install", data=b"", method="POST",
        headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as resp:
        data = json.loads(resp.read())
    return data["install_id"], data["secret"]


def _ensure_relay_credentials(db) -> tuple[str, str]:
    install_id = get_setting(db, "install_id")
    secret = get_setting(db, "relay_secret")
    if install_id and secret:
        return install_id, secret
    if settings.relay_url:
        install_id, secret = _install_with_relay()
    else:
        install_id = install_id or secrets.token_urlsafe(16)
        secret = secret or secrets.token_urlsafe(32)
    set_setting(db, "install_id", install_id)
    set_setting(db, "relay_secret", secret)
    db.commit()
    return install_id, secret


def get_or_create_install_id() -> str:
    with SessionLocal() as db:
        return _ensure_relay_credentials(db)[0]


def get_or_create_relay_secret() -> str:
    with SessionLocal() as db:
        return _ensure_relay_credentials(db)[1]


def sign_body(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class TunnelManager:
    """Call start() once; status/current_url are safe to read from any thread."""

    def __init__(self) -> None:
        self.status = "offline"  # offline | starting | online
        self.current_url: str | None = None
        self.last_error: str | None = None
        self.relay_registered = False  # at least one live event registered this run
        self.relay_last_error: str | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._proc: subprocess.Popen | None = None

    def start(self) -> None:
        if cloudflared_path() is None:
            self.status = "offline"
            self.last_error = "cloudflared not found -- run scripts/fetch_cloudflared.py"
            log.warning(self.last_error)
            return
        self._thread = threading.Thread(target=self._run, name="snapmatch-tunnel", daemon=True)
        self._thread.start()

    def register_events(self) -> bool:
        """Re-register this install's live events with the relay, now.

        Until 2026-12-18 ``_register_with_relay`` ran exactly once, immediately after
        cloudflared printed its URL, and registered only events that were **already**
        ``live`` at that instant. New events are created as ``draft``
        (``db.Event.status``), so an event created or switched to live after start-up was
        never announced to the relay at all: its QR rendered perfectly and pointed at
        ``<relay>/e/<public_id>``, which the relay had never heard of. The only way to fix
        it was to restart the whole app -- and nothing on screen said so.

        Safe to call whenever an event's status changes; it is a no-op without a relay or
        a tunnel URL, and the relay itself only writes when the target actually changed.
        """
        if not settings.relay_url or not self.current_url:
            return False
        self._register_with_relay()
        return self.relay_registered

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc:
            self._proc.terminate()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self.status = "starting"
            self.current_url = None
            try:
                self._start_cloudflared_and_watch()
            except Exception:  # noqa: BLE001
                log.exception("tunnel manager error")
            if self._stop_event.is_set():
                break
            self.status = "offline"
            self._stop_event.wait(5)  # brief pause before retrying a crashed tunnel

    def _start_cloudflared_and_watch(self) -> None:
        cmd = [str(cloudflared_path()), "tunnel",
               "--metrics", f"127.0.0.1:{settings.tunnel_metrics_port}",
               "--url", f"http://127.0.0.1:{settings.guest_port}"]
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        url_found = threading.Event()

        def _read_output() -> None:
            for line in self._proc.stdout:  # type: ignore[union-attr]
                m = TUNNEL_URL_RE.search(line)
                if m and not self.current_url:
                    self.current_url = m.group(0)
                    url_found.set()
                    log.warning("tunnel: new address %s", self.current_url)
                stripped = line.rstrip()
                # cloudflared writes "... INF ..." for its info lines (the old filter looked
                # for "INF |", which never matched, so every banner line flooded the log).
                if stripped and " INF " not in stripped:
                    # cloudflared's own banner/connectivity-table lines are noise;
                    # everything else (its real errors) was being silently
                    # swallowed before this -- found live 3 Dec debugging
                    # restarts that left no trace in the app's own log. Uses
                    # warning (not info) because nothing configures a handler
                    # for INFO -- Python's logging default level is WARNING.
                    log.warning("cloudflared: %s", stripped)
                if self._stop_event.is_set():
                    break

        reader = threading.Thread(target=_read_output, daemon=True)
        reader.start()

        if not url_found.wait(timeout=20):
            self.last_error = "cloudflared did not print a tunnel URL within 20s"
            log.warning(self.last_error)
            self._proc.terminate()
            return

        self._register_with_relay()
        started_at = time.monotonic()
        consecutive_failures = 0
        reachable = False
        while not self._stop_event.is_set():
            returncode = self._proc.poll()
            if returncode is not None:
                self.last_error = f"cloudflared process exited (code {returncode})"
                log.warning(self.last_error)
                return
            if self._healthy():
                # Only ever delays "online". It never restarts the tunnel: a restart means yet
                # another new address and the same wait again.
                reachable = reachable or answers_in_public(self.current_url)
                self.status = "online" if reachable else "starting"
                consecutive_failures = 0
            elif time.monotonic() - started_at < STARTUP_GRACE_SECONDS:
                pass  # still within the window where a fresh subdomain may not resolve yet
            else:
                consecutive_failures += 1
                if consecutive_failures >= FAILURES_BEFORE_RESTART:
                    self.last_error = f"{consecutive_failures} health checks failed"
                    self._proc.terminate()
                    return
            self._stop_event.wait(HEALTH_CHECK_INTERVAL)

    def _healthy(self) -> bool:
        """Asks cloudflared itself, over localhost, whether its tunnel
        connection is up.

        This deliberately does NOT fetch the public *.trycloudflare.com address:
        found live 3 Dec that macOS's resolver often cannot resolve a
        freshly-created quick-tunnel subdomain for minutes (dig succeeds,
        getaddrinfo fails), so a public round trip reported a perfectly working
        tunnel as unhealthy and this manager then SIGTERM'd it and requested a
        new one -- a restart loop that changed the guest URL constantly and
        burned through Cloudflare's quick-tunnel rate limit. cloudflared's own
        /ready is authoritative about the thing we actually care about (is the
        tunnel connected) and needs no DNS or internet round trip.
        """
        if not self.current_url:
            return False
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{settings.tunnel_metrics_port}/ready",
                headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=HEALTH_CHECK_TIMEOUT) as resp:
                if resp.status != 200:
                    return False
                return json.loads(resp.read()).get("readyConnections", 0) > 0
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return False

    def _register_with_relay(self) -> None:
        relay_url = settings.relay_url
        if not relay_url or not self.current_url:
            return
        with SessionLocal() as db:
            from .db import Event
            from sqlalchemy import select
            try:
                install_id, secret = _ensure_relay_credentials(db)
            except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
                self.relay_last_error = f"install handshake failed: {exc}"
                log.warning("relay %s", self.relay_last_error)
                return
            live_events = db.scalars(select(Event).where(Event.status == "live")).all()
            if not live_events:
                # Nothing to register yet is not a failure -- leave whatever status the
                # last attempt with a live event left behind rather than clearing it.
                return
            for event in live_events:
                body = json.dumps({
                    "install_id": install_id, "public_id": event.public_id,
                    "target": self.current_url, "title": event.name, "ts": int(time.time()),
                }).encode()
                sig = sign_body(secret, body)
                try:
                    req = urllib.request.Request(
                        f"{relay_url}/api/register", data=body,
                        headers={"Content-Type": "application/json", "X-Sig": sig, "User-Agent": USER_AGENT})
                    urllib.request.urlopen(req, timeout=10, context=_ssl_context())
                    self.relay_registered = True
                    self.relay_last_error = None
                except (urllib.error.URLError, OSError) as exc:
                    self.relay_last_error = f"registration failed for event {event.public_id}: {exc}"
                    log.warning("relay %s", self.relay_last_error)
