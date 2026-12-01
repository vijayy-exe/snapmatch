"""Builds the guest and gallery links shown in the QR, poster, cards, WhatsApp
text and emails -- aware of docs/15's two ways a guest reaches the laptop:

- Mode A (internet via relay): if a relay is deployed (settings.relay_url) and
  network mode is "internet" (the default), links point at the relay's stable
  `/e/<public_id>` address rather than the tunnel's own address, which changes
  every restart. The relay then forwards to wherever the tunnel currently is.
- Mode A, no relay configured: links point directly at the tunnel's current
  trycloudflare.com address (app.tunnel's TunnelManager) -- works, just means
  reprinting the QR after a restart, which is why the relay exists.
- Mode B (LAN only): links point at the laptop's own LAN IP.
- Nothing running yet (tests, first run before the tunnel connects): falls back
  to settings.base_url, same as before T8.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from . import network, tunnel
from .config import settings


def _effective_base(db: Session | None) -> str:
    if db is not None and network.get_network_mode(db) == "lan":
        ip = network.lan_ip()
        if ip:
            return f"http://{ip}:{settings.guest_port}"
    manager = tunnel.get_active_manager()
    if manager and manager.current_url:
        return manager.current_url
    return settings.base_url


def guest_link(public_id: str, db: Session | None = None) -> str:
    if db is not None and network.get_network_mode(db) == "lan":
        return _effective_base(db) + f"/e/{public_id}"
    if settings.relay_url:
        return f"{settings.relay_url}/e/{public_id}"
    return _effective_base(db) + f"/e/{public_id}"


def gallery_link(token: str, public_id: str | None = None, db: Session | None = None) -> str:
    # docs/14 "Why the token lives in the URL fragment": a relay in front of the
    # laptop never sees anything after '#', so it (and its logs) only ever learns
    # the event id, never a guest's key. /g itself takes no path/query token.
    #
    # Through the relay (docs/14 step 4): the browser is sent through the relay's
    # own /e/<public_id>#g=<token> once, so the relay page can store the token
    # against its own origin for "coming back later" -- the guest app's own
    # /e/<public_id> route (guest_form.html) detects a #g= fragment on arrival
    # and redirects straight to /g#g=<token> client side.
    if public_id and db is not None and network.get_network_mode(db) == "internet" and settings.relay_url:
        return f"{settings.relay_url}/e/{public_id}#g={token}"
    return _effective_base(db) + f"/g#g={token}"
