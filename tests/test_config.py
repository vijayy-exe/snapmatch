"""The .env loader must strip inline comments like the ones in .env.example."""
from __future__ import annotations

import importlib
import os


def test_dotenv_strips_inline_comments(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SNAP_TEST_A=http://localhost:8000      # a comment\n"
        'SNAP_TEST_B="quoted value"   # ignored, quotes win\n'
        "SNAP_TEST_C=plain\n"
    )
    monkeypatch.delenv("SNAP_TEST_A", raising=False)
    monkeypatch.delenv("SNAP_TEST_B", raising=False)
    monkeypatch.delenv("SNAP_TEST_C", raising=False)

    import app.config as config
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    config._load_dotenv()

    assert os.environ["SNAP_TEST_A"] == "http://localhost:8000"
    assert os.environ["SNAP_TEST_B"] == "quoted value"
    assert os.environ["SNAP_TEST_C"] == "plain"

    for key in ("SNAP_TEST_A", "SNAP_TEST_B", "SNAP_TEST_C"):
        monkeypatch.delenv(key, raising=False)
