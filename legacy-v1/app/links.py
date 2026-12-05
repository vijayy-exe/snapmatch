"""Builds the guest and gallery links shown in the QR, poster, and emails.

Normally these are plain paths (SNAP_BASE_URL/e/<code>, /g/<token>). With
SNAP_LINK_STYLE=redirect (see deploy/laptop.md), SNAP_BASE_URL is a fixed address
(GitHub Pages) that is not the app itself, and forwards ?e=/?g= query links on to
wherever the app currently is -- so the links shown to guests use that form instead.
The app's own routes (/e/<code>, /g/<token>) are unchanged either way.
"""
from __future__ import annotations

from .config import settings


def guest_link(code: str) -> str:
    if settings.link_style == "redirect":
        return f"{settings.base_url}/?e={code}"
    return f"{settings.base_url}/e/{code}"


def gallery_link(token: str) -> str:
    if settings.link_style == "redirect":
        return f"{settings.base_url}/?g={token}"
    return f"{settings.base_url}/g/{token}"
