"""scripts/tune_threshold.py: distances, reports, and the labelled-threshold recommendation."""
from __future__ import annotations

import csv
import importlib.util
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = ROOT / "scripts" / "tune_threshold.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("tune_threshold", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_tune_threshold_end_to_end(tmp_path, monkeypatch):
    from .conftest import FIXTURES

    selfies = tmp_path / "selfies"
    photos = tmp_path / "photos"
    out = tmp_path / "report"
    selfies.mkdir()
    photos.mkdir()
    shutil.copy(FIXTURES / "obama2.jpg", selfies / "barack.jpg")
    shutil.copy(FIXTURES / "rose_leslie.jpg", selfies / "rose.jpg")
    for name in ("obama.jpg", "biden.jpg", "two_people.jpg", "obama_and_biden.jpg"):
        shutil.copy(FIXTURES / name, photos / name)

    tune = _load_module()
    monkeypatch.setattr(sys, "argv", ["tune_threshold.py", "--selfies", str(selfies),
                                      "--photos", str(photos), "--out", str(out)])
    tune.main()

    distances = {(r["person"], r["photo"]): float(r["distance"])
                for r in csv.DictReader(open(out / "distances.csv"))}
    assert distances[("barack", "obama.jpg")] < 0.5
    assert distances[("barack", "two_people.jpg")] < 0.5
    assert distances[("barack", "obama_and_biden.jpg")] < 0.5
    assert distances[("barack", "biden.jpg")] > 0.6
    assert all(d > 0.6 for (person, _), d in distances.items() if person == "rose")

    assert (out / "summary.html").exists()
    assert (out / "report_0.55.html").exists()
    report_text = (out / "report_0.40.html").read_text()
    assert "rose" in report_text and "barack" in report_text

    labels_template = list(csv.DictReader(open(out / "labels_template.csv")))
    assert {row["false_match"] for row in labels_template} == {""}


def test_tune_threshold_recommends_highest_clean_threshold(tmp_path, monkeypatch, capsys):
    from .conftest import FIXTURES

    selfies = tmp_path / "selfies"
    photos = tmp_path / "photos"
    out = tmp_path / "report"
    selfies.mkdir()
    photos.mkdir()
    shutil.copy(FIXTURES / "obama2.jpg", selfies / "barack.jpg")
    for name in ("obama.jpg", "two_people.jpg"):
        shutil.copy(FIXTURES / name, photos / name)

    tune = _load_module()
    monkeypatch.setattr(sys, "argv", ["tune_threshold.py", "--selfies", str(selfies),
                                      "--photos", str(photos), "--out", str(out)])
    tune.main()

    rows = list(csv.DictReader(open(out / "distances.csv")))
    two_people_dist = next(float(r["distance"]) for r in rows if r["photo"] == "two_people.jpg")

    labels = out / "labels.csv"
    with open(labels, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["person", "photo", "distance", "false_match"])
        for r in rows:
            fm = "1" if r["photo"] == "two_people.jpg" else "0"
            w.writerow([r["person"], r["photo"], r["distance"], fm])

    monkeypatch.setattr(sys, "argv", ["tune_threshold.py", "--selfies", str(selfies),
                                      "--photos", str(photos), "--out", str(out), "--labels", str(labels)])
    tune.main()
    out_text = capsys.readouterr().out
    assert "Recommended threshold:" in out_text

    recommended = float(out_text.split("Recommended threshold:")[1].split()[0])
    assert recommended < two_people_dist
    assert round(recommended + 0.01, 2) >= round(two_people_dist, 2) or round(two_people_dist, 2) > 0.65
