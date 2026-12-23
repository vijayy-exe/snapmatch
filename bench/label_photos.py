#!/usr/bin/env python3
"""Say who is in each test photo, by ticking names (docs/19 "Measuring").

    python bench/label_photos.py                       # uses bench/data/small

Put the files here first (gitignored, never commit photos of real people):

    bench/data/small/selfies/<person>/1.jpg 2.jpg 3.jpg    one folder per person
    bench/data/small/photos/*.jpg                          the event photos

A page opens in the browser. Tick everyone you can see in the photo, then press Return for
the next one. Number keys tick names. Every change is saved to labels.csv at once, so you can
stop and carry on later. Then run:

    python bench/rules_eval.py --pick --min-precision 0.98

The page is served on this computer only (127.0.0.1) and nothing is sent anywhere.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageOps

KINDS = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


def read_labels(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {row["photo"]: [p for p in (row.get("people") or "").split(";") if p] for row in csv.DictReader(f)}


def write_labels(path: Path, labels: dict[str, list[str]]) -> None:
    """A photo that is listed with nobody means "looked at, none of these people"."""
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["photo", "people"])
        for photo in sorted(labels):
            out.writerow([photo, ";".join(sorted(labels[photo]))])
    tmp.replace(path)


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Who is in this photo?</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{margin:0;height:100vh;display:grid;grid-template-columns:1fr 320px;background:#12110F;color:#F4F0EA;font:16px/1.5 system-ui,sans-serif}
#photo{width:100%;height:100vh;object-fit:contain}
aside{padding:24px;overflow:auto;background:#1C1A18}
h1{font:500 24px Georgia,serif;margin:0 0 4px} p{color:#B0A89E;margin:0 0 20px}
label{display:flex;align-items:center;gap:12px;padding:8px 0;border-top:1px solid #35312C;cursor:pointer}
label img{width:52px;height:52px;border-radius:50%;object-fit:cover} label span{flex:1} kbd{color:#B0A89E}
input{width:22px;height:22px;accent-color:#D9B08C}
button{min-height:44px;padding:0 18px;border:0;border-radius:10px;background:#F4F0EA;color:#12110F;font:600 15px system-ui;margin:20px 8px 0 0;cursor:pointer}
button.quiet{background:#35312C;color:inherit}
</style>
<img id="photo" alt=""><aside><h1>Who is in this photo?</h1><p id="where"></p><div id="names"></div>
<button id="next">Next</button><button id="back" class="quiet">Back</button></aside>
<script>
const D = __DATA__; const $ = (id) => document.getElementById(id);
let at = Math.max(0, D.photos.findIndex((p) => !(p in D.labels)));
D.people.forEach((name, i) => {
  const row = document.createElement("label");
  const face = new Image(); face.src = "/face?person=" + encodeURIComponent(name);
  const text = document.createElement("span"); text.textContent = name;
  const key = document.createElement("kbd"); key.textContent = i < 9 ? i + 1 : "";
  const box = document.createElement("input"); box.type = "checkbox"; box.value = name; box.onchange = save;
  row.append(face, text, key, box); $("names").append(row);
});
const boxes = [...document.querySelectorAll("input")];
function show() {
  const p = D.photos[at];
  $("photo").src = "/photo?name=" + encodeURIComponent(p);
  $("where").textContent = `Photo ${at + 1} of ${D.photos.length}. Done: ${Object.keys(D.labels).length}`;
  boxes.forEach((b) => { b.checked = (D.labels[p] || []).includes(b.value); });
}
async function save() {
  const p = D.photos[at];
  const people = boxes.filter((b) => b.checked).map((b) => b.value);
  const res = await fetch("/save", { method: "POST", body: JSON.stringify({ photo: p, people }) }).catch(() => null);
  if (!res || !res.ok) { alert("Not saved. Is label_photos.py still running?"); return false; }
  D.labels[p] = people; return true;
}
async function move(by) { if (await save()) { at = Math.min(D.photos.length - 1, Math.max(0, at + by)); show(); } }
$("next").onclick = () => move(1); $("back").onclick = () => move(-1);
document.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === "ArrowRight") { e.preventDefault(); move(1); }
  if (e.key === "ArrowLeft") move(-1);
  const b = boxes[Number(e.key) - 1]; if (b) { b.checked = !b.checked; save(); }
});
show();
</script></html>"""


def make_server(data: Path, port: int = 0) -> ThreadingHTTPServer:
    photos = sorted(p.name for p in (data / "photos").iterdir() if p.suffix.lower() in KINDS)
    people = sorted(p.name for p in (data / "selfies").iterdir() if p.is_dir())
    labels_path = data / "labels.csv"
    labels = read_labels(labels_path)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _send(self, body: bytes, kind: str, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _picture(self, path: Path, side: int) -> None:
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                img.thumbnail((side, side))
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=85)
            self._send(buf.getvalue(), "image/jpeg")

        def do_GET(self) -> None:
            url = urlparse(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/":
                data_json = json.dumps({"photos": photos, "people": people, "labels": labels}).replace("<", "\\u003c")
                return self._send(PAGE.replace("__DATA__", data_json).encode(), "text/html; charset=utf-8")
            if url.path == "/photo" and query.get("name") in photos:
                return self._picture(data / "photos" / query["name"], 1800)
            if url.path == "/face" and query.get("person") in people:
                faces = sorted(p for p in (data / "selfies" / query["person"]).iterdir() if p.suffix.lower() in KINDS)
                if faces:
                    return self._picture(faces[0], 160)
            self._send(b"Not found", "text/plain", 404)

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            if body.get("photo") not in photos or not set(body.get("people", [])) <= set(people):
                return self._send(b"{}", "application/json", 400)
            with lock:
                labels[body["photo"]] = body["people"]
                write_labels(labels_path, labels)
            self._send(b"{}", "application/json")

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=Path("bench/data/small"))
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    for part in ("photos", "selfies"):
        if not (args.data / part).is_dir() or not any((args.data / part).iterdir()):
            raise SystemExit(f"Nothing in {args.data / part} yet. See the top of this file for what goes where.")
    server = make_server(args.data, args.port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Open {url}\nEvery tick is saved to {args.data / 'labels.csv'}. Press Ctrl+C when you are done.")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nSaved.")


if __name__ == "__main__":
    main()
