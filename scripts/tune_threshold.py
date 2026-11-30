"""Find a good match threshold for one event, using labelled selfies and real event photos.

Usage:
    python scripts/tune_threshold.py --selfies relatives/ --photos family_photos/ --out report/

relatives/ is a folder of selfies, one person each, file name = person name
(amma.jpg, periappa.jpg, ...). family_photos/ is a folder of real event photos
(recursive). This writes, under --out:

    distances.csv          every (person, photo) pair with the closest face distance
    labels_template.csv     the same, sorted for eyeballing, with a blank "false_match"
                            column to fill in by hand after looking at the reports
    thumbs/                 shared thumbnail cache used by every report
    report_0.40.html ...    one HTML page per threshold (0.40 to 0.65, step 0.01):
                            each person's matched thumbnails at that threshold
    summary.html             one table: matches per threshold, per person and overall

Fill in labels_template.csv's false_match column (1 for a wrong match, 0 or blank for
correct) after looking at the per-threshold reports, save it as labels.csv, then re-run
with --labels report/labels.csv to get a recommended threshold: the highest one with
zero false matches in your labels.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.faces import get_engine  # noqa: E402

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
THUMB_SIDE = 240


def thresholds() -> list[float]:
    return [round(0.40 + 0.01 * i, 2) for i in range(26)]  # 0.40 .. 0.65 inclusive


def find_images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS)


def load_selfies(folder: Path) -> dict[str, "app.faces.DetectedFace"]:  # noqa: F821
    engine = get_engine()
    people = {}
    for path in find_images(folder):
        faces = engine.detect(Image.open(path))
        if not faces:
            print(f"  no face found in selfie {path.name}, skipping", file=sys.stderr)
            continue
        people[path.stem] = max(faces, key=lambda f: f.area)
    return people


def index_photos(folder: Path) -> dict[Path, list]:
    engine = get_engine()
    indexed = {}
    paths = find_images(folder)
    for i, path in enumerate(paths, 1):
        try:
            indexed[path] = engine.detect(Image.open(path))
        except Exception as exc:  # noqa: BLE001
            print(f"  could not read {path}: {exc}", file=sys.stderr)
            continue
        if i % 50 == 0 or i == len(paths):
            print(f"  indexed {i}/{len(paths)} photos")
    return indexed


def make_thumbnail(photo_path: Path, thumbs_dir: Path) -> str:
    key = f"{abs(hash(str(photo_path)))}.jpg"
    out = thumbs_dir / key
    if not out.exists():
        img = Image.open(photo_path).convert("RGB")
        img.thumbnail((THUMB_SIDE, THUMB_SIDE))
        img.save(out, "JPEG", quality=80)
    return key


def main() -> None:
    import numpy as np

    from app.faces import distances as face_distances
    from app.faces import to_bytes

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--selfies", required=True, type=Path)
    parser.add_argument("--photos", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--labels", type=Path, help="a labels CSV (from labels_template.csv) to get a recommendation")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    thumbs_dir = args.out / "thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    print("Reading selfies...")
    people = load_selfies(args.selfies)
    if not people:
        print("No usable selfies found.", file=sys.stderr)
        sys.exit(1)
    print(f"  {len(people)} people: {', '.join(sorted(people))}")

    print("Indexing event photos (this is the slow part, one time only)...")
    indexed = index_photos(args.photos)

    print("Computing distances and building thumbnails...")
    # rows: person -> list of (photo_path, distance, thumb_key), sorted by distance
    rows: dict[str, list[tuple[Path, float, str]]] = {name: [] for name in people}
    for photo_path, faces in indexed.items():
        if not faces:
            continue
        thumb_key = None
        face_matrix = np.stack([f.embedding for f in faces])
        for name, selfie_face in people.items():
            d = face_distances(selfie_face.embedding, face_matrix)
            best = float(d.min())
            if thumb_key is None:
                thumb_key = make_thumbnail(photo_path, thumbs_dir)
            rows[name].append((photo_path, best, thumb_key))
    for name in rows:
        rows[name].sort(key=lambda r: r[1])

    # distances.csv + labels_template.csv
    distances_csv = args.out / "distances.csv"
    labels_csv = args.out / "labels_template.csv"
    with open(distances_csv, "w", newline="") as f1, open(labels_csv, "w", newline="") as f2:
        w1 = csv.writer(f1)
        w2 = csv.writer(f2)
        w1.writerow(["person", "photo", "distance"])
        w2.writerow(["person", "photo", "distance", "false_match"])
        for name, entries in rows.items():
            for photo_path, dist, _ in entries:
                w1.writerow([name, photo_path.name, f"{dist:.4f}"])
                w2.writerow([name, photo_path.name, f"{dist:.4f}", ""])
    print(f"Wrote {distances_csv}")
    print(f"Wrote {labels_csv} -- fill in false_match (1/0) after eyeballing the reports, save as labels.csv")

    # per-threshold HTML reports
    summary_rows = []
    for t in thresholds():
        matched_counts = {}
        html = [f"<!doctype html><html><head><meta charset='utf-8'><title>Threshold {t:.2f}</title>",
               "<style>body{font-family:system-ui,sans-serif;margin:20px}",
               "h2{margin-top:30px}.grid{display:flex;flex-wrap:wrap;gap:10px}",
               ".item{text-align:center;font-size:12px;width:120px}img{width:120px;height:120px;object-fit:cover;border-radius:6px}",
               "</style></head><body>", f"<h1>Threshold {t:.2f}</h1>"]
        total_matched = 0
        for name, entries in rows.items():
            matched = [e for e in entries if e[1] <= t]
            matched_counts[name] = len(matched)
            total_matched += len(matched)
            html.append(f"<h2>{name} &mdash; {len(matched)} matched</h2><div class='grid'>")
            for photo_path, dist, thumb_key in matched:
                html.append(f"<div class='item'><img src='thumbs/{thumb_key}' alt=''><br>{photo_path.name}<br>{dist:.3f}</div>")
            html.append("</div>")
        html.append("</body></html>")
        (args.out / f"report_{t:.2f}.html").write_text("\n".join(html))
        summary_rows.append((t, matched_counts, total_matched))

    # summary.html
    names = sorted(people)
    html = ["<!doctype html><html><head><meta charset='utf-8'><title>Threshold summary</title>",
           "<style>body{font-family:system-ui,sans-serif;margin:20px}table{border-collapse:collapse}",
           "td,th{padding:4px 10px;border-bottom:1px solid #ddd;text-align:right}th{text-align:left}",
           "</style></head><body><h1>Matches per threshold</h1><table>",
           "<tr><th>Threshold</th>" + "".join(f"<th>{n}</th>" for n in names) + "<th>Total</th><th>Report</th></tr>"]
    for t, counts, total in summary_rows:
        cells = "".join(f"<td>{counts[n]}</td>" for n in names)
        html.append(f"<tr><td>{t:.2f}</td>{cells}<td>{total}</td>"
                   f"<td><a href='report_{t:.2f}.html'>view</a></td></tr>")
    html.append("</table></body></html>")
    (args.out / "summary.html").write_text("\n".join(html))
    print(f"Wrote {args.out / 'summary.html'} and one report_<threshold>.html per threshold")

    if args.labels:
        print(f"\nReading labels from {args.labels}...")
        false_matches_by_key = set()
        with open(args.labels, newline="") as f:
            for row in csv.DictReader(f):
                if (row.get("false_match") or "").strip() in ("1", "true", "yes"):
                    false_matches_by_key.add((row["person"], row["photo"]))
        if not false_matches_by_key:
            print("No rows marked false_match=1 -- nothing to avoid, recommending the lowest (strictest) threshold"
                 " tested, 0.40, since it had no labelled false matches either.")
        best = None
        for t, _, _ in summary_rows:
            # a false match counts against a threshold if its distance is <= t
            bad = 0
            for name, entries in rows.items():
                for photo_path, dist, _ in entries:
                    if dist <= t and (name, photo_path.name) in false_matches_by_key:
                        bad += 1
            if bad == 0:
                best = t  # keep going; thresholds are tested lowest to highest, we want the highest clean one
        if best is not None:
            print(f"Recommended threshold: {best:.2f} (highest tested threshold with no labelled false matches)")
        else:
            print("Every tested threshold includes at least one labelled false match -- "
                 "try a threshold below 0.40, or review your labels.")


if __name__ == "__main__":
    main()
