"""The live scripts use the port in the live .env, so another program on 8000 can be avoided."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "live" / "launchd.py"


def _load(monkeypatch, tmp_path, env_text):
    (tmp_path / ".env").write_text(env_text)
    monkeypatch.setenv("SNAP_LIVE_DIR", str(tmp_path))
    monkeypatch.delenv("SNAP_GUEST_PORT", raising=False)
    monkeypatch.delenv("SNAP_ADMIN_PORT", raising=False)
    spec = importlib.util.spec_from_file_location("launchd_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_port_comes_from_the_live_env(monkeypatch, tmp_path):
    mod = _load(monkeypatch, tmp_path, "SNAP_GUEST_PORT=8020\n")
    assert mod.GUEST_PORT == "8020" and mod.ADMIN_PORT == "8001"
    assert "http://127.0.0.1:8020/healthz" in mod.jobs()["app"]


def test_port_default(monkeypatch, tmp_path):
    assert _load(monkeypatch, tmp_path, "# nothing\n").GUEST_PORT == "8000"
