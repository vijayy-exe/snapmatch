"""Photos as phones make them (step 4, 24 Dec 2026): iPhone HEIC, sideways photos that
rely on the EXIF orientation tag, and very large photos."""
from __future__ import annotations

import io
import shutil
import subprocess

import pytest
from PIL import Image

from app import storage
from app.faces import get_engine

from .conftest import FIXTURES, make_event

needs_sips = pytest.mark.skipif(not shutil.which("sips"), reason="HEIC is read with macOS sips")


def _heic(tmp_path, source="obama.jpg") -> bytes:
    out = tmp_path / "photo.heic"
    subprocess.run(["sips", "-s", "format", "heic", str(FIXTURES / source), "--out", str(out)],
                   capture_output=True, check=True)
    return out.read_bytes()


@needs_sips
def test_iphone_heic_photo_is_stored_as_jpeg_and_faces_are_found(db, tmp_path):
    event = make_event(db)
    data = _heic(tmp_path)
    assert storage.is_heif(data)
    key, w, h, sha1 = storage.save_photo(event.id, data)
    original = storage.event_dir(event.id) / key / "original.jpg"
    with Image.open(original) as img:
        assert img.format == "JPEG" and img.size == (w, h)
    assert get_engine().detect_bytes(original.read_bytes()), "the face in the HEIC photo was not found"
    assert sha1 == storage.sha1_of(data)  # re-importing the same HEIC file is still a duplicate


def test_jpeg_is_not_mistaken_for_heic():
    assert not storage.is_heif((FIXTURES / "obama.jpg").read_bytes())


@needs_sips
def test_broken_heic_is_refused_not_crashed(db, tmp_path):
    event = make_event(db)
    data = _heic(tmp_path)[:300]
    with pytest.raises(ValueError):
        storage.save_photo(event.id, data)


def test_sideways_phone_photo_is_stored_upright(db):
    event = make_event(db)
    src = Image.open(FIXTURES / "obama.jpg").convert("RGB")
    # A phone held upright stores the pixels sideways and says "rotate 90" in EXIF (6).
    sideways = src.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[0x0112] = 6
    buf = io.BytesIO()
    sideways.save(buf, "JPEG", exif=exif.tobytes())
    key, w, h, _ = storage.save_photo(event.id, buf.getvalue())
    assert (w, h) == src.size
    with Image.open(storage.event_dir(event.id) / key / "original.jpg") as img:
        assert 0x0112 not in img.getexif()


def test_very_large_photo_is_capped(db):
    event = make_event(db)
    big = Image.new("RGB", (8000, 6000), (120, 110, 100))
    buf = io.BytesIO()
    big.save(buf, "JPEG", quality=70)
    key, w, h, _ = storage.save_photo(event.id, buf.getvalue())
    from app.config import settings
    if settings.original_max_side:
        assert max(w, h) <= settings.original_max_side
