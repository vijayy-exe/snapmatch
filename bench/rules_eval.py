#!/usr/bin/env python3
"""Phase 1 part 5: measure the new matching rules and pick their values.

This exists because the phase 1 rules cannot be evaluated by comparing one
distance to one threshold any more. "One face, one guest", the margin against the
runner-up, the `maybe` band and the quality gates all interact, and whether a
guest is shown a photo depends on the *other* guests at the event. So this does
not reimplement any of it: it seeds a throwaway database, calls
`app.matching.rematch_event`, and reads the Match rows back. Whatever ships is
what gets measured, including any bug in it.

(`bench/accuracy_eval.py` is the older, different measurement: docs/16 B7, a raw
threshold sweep against its own nearest-face logic, used to calibrate the *selfie*
checks. Keep both -- they answer different questions.)

Expected layout (gitignored; never commit real photos of real people):

    bench/data/small/
        labels.csv            photo,people      -- people separated by ';'
        photos/*.jpg          the event photos
        selfies/<person>/1.jpg 2.jpg 3.jpg      -- a few selfies per person

`labels.csv` is the ground truth: for each photo, everyone actually in it.

Usage:
    # sweep, and report every combination
    python bench/rules_eval.py --data bench/data/small

    # narrow the sweep
    python bench/rules_eval.py --data bench/data/small \\
        --thresholds 0.45,0.50,0.55 --margins 0.0,0.05,0.10 \\
        --min-face-px 40,60 --jitters 1,10

    # just tell me what to ship
    python bench/rules_eval.py --data bench/data/small --pick --min-precision 0.98

Precision is the number that matters. A missed photo is a disappointment; a photo
of someone else in your gallery is a privacy failure, and at a family wedding the
people most likely to be confused for each other are siblings and cousins who
will all see each other's galleries. Hence --min-precision defaulting high and
--pick maximising recall only *subject to* it.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# A throwaway database, set before app.db is imported so the real one is never
# touched. Deleted on exit.
_TMP_DB = Path(tempfile.mkdtemp(prefix="snapmatch-rules-eval-")) / "eval.db"
os.environ["SNAP_DATABASE_URL"] = f"sqlite:///{_TMP_DB}"
os.environ.setdefault("SNAP_START_WORKER", "0")
os.environ.setdefault("SNAP_START_TUNNEL", "0")

from app import matching  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import (Base, Event, Face, Guest, GuestVector, Match, Organiser,  # noqa: E402
                    Photo, SessionLocal, engine)
from app.faces import get_engine, to_bytes  # noqa: E402
from bench.common import machine_info, print_summary, print_table, results_dir, write_csv  # noqa: E402

DEFAULT_THRESHOLDS = "0.45,0.50,0.55,0.60"
DEFAULT_MARGINS = "0.0,0.05,0.10"
DEFAULT_MIN_FACE_PX = "0,40,60,100"
DEFAULT_JITTERS = "1,10"


# ---------------------------------------------------------------------------
# dataset
# ---------------------------------------------------------------------------

def load_truth(data_dir: Path) -> dict[str, set[str]]:
    """photo filename -> everyone actually in it, from labels.csv."""
    path = data_dir / "labels.csv"
    if not path.exists():
        raise SystemExit(f"missing {path}. See this script's docstring for the expected layout.")
    truth: dict[str, set[str]] = {}
    with path.open() as f:
        for row in csv.DictReader(f):
            photo = (row.get("photo") or "").strip()
            if not photo:
                continue
            people = {p.strip() for p in (row.get("people") or "").split(";") if p.strip()}
            truth[photo] = people
    if not truth:
        raise SystemExit(f"{path} has no rows")
    return truth


def detect_photos(data_dir: Path, truth: dict[str, set[str]]) -> dict[str, list]:
    """Faces per photo. Event photos always use num_jitters=1, exactly as the app
    does, so this is detected once and reused across the whole sweep."""
    from PIL import Image

    engine = get_engine()
    photos_dir = data_dir / "photos"
    out: dict[str, list] = {}
    for name in sorted(truth):
        path = photos_dir / name
        if not path.exists():
            print(f"  warning: {name} in labels.csv but not in photos/", file=sys.stderr)
            continue
        with Image.open(path) as image:
            out[name] = engine.detect(image)
        print(f"  {name}: {len(out[name])} faces", file=sys.stderr)
    return out


def detect_selfies(data_dir: Path, jitters: int) -> dict[str, np.ndarray]:
    """One reference vector per person: the mean of their usable selfie frames,
    which is what the app itself stores for a multi-frame selfie."""
    from PIL import Image

    engine = get_engine()
    selfies_dir = data_dir / "selfies"
    if not selfies_dir.exists():
        raise SystemExit(f"missing {selfies_dir}")
    refs: dict[str, np.ndarray] = {}
    for person_dir in sorted(p for p in selfies_dir.iterdir() if p.is_dir()):
        vecs = []
        for f in sorted(person_dir.iterdir()):
            if f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".heic"):
                continue
            with Image.open(f) as image:
                faces = engine.detect(image, num_jitters=jitters)
            # Same rule as the real selfie endpoint: exactly one face, or skip it.
            if len(faces) == 1:
                vecs.append(faces[0].embedding)
            else:
                print(f"  warning: {f.name} has {len(faces)} faces, skipped", file=sys.stderr)
        if vecs:
            refs[person_dir.name] = np.mean(np.stack(vecs), axis=0)
        else:
            print(f"  warning: no usable selfie for {person_dir.name}", file=sys.stderr)
    if not refs:
        raise SystemExit("no usable selfies found")
    return refs


# ---------------------------------------------------------------------------
# one setting, measured through the real matching code
# ---------------------------------------------------------------------------

def _seed(db, refs: dict[str, np.ndarray], detections: dict[str, list],
          threshold: float, maybe_gap: float) -> tuple[Event, dict[int, str], dict[int, str]]:
    db.add(Organiser(id=1, name="bench"))
    event = Event(name="bench", match_threshold=threshold,
                  maybe_threshold=threshold + maybe_gap)
    db.add(event)
    db.flush()

    guest_names: dict[int, str] = {}
    for person, vec in refs.items():
        guest = Guest(event_id=event.id, embedding=to_bytes(vec), consent_text_version="bench")
        db.add(guest)
        db.flush()
        db.add(GuestVector(guest_id=guest.id, kind="selfie", vector=to_bytes(vec)))
        guest_names[guest.id] = person

    photo_names: dict[int, str] = {}
    for name, faces in detections.items():
        photo = Photo(event_id=event.id, original_name=name, storage_key=name,
                      status="done", face_count=len(faces))
        db.add(photo)
        db.flush()
        photo_names[photo.id] = name
        for f in faces:
            db.add(Face(photo_id=photo.id, event_id=event.id, embedding=to_bytes(f.embedding),
                        box=",".join(map(str, f.box)), height_px=f.height_px,
                        det_score=f.det_score, sharpness=f.sharpness))
    db.flush()
    return event, guest_names, photo_names


def run_setting(refs, detections, truth, threshold: float, margin: float,
                min_face_px: int, maybe_gap: float, jitters: int) -> dict:
    """Seed a fresh database, run the real matcher, score what it produced."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    # The gates and the margin are read off the settings singleton at match time.
    before = (settings.match_margin, settings.min_face_px)
    settings.match_margin = margin
    settings.min_face_px = min_face_px
    try:
        with SessionLocal() as db:
            event, guest_names, photo_names = _seed(db, refs, detections, threshold, maybe_gap)
            db.commit()
            matching.rematch_event(db, event.id)
            db.commit()

            tp = fp = 0
            maybes = 0
            false_matches: list[tuple[str, str]] = []
            shown: dict[str, set[str]] = defaultdict(set)
            for match in db.scalars(__import__("sqlalchemy").select(Match)).all():
                person = guest_names[match.guest_id]
                photo = photo_names[match.photo_id]
                if match.band == "maybe" and not match.confirmed:
                    maybes += 1
                    continue
                shown[photo].add(person)
                if person in truth.get(photo, set()):
                    tp += 1
                else:
                    fp += 1
                    false_matches.append((photo, person))
    finally:
        settings.match_margin, settings.min_face_px = before

    # Recall is over the pairs that *could* have been found: a person labelled in a
    # photo who has no usable selfie is not a matching failure, so they are excluded.
    expected = [(photo, person) for photo, people in truth.items()
                for person in people if person in refs and photo in detections]
    misses = [(photo, person) for photo, person in expected if person not in shown.get(photo, set())]
    fn = len(misses)

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    return {
        "threshold": threshold, "margin": margin, "min_face_px": min_face_px,
        "maybe_gap": maybe_gap, "jitters": jitters,
        "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall,
        # The number an organiser actually feels: how many photos of someone else
        # the average guest finds in their gallery.
        "wrong_photos_per_guest": round(fp / len(refs), 3) if refs else 0,
        "maybe_count": maybes,
        "false_matches": false_matches, "misses": misses,
    }


