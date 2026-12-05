"""scripts/run_laptop_tunnel.py: tunnel URL extraction and the GitHub Pages repo update."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "scripts" / "run_laptop_tunnel.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("run_laptop_tunnel", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tunnel_url_regex_matches_cloudflared_log_line():
    tune = _load_module()
    line = ("2026-11-30T10:00:00Z INF |  https://random-words-here.trycloudflare.com"
           "                                         |")
    match = tune.TUNNEL_URL_RE.search(line)
    assert match
    assert match.group(0) == "https://random-words-here.trycloudflare.com"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def test_update_redirect_repo_rewrites_and_pushes(tmp_path):
    tune = _load_module()

    bare = tmp_path / "remote.git"
    bare.mkdir()
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)

    repo = tmp_path / "clone"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@test.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "remote", "add", "origin", str(bare))

    index = repo / "index.html"
    index.write_text('const TARGET = "https://REPLACE-ME.trycloudflare.com";\n')
    _git(repo, "add", "index.html")
    _git(repo, "commit", "-m", "init")
    _git(repo, "branch", "-M", "main")
    _git(repo, "push", "-u", "origin", "main")

    tune.update_redirect_repo(repo, "https://new-random-url.trycloudflare.com")

    assert 'const TARGET = "https://new-random-url.trycloudflare.com";' in index.read_text()
    log = subprocess.run(["git", "log", "--oneline"], cwd=repo, capture_output=True, text=True, check=True)
    assert "new-random-url" in log.stdout
