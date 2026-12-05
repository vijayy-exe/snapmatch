"""Download the two dlib model files into models/, skipping files already there.

Source: face_recognition_models 0.3.0 source tarball on PyPI, which bundles
shape_predictor_5_face_landmarks.dat and dlib_face_recognition_resnet_model_v1.dat.
"""
from __future__ import annotations

import io
import json
import ssl
import sys
import tarfile
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
MODELS_DIR = BASE_DIR / "models"

PYPI_JSON_URL = "https://pypi.org/pypi/face-recognition-models/0.3.0/json"
WANTED = {
    "shape_predictor_5_face_landmarks.dat",
    "dlib_face_recognition_resnet_model_v1.dat",
}


def _ssl_context() -> ssl.SSLContext:
    # Some Python.org builds on macOS ship with no trusted CA bundle wired up.
    # Fall back to certifi's bundle if it is installed.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def find_sdist_url() -> str:
    with urllib.request.urlopen(PYPI_JSON_URL, timeout=30, context=_ssl_context()) as resp:
        meta = json.loads(resp.read().decode())
    for entry in meta.get("urls", []):
        if entry.get("packagetype") == "sdist":
            return entry["url"]
    raise RuntimeError("No sdist found for face-recognition-models 0.3.0")


def main() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    missing = [name for name in WANTED if not (MODELS_DIR / name).exists()]
    if not missing:
        print("Models already present in", MODELS_DIR)
        return

    url = find_sdist_url()
    print("Downloading", url)
    with urllib.request.urlopen(url, timeout=60, context=_ssl_context()) as resp:
        data = resp.read()

    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            name = Path(member.name).name
            if name in WANTED and member.isfile():
                target = MODELS_DIR / name
                if target.exists():
                    continue
                extracted = tar.extractfile(member)
                if extracted is None:
                    continue
                target.write_bytes(extracted.read())
                print("Wrote", target)

    still_missing = [name for name in WANTED if not (MODELS_DIR / name).exists()]
    if still_missing:
        print("Could not find in the tarball:", still_missing, file=sys.stderr)
        sys.exit(1)
    print("Done.")


if __name__ == "__main__":
    main()