# ---------------------------------------------------------------------------
# reporting
# ---------------------------------------------------------------------------

def fmt(x) -> str:
    return "n/a" if x is None else f"{x:.3f}"


def write_html(out_dir: Path, result: dict, data_dir: Path) -> Path:
    def tile(photo: str, label: str) -> str:
        src = (data_dir / "photos" / photo).resolve()
        return (f'<figure style="display:inline-block;margin:8px;text-align:center;max-width:220px">'
                f'<img src="file://{src}" style="max-width:200px;max-height:200px"><figcaption>'
                f'{label}</figcaption></figure>')

    name = (f"t{result['threshold']:.2f}_m{result['margin']:.2f}"
            f"_px{result['min_face_px']}_j{result['jitters']}")
    body = [
        f"<h1>{name}</h1>",
        f"<p>precision={fmt(result['precision'])} recall={fmt(result['recall'])} "
        f"wrong photos per guest={result['wrong_photos_per_guest']} "
        f"maybes={result['maybe_count']}</p>",
        "<h2>False matches (someone else's photo in a gallery)</h2>",
    ]
    body += [tile(p, f"shown to {who} &mdash; wrong") for p, who in result["false_matches"]] or ["<p>None</p>"]
    body.append("<h2>Misses (their own photo not shown)</h2>")
    body += [tile(p, f"{who} missed") for p, who in result["misses"]] or ["<p>None</p>"]
    path = out_dir / f"{name}.html"
    path.write_text("<html><meta charset='utf-8'><body style='font-family:system-ui'>"
                    + "\n".join(body) + "</body></html>")
    return path


