"""The T10/T27 accuracy harness runs end to end (step 7, 24 Dec 2026). The real numbers need
Vijay's labelled family photos in bench/data/family; this only proves the tool works, on
the test pictures, and changes no threshold."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageOps

from .conftest import FIXTURES

ROOT = Path(__file__).resolve().parents[1]


def test_accuracy_eval_runs_on_a_tiny_labelled_set(tmp_path):
    (tmp_path / "photos").mkdir()
    (tmp_path / "selfies").mkdir()
    for name in ("obama2.jpg", "biden.jpg"):
        (tmp_path / "photos" / name).write_bytes((FIXTURES / name).read_bytes())
    (tmp_path / "selfies" / "obama.jpg").write_bytes((FIXTURES / "obama.jpg").read_bytes())
    ImageOps.mirror(Image.open(FIXTURES / "biden.jpg")).save(tmp_path / "selfies" / "biden.jpg")
    (tmp_path / "labels.csv").write_text("photo,person,tags\nobama2.jpg,obama,\nbiden.jpg,biden,\n")
    out = subprocess.run([sys.executable, "bench/accuracy_eval.py", "--data", str(tmp_path),
                          "--thresholds", "0.50:0.55:0.05", "--label", "pytest-smoke"],
                         cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "precision >= 98%: PASS" in out.stdout
