"""Builds the guest and gallery links shown in the QR, poster, and emails."""
from __future__ import annotations

from .config import settings


def guest_link(public_id: str) -> str:
    return f"{settings.base_url}/e/{public_id}"


def gallery_link(token: str) -> str:
    # docs/14 "Why the token lives in the URL fragment": a relay in front of the
    # laptop never sees anything after '#', so it (and its logs) only ever learns
    # the event id, never a guest's key. /g itself takes no path/query token.
    return f"{settings.base_url}/g#g={token}"