def parse_list(text: str, cast):
    return [cast(v.strip()) for v in text.split(",") if v.strip()]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("bench/data/small"))
    ap.add_argument("--thresholds", default=DEFAULT_THRESHOLDS)
    ap.add_argument("--margins", default=DEFAULT_MARGINS)
    ap.add_argument("--min-face-px", default=DEFAULT_MIN_FACE_PX)
    ap.add_argument("--jitters", default=DEFAULT_JITTERS)
    ap.add_argument("--maybe-gap", type=float, default=settings.maybe_gap)
    ap.add_argument("--pick", action="store_true",
                    help="print only the best-recall setting meeting --min-precision")
    ap.add_argument("--min-precision", type=float, default=0.98)
    ap.add_argument("--html", action="store_true", help="also write an HTML page per setting")
    args = ap.parse_args()

    data_dir = args.data
    truth = load_truth(data_dir)
    print(f"{len(truth)} labelled photos", file=sys.stderr)

    print("detecting faces in photos (once, reused for every setting)...", file=sys.stderr)
    detections = detect_photos(data_dir, truth)
    if not detections:
        raise SystemExit("no photos could be read")

    out_dir = results_dir("rules_eval")
    rows = []
    results = []
    for jitters in parse_list(args.jitters, int):
        print(f"detecting selfies at num_jitters={jitters}...", file=sys.stderr)
        refs = detect_selfies(data_dir, jitters)
        print(f"  {len(refs)} people with a usable selfie", file=sys.stderr)
        for threshold in parse_list(args.thresholds, float):
            for margin in parse_list(args.margins, float):
                for min_face_px in parse_list(args.min_face_px, int):
                    r = run_setting(refs, detections, truth, threshold, margin,
                                    min_face_px, args.maybe_gap, jitters)
                    results.append(r)
                    rows.append({k: v for k, v in r.items()
                                 if k not in ("false_matches", "misses")})
                    if args.html:
                        write_html(out_dir, r, data_dir)

    csv_path = out_dir / "rules_eval.csv"
    write_csv(csv_path, rows)

    if args.pick:
        eligible = [r for r in results
                    if r["precision"] is not None and r["precision"] >= args.min_precision]
        if not eligible:
            best = max(results, key=lambda r: r["precision"] or 0)
            print_summary(f"NOTHING reaches precision {args.min_precision}", [
                ("best precision seen", fmt(best["precision"])),
                ("at", f"threshold={best['threshold']} margin={best['margin']} "
                       f"min_face_px={best['min_face_px']} jitters={best['jitters']}"),
                ("recall there", fmt(best["recall"])),
            ])
            print("\nDo not ship a guess. Either collect more/harder data (siblings and\n"
                  "cousins especially) or accept a lower precision bar deliberately,\n"
                  "knowing it means someone else's photo in a guest's gallery.")
        else:
            best = max(eligible, key=lambda r: (r["recall"] or 0))
            print_summary(f"Best recall at precision >= {args.min_precision}", [
                ("SNAP_MATCH_THRESHOLD", best["threshold"]),
                ("SNAP_MATCH_MARGIN", best["margin"]),
                ("SNAP_MIN_FACE_PX", best["min_face_px"]),
                ("SNAP_SELFIE_JITTERS", best["jitters"]),
                ("precision", fmt(best["precision"])),
                ("recall", fmt(best["recall"])),
                ("wrong photos per guest", best["wrong_photos_per_guest"]),
                ("maybes to ask about", best["maybe_count"]),
            ])
            write_html(out_dir, best, data_dir)
    else:
        print_table(
            ["thresh", "margin", "minpx", "jit", "precision", "recall", "wrong/guest", "maybes"],
            [[r["threshold"], r["margin"], r["min_face_px"], r["jitters"],
              fmt(r["precision"]), fmt(r["recall"]), r["wrong_photos_per_guest"], r["maybe_count"]]
             for r in results],
            title="Matching rules sweep")

    print_summary("Run", [("machine", machine_info().get("machine", "?")),
                          ("photos", len(detections)),
                          ("settings tried", len(results)),
                          ("csv", csv_path)])
    print("\nRemember: write the chosen numbers, the machine and the date into\n"
          "CLAUDE.md \"Matching facts\", and set the defaults in app/config.py.")


if __name__ == "__main__":
    main()
