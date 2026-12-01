"""Shared helpers for every bench/*.py script (docs/16): machine info, a results
CSV writer under bench/results/<machine>-<date>/, and small stats helpers.
Not a test module -- imported by the scripts, not collected by pytest.
"""
from __future__ import annotations

import csv
import datetime
import os
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "bench" / "results"
DATA_DIR = ROOT / "bench" / "data"


def machine_info() -> dict:
    info = {
        "os": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(),
        "processor": platform.processor() or platform.machine(),
        "cpu_count_logical": os.cpu_count() or 0,
        "python": platform.python_version(),
    }
    try:
        import psutil
        info["cpu_count_physical"] = psutil.cpu_count(logical=False)
        info["ram_gb"] = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except ImportError:
        info["cpu_count_physical"] = None
        info["ram_gb"] = None
    return info


def machine_slug() -> str:
    """A short id for the results folder name, e.g. 'arm64-8core'. Doesn't try to
    guess which reference machine (R1/R2/R3, docs/16) this is -- the person running
    the script knows that and can rename the folder, or pass --label."""
    info = machine_info()
    cores = info["cpu_count_logical"]
    return f"{info['machine']}-{cores}core".replace(" ", "")


def results_dir(label: str | None = None) -> Path:
    date = datetime.date.today().isoformat()
    name = f"{label or machine_slug()}-{date}"
    out = RESULTS_DIR / name
    out.mkdir(parents=True, exist_ok=True)
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("")
        return
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * (p / 100)
    f, c = int(k), min(int(k) + 1, len(s) - 1)
    if f == c:
        return s[f]
    return s[f] + (s[c] - s[f]) * (k - f)


def print_summary(title: str, rows: list[tuple[object, object]]) -> None:
    print(f"\n== {title} ==")
    keys = [str(k) for k, _ in rows]
    width = max((len(k) for k in keys), default=10)
    for k, v in zip(keys, (v for _, v in rows)):
        print(f"  {k.ljust(width)} : {v}")


def print_table(headers: list[str], rows: list[list], title: str = "") -> None:
    if title:
        print(f"\n== {title} ==")
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h))
             for i, h in enumerate(headers)]
    def fmt(cells):
        return "  ".join(str(c).ljust(w) for c, w in zip(cells, widths))
    print(fmt(headers))
    print(fmt(["-" * w for w in widths]))
    for r in rows:
        print(fmt(r))


def eprint(*args) -> None:
    print(*args, file=sys.stderr)
