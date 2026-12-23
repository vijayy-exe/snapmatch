"""Two quick tunnels in their own process, so restarting the app keeps the public address.

    python -m app.tunnels        (launchd runs it through app.supervise, job "tunnels")

Added 24 Dec 2026 (wedding brief, step 2). Before, the app started cloudflared itself, so
every app restart made a new trycloudflare.com address, and Cloudflare took between 2 and
4 minutes to start serving a new address. Phones failed for all of that time.

What it does, every CHECK_INTERVAL seconds:
- keeps two cloudflared quick tunnels (slots a and b) pointed at the guest port;
- checks each through public DNS and Cloudflare's servers (app.publiccheck), and the app
  itself on 127.0.0.1;
- tells the relay the main address and, once it has passed WARM_PASSES checks in a row,
  the spare. The relay page tries both, so a dead main tunnel costs a guest seconds;
- switches to the spare after FAIL_BEFORE_SWITCH failures of the main one in a row, never
  more often than every MIN_SWITCH_GAP seconds, and never when the internet itself is
  down or the app is down (both tunnels would fail alike: switching would not help);
- writes <data_dir>/run/tunnels.json for the dashboard, the status command and the app.

The relay is written only when the main or spare address changes (KV free plan: 1,000
writes a day). It reads the database read only: the app stays the only writer.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import json
import logging
import os
import signal
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import publiccheck
from .config import settings
from .tunnel import TUNNEL_URL_RE, USER_AGENT, _ssl_context, cloudflared_path, sign_body

log = logging.getLogger("snapmatch.tunnels")

MAX_ERRORS_IN_A_ROW = 12
CHECK_INTERVAL = float(os.environ.get("SNAP_TUNNEL_CHECK_INTERVAL", "5"))
WARM_PASSES = 3            # checks in a row before an address is offered to phones
FAIL_BEFORE_SWITCH = 3     # main failures in a row before switching (15 s at 5 s)
MIN_SWITCH_GAP = 60.0      # no switching back and forth
REASSERT_SECONDS = 600     # re-send the same addresses now and then (no KV write)
URL_WAIT_SECONDS = 30
NEVER_READY_SECONDS = 600  # a new tunnel that never answered in public is replaced
RESTART_BACKOFF = (30, 60, 120, 300)  # new quick tunnels are rate limited by Cloudflare
STATUS_NAME = "tunnels.json"
KICK_NAME = "tunnels.kick"


def run_dir() -> Path:
    d = settings.data_dir / "run"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_status() -> dict | None:
    try:
        return json.loads((run_dir() / STATUS_NAME).read_text())
    except (OSError, ValueError):
        return None


def kick() -> None:
    """Ask the tunnels process to register live events now (an event just went live)."""
    (run_dir() / KICK_NAME).write_text(str(time.time()))


class Slot:
    def __init__(self, name: str, metrics_port: int) -> None:
        self.name = name
        self.metrics_port = metrics_port
        self.proc: subprocess.Popen | None = None
        self.url: str | None = None
        self.started_at = 0.0
        self.passes = 0          # public checks passed in a row
        self.fails = 0           # public checks failed in a row
        self.ever_ok = False
        self.last_ok = 0.0
        self.last_reason = "not started"
        self.restarts = 0
        self.next_start = 0.0

    # -- process ------------------------------------------------------------------------
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, guest_port: int) -> None:
        cmd = [str(cloudflared_path()), "tunnel", "--no-autoupdate",
               "--metrics", f"127.0.0.1:{self.metrics_port}",
               "--url", f"http://127.0.0.1:{guest_port}"]
        self.url = None
        self.passes = self.fails = 0
        self.ever_ok = False
        self.started_at = time.time()
        self.last_reason = "starting"
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     bufsize=1, start_new_session=True)
        found = threading.Event()

        def read() -> None:
            for line in self.proc.stdout:  # type: ignore[union-attr]
                m = TUNNEL_URL_RE.search(line)
                if m and not self.url:
                    self.url = m.group(0)
                    found.set()
                    log.info("tunnel %s: new address %s", self.name, self.url)
                if " ERR " in line or " WRN " in line or "error" in line.lower():
                    log.warning("cloudflared %s: %s", self.name, line.rstrip())
        threading.Thread(target=read, name=f"cloudflared-{self.name}", daemon=True).start()
        if not found.wait(URL_WAIT_SECONDS):
            self.last_reason = f"cloudflared gave no address in {URL_WAIT_SECONDS} s"
            log.warning("tunnel %s: %s", self.name, self.last_reason)
            self.stop()
            self.schedule_restart()

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.proc = None
        self.url = None
        self.passes = self.fails = 0

    def schedule_restart(self) -> None:
        delay = RESTART_BACKOFF[min(self.restarts, len(RESTART_BACKOFF) - 1)]
        self.restarts += 1
        self.next_start = time.time() + delay
        self.last_reason = f"new address in {delay} s"

    def connected(self) -> bool:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{self.metrics_port}/ready",
                                         headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.loads(r.read()).get("readyConnections", 0) > 0
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def record(self, ok: bool, reason: str) -> None:
        self.last_reason = reason
        if ok:
            self.passes += 1
            self.fails = 0
            self.ever_ok = True
            self.last_ok = time.time()
            self.restarts = 0
        else:
            self.fails += 1
            self.passes = 0

    @property
    def warm(self) -> bool:
        return bool(self.url) and self.passes >= WARM_PASSES

    def to_dict(self) -> dict:
        return {"name": self.name, "url": self.url, "alive": self.alive(), "passes": self.passes,
                "fails": self.fails, "last_ok": self.last_ok or None, "reason": self.last_reason,
                "started_at": self.started_at or None, "pid": self.proc.pid if self.alive() else None}


class Relay:
    """Tells the relay where the laptop is. Writes there only when something changed."""

    def __init__(self) -> None:
        self.sent: dict[str, tuple[str, str, str]] = {}
        self.sent_at: dict[str, float] = {}
        self.last_error: str | None = None
        self.last_ok: float | None = None

    @staticmethod
    @contextmanager
    def _db() -> Iterator[sqlite3.Connection]:
        # A plain "with sqlite3.connect()" only ends the transaction, it does not close the
        # file: the live tunnels process ran out of open files after 7 minutes (24 Dec 2026)
        # and stopped checking. Close every time.
        path = settings.database_url.removeprefix("sqlite:///")
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            yield conn
        finally:
            conn.close()

    def live_events(self) -> list[tuple[str, str]]:
        with self._db() as conn:
            return conn.execute("select public_id, name from events where status = 'live'").fetchall()

    def credentials(self) -> tuple[str, str] | None:
        with self._db() as conn:
            rows = dict(conn.execute("select key, value from settings where key in ('install_id', 'relay_secret')"))
        if rows.get("install_id") and rows.get("relay_secret"):
            return rows["install_id"], rows["relay_secret"]
        return None

    def sync(self, target: str | None, spare: str | None, force: bool = False) -> None:
        if not settings.relay_url or not target:
            return
        try:
            creds = self.credentials()
            events = self.live_events()
        except sqlite3.Error as e:
            self.last_error = f"could not read the database ({e})"
            return
        if not creds:
            self.last_error = "no relay credentials yet: start the app once with the relay set"
            return
        install_id, secret = creds
        now = time.time()
        for public_id, title in events:
            want = (target, spare or "", title)
            if not force and self.sent.get(public_id) == want and now - self.sent_at.get(public_id, 0) < REASSERT_SECONDS:
                continue
            body = json.dumps({"install_id": install_id, "public_id": public_id, "target": target,
                               "spare": spare or "", "title": title, "ts": int(now)}).encode()
            req = urllib.request.Request(
                f"{settings.relay_url}/api/register", data=body,
                headers={"Content-Type": "application/json", "X-Sig": sign_body(secret, body),
                         "User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=10, context=_ssl_context()) as r:
                    changed = json.loads(r.read()).get("changed")
                self.sent[public_id] = want
                self.sent_at[public_id] = now
                self.last_ok = now
                self.last_error = None
                if changed:
                    log.info("relay: event %s now main %s spare %s", public_id[:4] + "...", target, spare or "-")
            except (urllib.error.URLError, OSError, ValueError) as e:
                # The secret is never in this message: only the error's own text.
                self.last_error = f"relay update failed ({type(e).__name__}: {getattr(e, 'code', '') or e})"
                log.warning(self.last_error)


class Tunnels:
    def __init__(self, guest_port: int | None = None) -> None:
        self.guest_port = guest_port or settings.guest_port
        base = settings.tunnel_metrics_port
        self.slots = {"a": Slot("a", base), "b": Slot("b", base + 1)}
        self.main: str | None = None
        self.last_switch = 0.0
        self.switches: list[dict] = []
        self.relay = Relay()
        self.stopping = threading.Event()
        self.internet = True
        self.app_ok = True
        self.checks = 0
        self.last_check = 0.0

    def spare_name(self) -> str | None:
        if not self.main:
            return None
        other = "b" if self.main == "a" else "a"
        return other if self.slots[other].warm else None

    def app_answers(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.guest_port}/healthz", timeout=4) as r:
                return r.status == 200
        except (urllib.error.URLError, OSError):
            return False

    def step(self) -> None:
        now = time.time()
        for slot in self.slots.values():
            if slot.proc is not None and slot.proc.poll() is not None:
                log.warning("cloudflared %s exited (code %s)", slot.name, slot.proc.poll())
                slot.proc = None
                slot.url = None
                slot.passes = slot.fails = 0
                slot.schedule_restart()
            if not slot.alive() and now >= slot.next_start:
                slot.start(self.guest_port)
        self.app_ok = self.app_answers()
        self.internet = publiccheck.internet_up()
        for slot in self.slots.values():
            if not slot.url or not slot.alive():
                continue
            if not self.internet:
                slot.last_reason = "internet down"
                continue
            if not self.app_ok:
                slot.last_reason = "app not answering"
                continue
            ok, reason = publiccheck.healthz_public(slot.url)
            slot.record(ok, reason)
        self.checks += 1
        self.last_check = now
        self.decide(now)
        spare = self.spare_name()
        forced = (run_dir() / KICK_NAME).exists()
        if forced:
            (run_dir() / KICK_NAME).unlink(missing_ok=True)
        if self.main and self.slots[self.main].url and self.slots[self.main].ever_ok:
            # Never hand phones an address that has not worked yet.
            self.relay.sync(self.slots[self.main].url, self.slots[spare].url if spare else None, force=forced)
        self.write_status()

    def decide(self, now: float) -> None:
        if self.main is None:
            ready = [s for s in self.slots.values() if s.warm]
            if ready:
                self.main = ready[0].name
                log.info("tunnel %s is the main address", self.main)
            return
        main = self.slots[self.main]
        if not self.internet or not self.app_ok:
            return  # both tunnels would fail alike: switching would not help
        serving = main.alive() and bool(main.url) and main.ever_ok
        if not serving or main.fails >= FAIL_BEFORE_SWITCH:
            spare = self.spare_name()
            # The gap stops flapping between two working addresses. It does not apply when
            # the main one is not serving at all.
            if spare and (not serving or now - self.last_switch >= MIN_SWITCH_GAP):
                log.warning("main tunnel %s failed %s checks in a row (%s): switching to %s",
                            main.name, main.fails, main.last_reason, spare)
                self.switches.append({"time": now, "from": main.name, "to": spare, "reason": main.last_reason})
                self.switches = self.switches[-20:]
                self.main = spare
                self.last_switch = now
                if main.alive():
                    main.stop()
                    main.schedule_restart()
                    main.next_start = now + 5  # the failed one gets a fresh address straight away
            return
        # A spare that never worked after its grace period: get it a new address.
        for slot in self.slots.values():
            if slot.name != self.main and slot.alive() and not slot.ever_ok and \
                    now - slot.started_at > NEVER_READY_SECONDS:
                log.warning("tunnel %s never answered in public: replacing it", slot.name)
                slot.stop()
                slot.schedule_restart()

    def summary(self) -> tuple[str, str]:
        """(state, plain words) for the dashboard."""
        if not self.internet:
            return "internet_down", "The internet is down on this laptop. Guests on mobile data cannot reach it."
        if not self.app_ok:
            return "app_down", "SnapMatch itself is not answering. It restarts on its own; wait a minute."
        if not self.main:
            return "starting", "Getting an internet address. A new one can take a few minutes to work."
        main = self.slots[self.main]
        if main.passes >= 1:
            spare = self.spare_name()
            return "online", "Guests can reach this laptop." + ("" if spare else " The spare address is still starting.")
        return "trouble", f"The internet address is not answering ({main.last_reason})."

    def write_status(self) -> None:
        state, words = self.summary()
        spare = self.spare_name()
        data = {
            "state": state, "words": words, "updated": time.time(), "checks": self.checks,
            "main": self.main, "spare": spare,
            "main_url": self.slots[self.main].url if self.main else None,
            "spare_url": self.slots[spare].url if spare else None,
            "last_public_ok": self.slots[self.main].last_ok if self.main else None,
            "internet": self.internet, "app_ok": self.app_ok,
            "relay_configured": bool(settings.relay_url), "relay_last_ok": self.relay.last_ok,
            "relay_last_error": self.relay.last_error,
            "slots": {k: s.to_dict() for k, s in self.slots.items()},
            "switches": self.switches, "pid": os.getpid(),
        }
        path = run_dir() / STATUS_NAME
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)

    def stop_leftovers(self) -> int:
        """cloudflared from a tunnels process that was killed outright keeps running (its own
        session) and holds its metrics port. Stop only ours: matched by our exact ports."""
        stopped = 0
        for slot in self.slots.values():
            pattern = f"cloudflared tunnel --no-autoupdate --metrics 127.0.0.1:{slot.metrics_port} "
            try:
                out = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, timeout=5).stdout
            except (OSError, subprocess.TimeoutExpired):
                continue
            for pid in (int(x) for x in out.split() if x.strip().isdigit()):
                if pid == os.getpid():
                    continue
                log.warning("stopping leftover cloudflared pid %s on port %s", pid, slot.metrics_port)
                try:
                    os.kill(pid, signal.SIGTERM)
                    stopped += 1
                except ProcessLookupError:
                    pass
        if stopped:
            time.sleep(2)
        return stopped

    def run(self) -> None:
        self.stop_leftovers()
        if cloudflared_path() is None:
            raise SystemExit("cloudflared not found -- run scripts/fetch_cloudflared.py")
        config = Path.home() / ".cloudflared" / "config.yaml"
        if config.exists():
            log.warning("%s exists: quick tunnels do not start while it is there", config)
        errors_in_a_row = 0
        try:
            while not self.stopping.is_set():
                try:
                    self.step()
                    errors_in_a_row = 0
                except Exception:  # noqa: BLE001
                    errors_in_a_row += 1
                    log.exception("tunnels loop error (%d in a row)", errors_in_a_row)
                    if errors_in_a_row >= MAX_ERRORS_IN_A_ROW:
                        # Stuck (24 Dec 2026: out of open files): exit so the supervisor
                        # starts a clean process, rather than run on blind.
                        log.error("tunnels loop keeps failing: exiting so the supervisor restarts it")
                        raise SystemExit(1)
                self.stopping.wait(CHECK_INTERVAL)
        finally:
            for slot in self.slots.values():
                slot.stop()
            data = read_status() or {}
            data.update(state="stopped", words="The tunnels are stopped.", updated=time.time())
            (run_dir() / STATUS_NAME).write_text(json.dumps(data))


class ExternalTunnelView:
    """What the app sees when the tunnels run in their own process: the same few
    attributes as tunnel.TunnelManager, read from tunnels.json."""

    FRESH_SECONDS = 30

    def _data(self) -> dict:
        data = read_status() or {}
        if data and time.time() - data.get("updated", 0) > self.FRESH_SECONDS:
            data = dict(data, state="stale", words="The tunnel checker has not reported for a while. "
                        "Run scripts/live/status.sh.")
        return data

    @property
    def status(self) -> str:
        d = self._data()
        state = d.get("state")
        if state == "online" and time.time() - (d.get("last_public_ok") or 0) > self.FRESH_SECONDS:
            return "offline"  # never stay green on an old result
        return {"online": "online", "starting": "starting"}.get(state, "offline")

    @property
    def current_url(self) -> str | None:
        return self._data().get("main_url")

    @property
    def last_error(self) -> str | None:
        d = self._data()
        return None if d.get("state") == "online" else d.get("words", "The tunnels are not running.")

    @property
    def words(self) -> str:
        d = self._data()
        if not d:
            return "The tunnels are not running. Run scripts/live/start.sh."
        last = d.get("last_public_ok")
        if d.get("state") == "online" and last and time.time() - last > self.FRESH_SECONDS:
            return f"The last check that reached this laptop was {int(time.time() - last)} s ago."
        return d.get("words", "")

    @property
    def relay_registered(self) -> bool:
        return bool(self._data().get("relay_last_ok"))

    @property
    def relay_last_error(self) -> str | None:
        return self._data().get("relay_last_error")

    def register_events(self) -> bool:
        kick()
        return self.relay_registered

    def stop(self) -> None:
        pass


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    t = Tunnels()

    def _term(signum, frame):  # noqa: ANN001, ARG001
        t.stopping.set()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGINT, _term)
    t.run()


if __name__ == "__main__":
    main()
