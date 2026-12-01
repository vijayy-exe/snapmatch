"""Download the right cloudflared binary for this OS/arch into bin/ (gitignored).

cloudflared is Apache 2.0 licensed (THIRD_PARTY_NOTICES.txt, docs/15). Source:
the latest GitHub release of cloudflare/cloudflared.

Usage:
    python scripts/fetch_cloudflared.py
"""
from __future__ import annotations

import json
import platform
import ssl
import stat
import sys
import tarfile
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BASE_DIR / "bin"
RELEASES_URL = "https://api.github.com/repos/cloudflare/cloudflared/releases/latest"


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _asset_name() -> tuple[str, bool]:
    """Returns (github release asset name, is_tgz)."""
    system = platform.system()
    machine = platform.machine().lower()

    if system == "Darwin":
        arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
        return f"cloudflared-darwin-{arch}.tgz", True
    if system == "Windows":
        arch = "amd64" if machine in ("amd64", "x86_64") else "386"
        return f"cloudflared-windows-{arch}.exe", False
    if system == "Linux":
        arch = "arm64" if machine in ("arm64", "aarch64") else "amd64"
        return f"cloudflared-linux-{arch}", False
    raise RuntimeError(f"Unsupported platform: {system} {machine}")


def _target_path() -> Path:
    return BIN_DIR / ("cloudflared.exe" if platform.system() == "Windows" else "cloudflared")


def main() -> None:
    target = _target_path()
    if target.exists():
        print(f"Already present: {target}")
        return

    asset_name, is_tgz = _asset_name()
    ctx = _ssl_context()
    print(f"Looking up the latest cloudflared release for {asset_name}...")
    req = urllib.request.Request(RELEASES_URL, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=30, context=ctx) as resp:
        release = json.loads(resp.read().decode())

    asset = next((a for a in release.get("assets", []) if a["name"] == asset_name), None)
    if not asset:
        print(f"Could not find asset {asset_name} in release {release.get('tag_name')}.", file=sys.stderr)
        sys.exit(1)

    BIN_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {asset['browser_download_url']}...")
    with urllib.request.urlopen(asset["browser_download_url"], timeout=120, context=ctx) as resp:
        data = resp.read()

    if is_tgz:
        import io
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            member = next((m for m in tar.getmembers() if m.name in ("cloudflared", "./cloudflared")), None)
            if not member:
                print("cloudflared binary not found inside the .tgz", file=sys.stderr)
                sys.exit(1)
            extracted = tar.extractfile(member)
            target.write_bytes(extracted.read())
    else:
        target.write_bytes(data)

    if platform.system() != "Windows":
        target.chmod(target.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    print(f"Wrote {target} ({release.get('tag_name')})")


if __name__ == "__main__":
    main()
