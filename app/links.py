"""Builds the guest and gallery links shown in the QR, poster, and emails."""
from __future__ import annotations

from .config import settings


def guest_link(public_id: str) -> str:
    return f"{settings.base_url}/e/{public_id}"


def gallery_link(token: str) -> str:
    return f"{settings.base_url}/g/{token}"
