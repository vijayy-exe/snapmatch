"""The laptop's side of the always-on edge (docs/20-edge.md).

Outbound HTTPS only. For every live event: claim it on the edge, keep its public details
there, take selfie jobs, match them here with dlib, and send back the result and the
matched photos (thumbnail, then 1600 px). Runs as a thread in the app process, because only
the main process writes SQLite (CLAUDE.md rule 6).

Selfie frames are read into memory, matched and dropped: never written to disk here
(CLAUDE.md rule 3). Logs never contain tokens, frames, vectors or emails.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from sqlalchemy import select

from . import matching, pool, storage
from .config import settings
from .db import (EdgeEvent, EdgeGuestSync, EdgeJob, EdgeOutbox, EdgeUpload, Event, Guest, GuestVector, Photo,
                 SessionLocal, utcnow)
from .faces import from_bytes, to_bytes

log = logging.getLogger("snapmatch.edge")

POLL_IDLE_SECONDS = 5.0       # no doorbell (WebSocket blocked): poll the edge this often
DOORBELL_IDLE_SECONDS = 60.0  # doorbell up: one safety poll a minute
RECONCILE_SECONDS = 20.0
STATUS_SECONDS = 60.0
FREE_REQUESTS_PER_DAY = 100_000
PHOTO_FACTOR = 5.2  # all DO requests / requests the event counts itself: load run 3, 24 Dec (19,615 / ~3,756)
INFO_EVERY_SECONDS = 600.0
UPLOADS_PER_ROUND = 6
OUTBOX_MAX_TRIES = 50
BACKOFF_MAX_SECONDS = 15.0


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sha256hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


class InstallKey:
    """This laptop's Ed25519 key. The edge only ever learns the public half."""

    def __init__(self, path: Path) -> None:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        if path.exists():
            raw = base64.b64decode(path.read_text().strip())
            self._key = Ed25519PrivateKey.from_private_bytes(raw)
        else:
            self._key = Ed25519PrivateKey.generate()
            raw = self._key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                          serialization.NoEncryption())
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(base64.b64encode(raw).decode())
        pub = self._key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.public_b64 = b64url(pub)
        self.install_id = b64url(hashlib.sha256(pub).digest())[:22]

    def sign(self, message: bytes) -> str:
        return b64url(self._key.sign(message))


class EdgeError(Exception):
    def __init__(self, status: int, error: str, body: dict | None = None) -> None:
        super().__init__(f"{status} {error}")
        self.status = status
        self.error = error
        self.body = body or {}


class EdgeClient:
    def __init__(self, base_url: str, key: InstallKey, timeout: float = 30.0) -> None:
        self.base = base_url.rstrip("/")
        self.key = key
        self.timeout = timeout

    def signed_headers(self, method: str, path: str, payload: bytes = b"") -> dict:
        ts = str(int(time.time() * 1000))
        nonce = b64url(secrets.token_bytes(12))
        message = "\n".join([method, path, ts, nonce, sha256hex(payload)]).encode()
        return {"X-Snap-Install": self.key.install_id, "X-Snap-Ts": ts, "X-Snap-Nonce": nonce,
                "X-Snap-Sig": self.key.sign(message)}

    def doorbell(self, public_id: str):
        """A WebSocket on which the edge says "job" when a selfie arrives."""
        from websockets.sync.client import connect
        path = f"/api/laptop/{public_id}/ws"
        url = ("wss://" if self.base.startswith("https") else "ws://") + self.base.split("://", 1)[1] + path
        return connect(url, additional_headers=self.signed_headers("GET", path), user_agent_header="SnapMatch-laptop",
                       open_timeout=20, close_timeout=5, ping_interval=None, max_size=2 ** 16)

    def call(self, method: str, public_id: str, op: str, body: dict | None = None, query: str = "",
             raw: bytes | None = None) -> dict | bytes:
        path = f"/api/laptop/{public_id}/{op}" + (f"?{query}" if query else "")
        payload = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        headers = {**self.signed_headers(method, path, payload), "User-Agent": "SnapMatch-laptop"}
        if raw is not None:
            headers["Content-Type"] = "image/jpeg"
        elif body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=payload if method != "GET" else None,
                                     headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as res:
                data = res.read()
                if res.headers.get("Content-Type", "").startswith("application/json"):
                    return json.loads(data or b"{}")
                return data
        except urllib.error.HTTPError as e:
            try:
                parsed = json.loads(e.read() or b"{}")
            except ValueError:
                parsed = {}
            raise EdgeError(e.code, str(parsed.get("error") or e.reason), parsed) from None


