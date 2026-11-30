"""Run SnapMatch on a laptop behind a free Cloudflare quick tunnel (deploy/laptop.md).

Starts `uvicorn app.main:app`, starts `cloudflared tunnel --url http://localhost:<port>`,
reads the random https://<...>.trycloudflare.com URL from cloudflared's own output, then
rewrites and pushes that URL into a GitHub Pages redirect repo you have already cloned
(see deploy/laptop.md) so the QR code and emails -- which point at the fixed GitHub Pages
address -- keep working even though the tunnel URL changes every run.

Requires `cloudflared` (https://developers.cloudflare.com/cloudflare-one/connections/
connect-networks/downloads/) and `git` on PATH, and a working push remote already
configured in --gh-pages-repo (an existing clone, with credentials set up).

Usage:
    python scripts/run_laptop_tunnel.py --gh-pages-repo ../snapmatch-link --port 8000

Ctrl+C stops both uvicorn and cloudflared.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

TUNNEL_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
ROOT = Path(__file__).resolve().parent.parent


def update_redirect_repo(repo: Path, target_url: str) -> None:
    index = repo / "index.html"
    if not index.exists():
        print(f"  {index} not found -- copy deploy/gh-pages-redirect/index.html there once, "
             "then this script can keep updating it.", file=sys.stderr)
        return
    text = index.read_text()
    new_text = re.sub(r'const TARGET = "[^"]*";', f'const TARGET = "{target_url}";', text)
    if new_text == text:
        print("  Could not find the TARGET line to rewrite in index.html.", file=sys.stderr)
        return
    index.write_text(new_text)
    try:
        subprocess.run(["git", "add", "index.html"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", f"Point at {target_url}"], cwd=repo, check=True)
        subprocess.run(["git", "push"], cwd=repo, check=True)
        print(f"  Pushed: {repo} now points at {target_url}")
    except subprocess.CalledProcessError as exc:
        print(f"  git step failed: {exc}", file=sys.stderr)


def watch_cloudflared(proc: subprocess.Popen, repo: Path | None) -> None:
    seen = False
    for line in proc.stderr:  # cloudflared logs to stderr
        sys.stderr.write(line)
        if seen:
            continue
        match = TUNNEL_URL_RE.search(line)
        if match:
            seen = True
            url = match.group(0)
            print(f"\nTunnel is up: {url}")
            if repo:
                update_redirect_repo(repo, url)
            else:
                print(f"  No --gh-pages-repo given -- update your redirect page's TARGET to {url} by hand.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--gh-pages-repo", type=Path, help="local clone of your GitHub Pages redirect repo")
    args = parser.parse_args()

    print(f"Starting uvicorn on port {args.port}...")
    uvicorn_proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.port)],
                                    cwd=ROOT)
    time.sleep(2)

    print("Starting cloudflared tunnel...")
    cloudflared_proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://localhost:{args.port}"],
        stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, bufsize=1,
    )
    watcher = threading.Thread(target=watch_cloudflared, args=(cloudflared_proc, args.gh_pages_repo), daemon=True)
    watcher.start()

    try:
        while True:
            if uvicorn_proc.poll() is not None:
                print("uvicorn exited, stopping.", file=sys.stderr)
                break
            if cloudflared_proc.poll() is not None:
                print("cloudflared exited, stopping.", file=sys.stderr)
                break
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        for proc in (cloudflared_proc, uvicorn_proc):
            if proc.poll() is None:
                proc.terminate()
        for proc in (cloudflared_proc, uvicorn_proc):
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
