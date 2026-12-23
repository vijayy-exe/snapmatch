"""How guests reach the laptop (docs/15 "How guests reach the laptop"): mode A
(internet via relay/tunnel) or mode B (local Wi-Fi only). Network mode and the
Wi-Fi credentials shown on a mode B QR are organiser settings (O9), stored in
the Setting table so they persist without an env var and without a restart.
"""
from __future__ import annotations

import ipaddress
import socket

import psutil
from sqlalchemy.orm import Session

from .config import settings
from .db import get_setting, set_setting

NETWORK_MODE_KEY = "network_mode"
WIFI_SSID_KEY = "wifi_ssid"
WIFI_PASSWORD_KEY = "wifi_password"


def get_network_mode(db: Session) -> str:
    return get_setting(db, NETWORK_MODE_KEY, "internet")


def set_network_mode(db: Session, mode: str) -> None:
    if mode not in ("internet", "lan"):
        raise ValueError(mode)
    set_setting(db, NETWORK_MODE_KEY, mode)


def get_wifi_credentials(db: Session) -> tuple[str, str]:
    return get_setting(db, WIFI_SSID_KEY, ""), get_setting(db, WIFI_PASSWORD_KEY, "")


def set_wifi_credentials(db: Session, ssid: str, password: str) -> None:
    set_setting(db, WIFI_SSID_KEY, ssid)
    set_setting(db, WIFI_PASSWORD_KEY, password)


def wifi_qr_payload(ssid: str, password: str) -> str:
    """docs/15 Mode B: WIFI:T:WPA;S:<name>;P:<password>;; -- phones join by
    scanning this with their camera, same as any Wi-Fi QR code."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace('"', '\\"')
    return f"WIFI:T:WPA;S:{esc(ssid)};P:{esc(password)};;"


def lan_ip() -> str | None:
    """The laptop's own LAN-facing IP address, for Mode B's direct link.

    First the "connect a UDP socket, read back the local address" trick: no packet is
    sent, it only asks which route would be used. That needs a default route, which a
    hall router with no internet may not hand out, and working without internet is the
    whole point of Mode B. So then look through the network cards themselves.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if not ipaddress.ip_address(ip).is_loopback:
                return ip
    except OSError:
        pass
    up = {name for name, stat in psutil.net_if_stats().items() if stat.isup}
    candidates = [addr.address for name, addrs in sorted(psutil.net_if_addrs().items()) if name in up
                  for addr in addrs if addr.family == socket.AF_INET]
    for ip in candidates:
        parsed = ipaddress.ip_address(ip)
        if parsed.is_private and not parsed.is_loopback and not parsed.is_link_local:
            return ip
    return None


def lan_guest_url(public_id: str) -> str | None:
    ip = lan_ip()
    if not ip:
        return None
    return f"http://{ip}:{settings.guest_port}/e/{public_id}"