def default_detect(data: bytes):
    return asyncio.run(pool.detect_selfie(data))


@dataclass
class LinkState:
    """What the dashboard shows about the edge link."""
    connected: bool = False
    last_ok: float = 0.0
    last_error: str = ""
    queue: int = 0
    held_elsewhere: list[int] = field(default_factory=list)
    jobs_done: int = 0
    # Free plan: 100,000 Worker requests and 100,000 DO requests a day per Cloudflare account
    # (docs/EDGE_PROGRESS.md). The event counts its own requests; photos opened go to the
    # photo store and are estimated (PHOTO_FACTOR, measured in load run 3).
    requests_today: int = 0
    failed_jobs: int = 0


def usage_words(state: LinkState) -> tuple[str, str]:
    """('ok' | 'warn' | 'high', plain words) for the dashboard."""
    estimate = int(state.requests_today * PHOTO_FACTOR)
    share = estimate / FREE_REQUESTS_PER_DAY
    words = f"About {estimate:,} of the {FREE_REQUESTS_PER_DAY:,} free requests used today ({share:.0%}). It resets at 05:30 IST."
    if share >= 0.8:
        return "high", words + " Nearly used up: new photos may stop opening until it resets."
    if share >= 0.5:
        return "warn", words + " Over half used."
    return "ok", words


