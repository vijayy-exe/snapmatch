"""Follow the public chain the way a phone does: relay page -> public DNS -> tunnel ->
real guest page -> every file it links to. Used by app.tunnels and scripts/live/*.

Requests start on this Mac but go out through Cloudflare's servers and public DNS
(1.1.1.1), never this Mac's resolver cache. Sends no guest token and no admin address.
"""
from __future__ import annotations

import argparse
import http.client
import json
import re
import socket
import ssl
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) SnapMatchCheck/1.0"
TIMEOUT = 10
DEFAULT_RELAY = "https://snapmatch-relay.vijay-snapmatch.workers.dev"
ASSET_TYPES = {".css": "text/css", ".js": "javascript", ".woff2": "font/woff2",
               ".svg": "image/svg", ".jpg": "image/", ".png": "image/", ".webp": "image/"}


def _ctx() -> ssl.SSLContext:
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def doh_resolve(host: str) -> list[str]:
    q = urllib.parse.urlencode({"name": host, "type": "A"})
    req = urllib.request.Request(f"https://1.1.1.1/dns-query?{q}", headers={"accept": "application/dns-json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_ctx()) as r:
        data = json.loads(r.read())
    return [a["data"] for a in data.get("Answer", []) if a.get("type") == 1]


def get(url: str, ip: str | None = None, timeout: float | None = None) -> tuple[int, dict, bytes, float]:
    """GET url; with ip, connect there (name sent in TLS) instead of asking local DNS."""
    u = urllib.parse.urlsplit(url)
    path = u.path + (f"?{u.query}" if u.query else "")
    t0 = time.monotonic()
    timeout = timeout or TIMEOUT
    if u.scheme == "http":  # a local test relay only
        conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    else:
        raw = socket.create_connection((ip or u.hostname, u.port or 443), timeout=timeout)
        conn = http.client.HTTPSConnection(u.hostname, timeout=timeout, context=_ctx())
        conn.sock = _ctx().wrap_socket(raw, server_hostname=u.hostname)
    try:
        conn.request("GET", path or "/", headers={"User-Agent": UA, "Accept": "*/*"})
        r = conn.getresponse()
        body = r.read()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body, time.monotonic() - t0
    finally:
        conn.close()


def relay_addresses(page: str) -> list[str]:
    """Laptop addresses named by the relay's opening page, main first. Reads both the page
    with a spare (24 Dec 2026, `var addresses = [...]`) and the older one (`var target`)."""
    m = re.search(r"var addresses = (\[[^\]]*\]);", page)
    if m:
        try:
            return [a for a in json.loads(m.group(1)) if re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com", a)]
        except ValueError:
            return []
    m = re.search(r'var target = "(https://[a-z0-9-]+\.trycloudflare\.com)"', page)
    return [m.group(1)] if m else []


def check_once(relay: str, event: str) -> dict:
    res: dict = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "ok": False, "steps": {}}
    try:
        status, _, body, dt = get(f"{relay}/e/{event}")
        page = body.decode("utf-8", "replace")
        addresses = relay_addresses(page)
        res["steps"]["relay"] = {"status": status, "ms": round(dt * 1000), "addresses": len(addresses)}
        if status != 200 or not addresses:
            res["reason"] = "relay does not know this event's laptop address" if status == 404 else \
                f"relay page not the opening page (status {status})"
            return res
        # Like the relay page: the first address that answers wins (main first, then spare).
        target = ip = None
        for i, candidate in enumerate(addresses):
            ok, why = healthz_public(candidate)
            if ok:
                target = candidate
                res["used"] = "main" if i == 0 else "spare"
                break
            res["steps"][f"address{i}"] = why
        if not target:
            res["reason"] = f"no laptop address answers ({'; '.join(res['steps'].get(f'address{i}', '') for i in range(len(addresses)))})"
            return res
        host = urllib.parse.urlsplit(target).hostname
        res["tunnel_host"] = host
        ip = _dns_cache[host][1]
        res["steps"]["dns"] = {"ips": 1}
        status, _, body, dt = get(f"{target}/healthz", ip)
        res["steps"]["healthz"] = {"status": status, "ms": round(dt * 1000)}
        if status != 200:
            res["reason"] = f"laptop address answers {status} (app or tunnel down)"
            return res
        status, headers, body, dt = get(f"{target}/e/{event}", ip)
        html = body.decode("utf-8", "replace")
        res["steps"]["guest_page"] = {"status": status, "ms": round(dt * 1000), "bytes": len(body)}
        if status != 200 or "/static/js/guest-entry.js" not in html or "guest.css" not in html:
            res["reason"] = f"guest page missing or wrong (status {status})"
            return res
        if "no-store" not in headers.get("cache-control", "") and "private" not in headers.get("cache-control", ""):
            res["steps"]["guest_page"]["cache_control"] = headers.get("cache-control", "")
        assets = sorted(set(re.findall(r'(?:src|href)="(/static/[^"#?]+)', html)) |
                        set(re.findall(r'(?:src|href)="(/(?:img|i|cover|logo)/[^"#]+)', html)))
        failed = []
        for a in assets:
            st, h, b, _ = get(f"{target}{a}", ip)
            want = next((v for k, v in ASSET_TYPES.items() if a.endswith(k)), "")
            if st != 200 or not b or (want and want not in h.get("content-type", "")):
                failed.append(f"{a} {st} {h.get('content-type', '')}")
        res["steps"]["assets"] = {"count": len(assets), "failed": failed}
        if failed:
            res["reason"] = f"{len(failed)} page file(s) did not load"
            return res
        res["ok"] = True
        res["total_ms"] = sum(s.get("ms", 0) for s in res["steps"].values() if isinstance(s, dict))
    except Exception as e:  # noqa: BLE001
        res["reason"] = f"{type(e).__name__}: {e}"
    return res




_dns_cache: dict[str, tuple[float, str]] = {}
DNS_CACHE_SECONDS = 120


def healthz_public(base: str, timeout: float = 6.0) -> tuple[bool, str]:
    """Does <base>/healthz answer 200 through public DNS and Cloudflare's edge?

    Returns (ok, reason). The DNS answer is cached for two minutes after it works, so a
    check every few seconds does not ask 1.1.1.1 every time."""
    host = urllib.parse.urlsplit(base).hostname or ""
    now = time.monotonic()
    cached = _dns_cache.get(host)
    ip = cached[1] if cached and now - cached[0] < DNS_CACHE_SECONDS else None
    if ip is None:
        try:
            ips = doh_resolve(host)
        except Exception as e:  # noqa: BLE001
            return False, f"public DNS lookup failed ({type(e).__name__})"
        if not ips:
            return False, "address not in public DNS yet"
        ip = ips[0]
        _dns_cache[host] = (now, ip)
    try:
        status, _, _, _ = get(f"{base}/healthz", ip, timeout)
    except Exception as e:  # noqa: BLE001
        _dns_cache.pop(host, None)
        return False, f"no answer ({type(e).__name__})"
    if status != 200:
        _dns_cache.pop(host, None)
        return False, f"answers {status}"
    return True, "ok"


def internet_up(timeout: float = 4.0) -> bool:
    """Can this Mac reach the internet at all? Two unrelated big networks, by address
    (no DNS), so a local DNS fault does not look like an outage."""
    for host in ("1.1.1.1", "8.8.8.8", "9.9.9.9"):
        try:
            socket.create_connection((host, 443), timeout=timeout).close()
            return True
        except OSError:
            continue
    return False
