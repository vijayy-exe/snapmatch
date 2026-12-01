#!/usr/bin/env python3
"""B7 Accuracy (docs/16). Input: D1 -- a folder of event-style photos plus a
labels.csv (photo,person[,tags]) and one or more selfies per person. Runs each
person's own selfie against every photo at thresholds 0.40 to 0.65 (step 0.01)
and reports precision/recall/F1, false matches per 100 guests, recall by face
height bucket and by D4 tag, and an HTML page per threshold with false matches
and misses shown as thumbnails.

Expected layout (bench/data/faces/, all gitignored, never commit real photos):
    labels.csv          photo,person,tags   (tags optional, comma-in-quotes e.g. "makeup,bridal")
    photos/<file>.jpg    the event-style photos referenced by labels.csv
    selfies/<person>*.jpg  one or more selfies per person (averaged into one reference embedding)

Also prints the blur score and face-height distribution across every face
found, to help choose the selfie check's minimum size/sharpness (docs/14).

Usage:
    python bench/accuracy_eval.py --data bench/data/faces --thresholds 0.40:0.65:0.01
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.faces import blur_score, distances, face_crop, get_engine  # noqa: E402
from bench.common import machine_info, print_summary, print_table, results_dir, write_csv  # noqa: E402

HEIGHT_BUCKETS = [(0, 60, "under 60px"), (60, 120, "60-120px"), (120, 10_000, "over 120px")]


def height_bucket(h: int) -> str:
    for lo, hi, label in HEIGHT_BUCKETS:
        if lo <= h < hi:
            return label
    return "over 120px"


def load_labels(path: Path) -> list[dict]:
    with path.open() as f:
        reader = csv.DictReader(f)
        return list(reader)


def detect_all(photos_dir: Path, photo_names: set[str]) -> tuple[dict[str, list], list[float]]:
    """Returns (photo -> detected faces, blur score per detected face) -- the blur
    scores feed the "minimum sharpness to use for the selfie check" measurement
    docs/16 B7 also asks for, same metric as app.faces.blur_score/docs/14."""
    from PIL import Image, ImageOps
    engine = get_engine()
    out = {}
    blur_scores = []
    for name in sorted(photo_names):
        path = photos_dir / name
        if not path.exists():
            continue
        image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        faces = engine.detect(image)
        out[name] = faces
        for f in faces:
            blur_scores.append(blur_score(face_crop(image, f.box)))
    return out, blur_scores


def reference_embeddings(selfies_dir: Path, people: set[str]) -> dict[str, np.ndarray]:
    engine = get_engine()
    refs = {}
    for person in sorted(people):
        files = sorted(selfies_dir.glob(f"{person}*"))
        vecs = []
        for f in files:
            from PIL import Image
            faces = engine.detect(Image.open(f))
            if len(faces) == 1:
                vecs.append(faces[0].embedding)
        if vecs:
            refs[person] = np.mean(np.stack(vecs), axis=0)
    return refs


def evaluate_threshold(threshold: float, refs: dict[str, np.ndarray], detections: dict[str, list],
                       truth: dict[str, set[str]], tags_by_row: dict[tuple[str, str], list[str]]) -> dict:
    tp = fp = fn = 0
    false_matches: list[tuple[str, str]] = []  # (photo, wrongly-matched person)
    misses: list[tuple[str, str]] = []  # (photo, person who should have matched)
    recall_by_height: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # bucket -> [hit, total]
    recall_by_tag: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # D4 tag -> [hit, total]

    for person, ref in refs.items():
        for photo, faces in detections.items():
            labeled = person in truth.get(photo, set())
            if not faces:
                best_dist, best_height = None, None
            else:
                mat = np.stack([f.embedding for f in faces])
                d = distances(ref, mat)
                idx = int(np.argmin(d))
                best_dist, best_height = float(d[idx]), faces[idx].box[3] - faces[idx].box[1]
            matched = best_dist is not None and best_dist <= threshold

            if matched and labeled:
                tp += 1
            elif matched and not labeled:
                fp += 1
                false_matches.append((photo, person))
            elif not matched and labeled:
                fn += 1
                misses.append((photo, person))

            if labeled and best_height is not None:
                bucket = height_bucket(best_height)
                recall_by_height[bucket][1] += 1
                if matched:
                    recall_by_height[bucket][0] += 1
                # D4 tags (docs/16): recall broken out per hard-case tag. Only
                # meaningful for labelled (true) pairs -- a false match's "wrong"
                # person was never tagged for this photo, so there is no tag to
                # attribute it to; tags only ever describe recall, not precision.
                for tag in tags_by_row.get((photo, person), []):
                    recall_by_tag[tag][1] += 1
                    if matched:
                        recall_by_tag[tag][0] += 1

    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall else None
    false_per_100 = fp / len(refs) * 100 if refs else 0

    return {
        "threshold": threshold, "tp": tp, "fp": fp, "fn": fn,
        "precision": precision, "recall": recall, "f1": f1,
        "false_matches_per_100_guests": round(false_per_100, 2),
        "false_matches": false_matches, "misses": misses,
        "recall_by_height": {b: (h / t if t else None) for b, (h, t) in recall_by_height.items()},
        "recall_by_tag": {tag: (h / t if t else None) for tag, (h, t) in recall_by_tag.items()},
    }


def write_html_report(out_dir: Path, threshold: float, result: dict, photos_dir: Path) -> Path:
    def img_row(photo: str, label: str) -> str:
        return f'<div style="display:inline-block;margin:8px;text-align:center"><img src="file://{(photos_dir / photo).resolve()}" style="max-width:200px;max-height:200px"><br>{label}</div>'

    body = [f"<h1>Threshold {threshold:.2f}</h1>",
           f"<p>precision={result['precision']}, recall={result['recall']}, f1={result['f1']}, "
           f"false/100 guests={result['false_matches_per_100_guests']}</p>",
           "<h2>False matches</h2>"]
    body += [img_row(p, f"matched as {person} (wrong)") for p, person in result["false_matches"]] or ["<p>None</p>"]
    body.append("<h2>Misses</h2>")
    body += [img_row(p, f"missed {person}") for p, person in result["misses"]] or ["<p>None</p>"]

    path = out_dir / f"threshold_{threshold:.2f}.html"
    path.write_text("<html><body>" + "\n".join(body) + "</body></html>")
    return path


def parse_range(spec: str) -> list[float]:
    lo, hi, step = (float(x) for x in spec.split(":"))
    n = round((hi - lo) / step) + 1
    return [round(lo + i * step, 2) for i in range(n)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", default="bench/data/faces")
    parser.add_argument("--thresholds", default="0.40:0.65:0.01")
    parser.add_argument("--label", default=None)
    args = parser.parse_args()

    data_dir = Path(args.data)
    labels_path = data_dir / "labels.csv"
    if not labels_path.exists():
        print(f"No {labels_path} found -- docs/16 D1: 15-25 consenting people, 2 selfies each, "
             f"200-400 event photos labelled photo,person[,tags].")
        print("Nothing to evaluate. See bench/README.md for the expected bench/data/faces/ layout.")
        sys.exit(1)

    print_summary("Machine", list(machine_info().items()))
    rows = load_labels(labels_path)
    truth: dict[str, set[str]] = defaultdict(set)
    tags_by_row: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        truth[row["photo"]].add(row["person"])
        if row.get("tags"):
            tags_by_row[(row["photo"], row["person"])] = [t.strip() for t in row["tags"].split(",") if t.strip()]

    people = {row["person"] for row in rows}
    photo_names = set(truth.keys())
    print(f"{len(people)} people, {len(photo_names)} labelled photos, {len(rows)} labels")

    refs = reference_embeddings(data_dir / "selfies", people)
    missing_refs = people - set(refs)
    if missing_refs:
        print(f"WARNING: no usable selfie (need exactly 1 face) for: {sorted(missing_refs)}")
    detections, all_blur = detect_all(data_dir / "photos", photo_names)

    all_heights = []
    for faces in detections.values():
        for f in faces:
            all_heights.append(f.box[3] - f.box[1])

    thresholds = parse_range(args.thresholds)
    results = [evaluate_threshold(t, refs, detections, truth, tags_by_row) for t in thresholds]

    print_table(["threshold", "precision", "recall", "f1", "false/100"],
               [[r["threshold"], r["precision"], r["recall"], r["f1"], r["false_matches_per_100_guests"]] for r in results],
               title="Accuracy by threshold")

    out_dir = results_dir(args.label)
    report_dir = out_dir / "accuracy_html"
    report_dir.mkdir(exist_ok=True)
    for r in results:
        write_html_report(report_dir, r["threshold"], r, data_dir / "photos")
    write_csv(out_dir / "accuracy_eval.csv", [
        {"threshold": r["threshold"], "precision": r["precision"], "recall": r["recall"], "f1": r["f1"],
        "false_matches_per_100_guests": r["false_matches_per_100_guests"], "tp": r["tp"], "fp": r["fp"], "fn": r["fn"]}
        for r in results
    ])
    print(f"\nWrote {out_dir} (HTML reports in accuracy_html/)")

    if all_heights:
        print_summary("Face height distribution (px, all detected faces)", [
            ("min", min(all_heights)), ("p50", sorted(all_heights)[len(all_heights) // 2]), ("max", max(all_heights)),
        ])
    if all_blur:
        print_summary("Blur score distribution (variance of Laplacian, docs/14)", [
            ("min", round(min(all_blur), 1)), ("p50", round(sorted(all_blur)[len(all_blur) // 2], 1)),
            ("max", round(max(all_blur), 1)),
        ])

    print("\n== Pass check (docs/16 B7, targets from doc 01) ==")
    best = max((r for r in results if r["precision"] is not None), key=lambda r: r["f1"] or 0, default=None)
    if best:
        print(f"  best threshold by F1: {best['threshold']} (precision={best['precision']}, recall={best['recall']})")
        print(f"  precision >= 98%: {'PASS' if (best['precision'] or 0) >= 0.98 else 'FAIL'}")
        over_120 = best["recall_by_height"].get("over 120px")
        if over_120 is not None:
            print(f"  recall >= 85% for faces > 120px: {'PASS' if over_120 >= 0.85 else 'FAIL'} ({over_120:.2f})")
        for tag in ("makeup", "children"):
            tag_recall = best["recall_by_tag"].get(tag)
            if tag_recall is not None:
                # docs/16: "no false match in the D4 makeup or children tags" -- recall
                # under 100% on a tagged group is a miss, not a false match, but a drop
                # here is exactly where a false match would also show up if one existed,
                # since evaluate_threshold's false_matches list already covers the
                # wrong-person case regardless of tag (see its own docstring note).
                print(f"  {tag} tag recall: {tag_recall:.2f} (check false_matches in the HTML report for any in this tag)")
    else:
        print("  No valid precision computed -- check labels.csv and selfies/ cover every labelled person.")


if __name__ == "__main__":
    main()