class EdgeLink(threading.Thread):
    daemon = True

    def __init__(self, client: EdgeClient, detect: Callable = default_detect) -> None:
        super().__init__(name="snapmatch-edge")
        self.client = client
        self.detect = detect
        self.state = LinkState()
        self._stop_event = threading.Event()
        self._wake = threading.Event()
        self._last_reconcile: dict[int, float] = {}
        self._last_info: dict[int, float] = {}
        self._failures = 0
        self.parallel = max(1, pool.pool_sizes()[1])
        self.doorbells: dict[str, Doorbell] = {}
        self._last_status: dict[int, float] = {}
        self._dirty: dict[int, set[int]] = {}   # event -> guests whose list changed by a job here
        self._dirty_lock = threading.Lock()
        self.use_doorbell = True

    # ---------- loop ----------
    def stop(self) -> None:
        self._stop_event.set()
        self._wake.set()
        for d in self.doorbells.values():
            d.stopped.set()

    def wake(self) -> None:
        """Something changed here (an event went live, photos were matched): act now."""
        self._wake.set()

    def run(self) -> None:
        log.info("edge link started for %s (install %s)", self.client.base, self.client.key.install_id[:6])
        while not self._stop_event.is_set():
            try:
                busy = self.step()
                self._failures = 0
                self.state.connected = True
                self.state.last_ok = time.time()
                self.state.last_error = ""
                rung = bool(self.doorbells) and all(d.up for d in self.doorbells.values())
                delay = 0.2 if busy else (DOORBELL_IDLE_SECONDS if rung else POLL_IDLE_SECONDS)
            except (OSError, EdgeError) as e:
                # Never give up: back off with jitter, at most 15 s apart, and try again.
                self._failures += 1
                self.state.connected = False
                self.state.last_error = (e.error if isinstance(e, EdgeError) else type(e).__name__)[:200]
                delay = min(BACKOFF_MAX_SECONDS, 0.5 * 2 ** self._failures) * (0.5 + secrets.randbelow(1000) / 1000)
                if self._failures in (1, 5) or self._failures % 50 == 0:
                    log.warning("edge link: %s (try %s)", self.state.last_error, self._failures)
            except Exception:  # noqa: BLE001
                log.exception("edge link error")
                delay = POLL_IDLE_SECONDS
            self._wake.wait(delay)
            self._wake.clear()

    def live_events(self) -> list[tuple[int, str]]:
        with SessionLocal() as db:
            return [(e.id, e.public_id) for e in db.scalars(select(Event).where(Event.status == "live")).all()]

    def step(self) -> bool:
        """One round over every live event. True when there may be more work right away."""
        busy = False
        for event_id, public_id in self.live_events():
            if not self.ensure_claimed(event_id, public_id):
                continue
            if self.use_doorbell and (public_id not in self.doorbells or not self.doorbells[public_id].is_alive()):
                self.doorbells[public_id] = Doorbell(self, public_id)
                self.doorbells[public_id].start()
            busy |= self.take_job(event_id, public_id)
            busy |= self.send_outbox(event_id, public_id)
            now = time.time()
            if now - self._last_status.get(event_id, 0) > STATUS_SECONDS:
                self._last_status[event_id] = now
                try:
                    st = self.client.call("GET", public_id, "status")
                    self.state.requests_today = int(st.get("usage", {}).get("requests_today") or 0)
                    self.state.failed_jobs = len(st.get("failed") or [])
                except EdgeError:
                    pass
            # A full pass (every guest) is slow with hundreds of guests, so in a rush it runs
            # on the timer only; jobs reconcile just their own guests (take_job).
            rush = self.state.queue > 0
            if now - self._last_reconcile.get(event_id, 0) > RECONCILE_SECONDS or (busy and not rush):
                busy |= self.reconcile(event_id, public_id)
                self._last_reconcile[event_id] = now
        return busy

    # ---------- claim and event details ----------
    def event_info(self, event: Event, db) -> dict:
        from .color import accent_tokens
        photo_count = db.query(Photo).filter(Photo.event_id == event.id, Photo.approval == "approved",
                                             Photo.hidden.is_(False)).count()
        tokens = accent_tokens(event.accent_color)
        info = {"name": event.name, "subtitle": event.subtitle or "", "welcome_line": event.welcome_line or "",
                "tamil": bool(event.tamil_enabled), "guests_open": bool(event.guests_open), "status": event.status,
                "photo_count": photo_count, "accent": tokens.accent, "on_accent": tokens.on_accent,
                "footer": bool(event.show_branding_footer), "guest_view_until": event.guest_view_until or ""}
        if settings.edge_limits:
            info["limits"] = json.loads(settings.edge_limits)
        if event.pin_enabled and event.guest_pin:
            info["pin_hash"] = sha256hex(f"pin/{event.public_id}/{event.guest_pin}")
        return info

    def ensure_claimed(self, event_id: int, public_id: str) -> bool:
        with SessionLocal() as db:
            event = db.get(Event, event_id)
            row = db.get(EdgeEvent, event_id)
            if row is None:
                row = EdgeEvent(event_id=event_id, owner_code=b64url(secrets.token_bytes(24)))
                db.add(row)
                db.commit()
            info = self.event_info(event, db)
            info_hash = sha256hex(json.dumps(info, sort_keys=True))
            if row.held and row.info_hash == info_hash and time.time() - self._last_info.get(event_id, 0) < INFO_EVERY_SECONDS:
                return True
            try:
                if row.held:
                    try:
                        self.client.call("POST", public_id, "sync", {"info": info})
                    except EdgeError as e:
                        if e.error != "unclaimed":
                            raise
                        row.held = False  # the edge has no record of this event (new staging, reset): claim again
                if not row.held:
                    self.client.call("POST", public_id, "claim", {"public_key": self.client.key.public_b64,
                                                                   "owner_code": row.owner_code, "info": info})
                    row.claimed_at = utcnow()
                    log.info("edge: holding event %s", event_id)
            except EdgeError as e:
                if e.error in ("held", "not_holder"):
                    row.held = False
                    row.last_error = "Another laptop is running this event on the edge."
                    db.commit()
                    if event_id not in self.state.held_elsewhere:
                        self.state.held_elsewhere.append(event_id)
                        log.warning("edge: event %s is held by another laptop; not taking over", event_id)
                    return False
                raise
            row.held = True
            row.info_hash = info_hash
            row.last_error = ""
            db.commit()
            self._last_info[event_id] = time.time()
            if event_id in self.state.held_elsewhere:
                self.state.held_elsewhere.remove(event_id)
            return True

    # ---------- selfie jobs ----------
    def take_job(self, event_id: int, public_id: str) -> bool:
        """Lease up to one job per selfie worker in one request, and match them side by side."""
        answer = self.client.call("POST", public_id, "next", {"max": self.parallel})
        self.state.queue = int(answer.get("queue") or 0)
        if answer.get("deleted_gids"):
            self.forget_guests(event_id, public_id, [int(g) for g in answer["deleted_gids"]])
        jobs = answer.get("jobs") or ([answer["job"]] if answer.get("job") else [])
        if not jobs:
            return False
        if len(jobs) == 1:
            self.handle_job(event_id, public_id, jobs[0], send=False)
        else:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(len(jobs), thread_name_prefix="edge-job") as ex:
                list(ex.map(lambda j: self.handle_job(event_id, public_id, j, send=False), jobs))
        self.send_outbox(event_id, public_id)
        with self._dirty_lock:
            dirty = self._dirty.pop(event_id, set())
        if dirty:
            self.reconcile(event_id, public_id, only=dirty)
        return True

    def handle_job(self, event_id: int, public_id: str, job: dict, send: bool = True) -> None:
        from .guest.app import _FAIL_PRIORITY, _check_frame, _existing_guest, CONSENT_VERSION_EDGE, visible_match_count
        job_id = str(job["id"])
        with SessionLocal() as db:
            done = db.get(EdgeJob, job_id)
            if done is not None:
                # Matched before, but the result never arrived: send it again, no new guest.
                self._queue(db, event_id, "result", {"job": job_id, "state": done.state, "gid": done.guest_id})
                db.commit()
                if send:
                    self.send_outbox(event_id, public_id)
                return
        reasons: list[str] = []
        good: list[np.ndarray] = []
        for n in range(int(job.get("frames") or 0)):
            data = self.client.call("GET", public_id, "frame", query=f"job={job_id}&n={n}")
            try:
                result = self.detect(data)  # in memory only
            except Exception:  # noqa: BLE001
                reasons.append("unreadable")
                continue
            finally:
                del data
            reason = _check_frame(result)
            if reason:
                reasons.append(reason)
            else:
                good.append(from_bytes(result.embedding))
        with matching.WRITE_LOCK, SessionLocal() as db:
            if not good:
                reason = next((r for r in _FAIL_PRIORITY if r in reasons), "no_face")
                db.add(EdgeJob(job_id=job_id, event_id=event_id, guest_id=None, state="no_face"))
                self._queue(db, event_id, "result", {"job": job_id, "state": "no_face", "reason": reason})
                db.commit()
            else:
                embedding = to_bytes(np.mean(np.stack(good), axis=0))
                guest = _existing_guest(db, event_id, embedding)
                if guest is None:
                    guest = Guest(event_id=event_id, embedding=embedding, consent_text_version=CONSENT_VERSION_EDGE)
                    db.add(guest)
                    db.flush()
                    db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=embedding))
                    db.flush()
                    matching.match_guest(db, guest)
                    for m in guest.matches:
                        m.notified = True
                else:
                    guest.last_seen_at = utcnow()
                found = visible_match_count(db, guest)
                state = "matched" if found else "no_match"
                db.add(EdgeJob(job_id=job_id, event_id=event_id, guest_id=guest.id, state=state))
                # The result, the guest and the outbox row: one transaction.
                self._queue(db, event_id, "result", {"job": job_id, "state": state, "gid": guest.id})
                with self._dirty_lock:
                    self._dirty.setdefault(event_id, set()).add(guest.id)
                db.commit()
        self.state.jobs_done += 1
        if send:
            self.send_outbox(event_id, public_id)
            self.reconcile(event_id, public_id)

    # ---------- outbox ----------
    @staticmethod
    def _queue(db, event_id: int, kind: str, payload: dict) -> None:
        db.add(EdgeOutbox(event_id=event_id, kind=kind, payload=json.dumps(payload)))

    def send_outbox(self, event_id: int, public_id: str) -> bool:
        with SessionLocal() as db:
            rows = db.scalars(select(EdgeOutbox).where(EdgeOutbox.event_id == event_id, EdgeOutbox.sent_at.is_(None))
                              .order_by(EdgeOutbox.id).limit(20)).all()
            for row in rows:
                payload = json.loads(row.payload)
                op = {"result": "result", "matches": "matches", "remove": "remove"}[row.kind]
                try:
                    self.client.call("POST", public_id, op, payload)
                    row.sent_at = utcnow()
                except EdgeError as e:
                    row.tries += 1
                    row.last_error = e.error[:200]
                    if e.status < 500 and e.status not in (401, 409, 429):
                        if row.tries >= 3:
                            row.sent_at = utcnow()  # the edge will never take it; keep the record
                            log.warning("edge: gave up on a %s message for event %s: %s", row.kind, event_id, e.error)
                    db.commit()
                    if e.status >= 500 or e.status in (401, 409, 429):
                        raise
                    continue
                db.commit()
            return bool(rows)

    # ---------- photos and match lists ----------
    def reconcile(self, event_id: int, public_id: str, only: set[int] | None = None) -> bool:
        """Bring the edge in line with this laptop: match lists, photos, old links, removals."""
        from .guest.app import visible_matches
        busy = False
        with SessionLocal() as db:
            q = select(Guest).where(Guest.event_id == event_id)
            if only is not None:
                q = q.where(Guest.id.in_(only))
            guests = db.scalars(q).all()
            synced = {s.guest_id: s for s in db.scalars(select(EdgeGuestSync).where(EdgeGuestSync.event_id == event_id)).all()}
            edge_made = {j.guest_id for j in db.scalars(select(EdgeJob).where(EdgeJob.event_id == event_id)).all()}
            uploaded = {(u.photo_id, u.variant) for u in db.scalars(select(EdgeUpload).where(EdgeUpload.event_id == event_id)).all()}
            lists: list[dict] = []
            needed: dict[int, Photo] = {}
            tokens: list[dict] = []
            for g in guests:
                ms = visible_matches(db, g)
                photos = [{"id": m.photo_id, "seq": m.seq} for m in ms]
                for m in ms:
                    needed[m.photo_id] = m.photo
                h = sha256hex(json.dumps(photos))
                s = synced.get(g.id)
                if s is None:
                    s = EdgeGuestSync(guest_id=g.id, event_id=event_id)
                    db.add(s)
                    synced[g.id] = s
                if not s.token_sent and g.id not in edge_made and g.token:
                    tokens.append({"h": sha256hex(g.token), "gid": g.id})
                if s.list_hash != h:
                    lists.append({"gid": g.id, "photos": photos, "_hash": h})
            db.commit()

            if tokens:
                self.client.call("POST", public_id, "sync", {"tokens": tokens[:500]})
                for t in tokens[:500]:
                    synced[t["gid"]].token_sent = True
                db.commit()

            # Thumbnails first (a guest sees their photos sooner), then the lists, then 1600 px.
            sent = 0
            for variant in ("thumb", "web"):
                for pid_, photo in needed.items():
                    if sent >= UPLOADS_PER_ROUND:
                        busy = True
                        break
                    if (pid_, variant) in uploaded:
                        continue
                    path = storage.photo_path(event_id, photo.storage_key, variant)
                    if not path.exists():
                        continue
                    data = path.read_bytes()
                    self.client.call("PUT", public_id, "photo", query=f"id={pid_}&v={variant}&w={photo.width}&h={photo.height}", raw=data)
                    db.add(EdgeUpload(photo_id=pid_, variant=variant, event_id=event_id))
                    db.commit()
                    uploaded.add((pid_, variant))
                    sent += 1
                if variant == "thumb" and lists:
                    for i in range(0, len(lists), 50):
                        chunk = lists[i:i + 50]
                        self.client.call("POST", public_id, "matches", {"lists": [{"gid": l["gid"], "photos": l["photos"]} for l in chunk]})
                        for l in chunk:
                            synced[l["gid"]].list_hash = l["_hash"]
                        db.commit()
                    lists = []
                if busy:
                    break

            # Removed here: photos no guest needs any more, and guests that are gone. Only on a
            # full pass: a partial one sees only some guests and would remove everyone else's.
            if only is not None:
                return busy
            gone_photos = sorted({p for (p, _) in uploaded if p not in needed})
            live_ids = {g.id for g in guests}
            gone_guests = sorted(gid for gid in synced if gid not in live_ids)
            if gone_photos or gone_guests:
                self.client.call("POST", public_id, "remove", {"photos": gone_photos[:500], "guests": gone_guests[:500]})
                for p in gone_photos[:500]:
                    db.query(EdgeUpload).filter(EdgeUpload.photo_id == p).delete()
                for gid in gone_guests[:500]:
                    db.query(EdgeGuestSync).filter(EdgeGuestSync.guest_id == gid).delete()
                db.commit()
        return busy

    def forget_guests(self, event_id: int, public_id: str, gids: list[int]) -> None:
        """A guest pressed "Delete my data" on the edge: delete them here too, then confirm."""
        with matching.WRITE_LOCK, SessionLocal() as db:
            for gid in gids:
                guest = db.get(Guest, gid)
                if guest is not None and guest.event_id == event_id:
                    for photo in db.scalars(select(Photo).where(Photo.uploader_guest_id == gid)).all():
                        if photo.approval != "approved":
                            storage.delete_photo(photo.event_id, photo.storage_key)
                            db.delete(photo)
                        else:
                            photo.uploader_guest_id = None
                    db.delete(guest)
            db.commit()
        self.client.call("POST", public_id, "remove", {"guests": gids, "ack_deleted": gids})
        log.info("edge: %s guest(s) deleted their data from the edge", len(gids))


class Doorbell(threading.Thread):
    """One per held event: keeps a WebSocket open, pings every 20 s (answered by the edge
    without waking it), and wakes the link when a selfie arrives. Reconnects for ever,
    at most 15 s apart. While it is up the link polls only once a minute."""
    daemon = True

    def __init__(self, link: "EdgeLink", public_id: str) -> None:
        super().__init__(name=f"snapmatch-doorbell-{public_id[:4]}")
        self.link = link
        self.public_id = public_id
        self.up = False
        self.stopped = threading.Event()

    def run(self) -> None:
        failures = 0
        while not self.stopped.is_set() and not self.link._stop_event.is_set():
            try:
                with self.link.client.doorbell(self.public_id) as ws:
                    self.up = True
                    failures = 0
                    self.link.wake()  # catch up on anything that came in while it was down
                    last_ping = 0.0
                    while not self.stopped.is_set() and not self.link._stop_event.is_set():
                        if time.time() - last_ping > 20:
                            ws.send("ping")
                            last_ping = time.time()
                        try:
                            msg = ws.recv(timeout=5)
                        except TimeoutError:
                            continue
                        if msg == "job":
                            self.link.wake()
            except Exception:  # noqa: BLE001 -- blocked, offline, closed: fall back to polling
                pass
            self.up = False
            failures += 1
            self.stopped.wait(min(BACKOFF_MAX_SECONDS, 0.5 * 2 ** failures) * (0.5 + secrets.randbelow(1000) / 1000))


_link: EdgeLink | None = None


def start() -> EdgeLink | None:
    """Start the edge link when SNAP_GUEST_PATH=edge. Called by app.run."""
    global _link
    if settings.guest_path != "edge" or not settings.edge_url:
        return None
    key = InstallKey(settings.data_dir / "edge-install.key")
    _link = EdgeLink(EdgeClient(settings.edge_url, key))
    _link.start()
    return _link


def active() -> EdgeLink | None:
    return _link
