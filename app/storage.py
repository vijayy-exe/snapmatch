"""Local file storage. Each photo gets original.jpg, web.jpg and thumb.jpg.
Swap for S3 in production: keep the same three keys per photo."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .config import settings

# docs/14 "Image sizes": thumb 400px long side for the grid, web 1600px long side
# for the viewer and phone-size zip. (Was 480/2048 before T5's feed/gallery work.)
SIZES = {"web": 1600, "thumb": 400}
WEB_QUALITY = 82
THUMB_QUALITY = 75


def event_dir(event_id: int) -> Path:
    return settings.photos_dir / str(event_id)


def sha1_of(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def _save_jpeg(img: Image.Image, path: Path, quality: int) -> None:
    """Write to a temporary name, then rename: a crash mid-write never leaves a cut-off
    photo under the real name (24 Dec 2026)."""
    tmp = path.with_name(f".{path.name}.tmp")
    img.save(tmp, "JPEG", quality=quality)
    os.replace(tmp, path)


def _write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def is_heif(data: bytes) -> bool:
    """iPhone photos (HEIC). Pillow cannot read them by itself."""
    return len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in HEIF_BRANDS


def heif_to_jpeg(data: bytes) -> bytes | None:
    """Turn an iPhone HEIC photo into JPEG bytes with macOS's own converter (sips), so no
    extra library (the pillow-heif wheels bundle the GPL x265 encoder). Found 24 Dec 2026:
    HEIC was offered in the upload screens but every HEIC file failed. Only for event and
    guest photos, which are stored anyway, never for a selfie (those are never written to
    disk; the guest's browser turns a selfie into JPEG first). None where sips is missing
    (not a Mac) or the file is broken."""
    sips = shutil.which("sips") or ("/usr/bin/sips" if Path("/usr/bin/sips").exists() else None)
    if not sips:
        return None
    with tempfile.TemporaryDirectory(prefix="snap-heic-") as tmp:
        src, dst = Path(tmp) / "in.heic", Path(tmp) / "out.jpg"
        src.write_bytes(data)
        try:
            subprocess.run([sips, "-s", "format", "jpeg", "-s", "formatOptions", "95", str(src), "--out", str(dst)],
                           capture_output=True, timeout=60, check=True)
            return dst.read_bytes()
        except (subprocess.SubprocessError, OSError):
            return None


def save_photo(event_id: int, data: bytes) -> tuple[str, int, int, str]:
    """Validate and store an upload. Returns (storage_key, width, height, sha1).
    Raises ValueError if not an image. sha1 is of the raw uploaded bytes (not the
    re-encoded JPEG), so re-importing the exact same file -- the O5 "Import from
    folder"/"Watch a folder" dedupe key (docs/13) -- always matches even though the
    stored original gets re-saved as JPEG q95 regardless of the source format."""
    if is_heif(data):
        data_to_read = heif_to_jpeg(data)
        if data_to_read is None:
            raise ValueError("Not a readable image")
    else:
        data_to_read = data
    try:
        img = Image.open(io.BytesIO(data_to_read))
        img.verify()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data_to_read))).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Not a readable image") from exc
    key = uuid.uuid4().hex
    folder = event_dir(event_id) / key
    folder.mkdir(parents=True, exist_ok=True)
    # The stored "original" is capped (settings.original_max_side) unless that is
    # set to 0. At a wedding's scale this is the difference between 32.5 GB and
    # 5.6 GB for 4,000 photos, on a laptop that has to survive the whole day. It
    # costs matching nothing -- detection downsamples to max_detect_side (2000)
    # regardless -- and the photographer still holds the true originals.
    if settings.original_max_side:
        img.thumbnail((settings.original_max_side, settings.original_max_side))
    _save_jpeg(img, folder / "original.jpg", settings.original_quality)
    _write_variants(img, folder)
    # Deliberately the *stored* dimensions, not the uploaded ones: face boxes are
    # recorded in the coordinate space of the image that gets detected, which is
    # this file, and the face-crop route scales boxes by web.width / photo.width.
    # Reporting the pre-cap size here would silently skew every crop.
    return key, img.width, img.height, sha1_of(data)


def _write_variants(img: Image.Image, folder: Path) -> None:
    quality = {"web": WEB_QUALITY, "thumb": THUMB_QUALITY}
    for name, side in SIZES.items():
        copy = img.copy()
        copy.thumbnail((side, side))
        _save_jpeg(copy, folder / f"{name}.jpg", quality[name])


def regenerate_variants(event_id: int, key: str) -> None:
    """Re-derive web/thumb from the stored original at the current SIZES -- the one
    off command docs/14 asks for after a size change (480/2048 -> 400/1600, T5)."""
    folder = event_dir(event_id) / key
    img = Image.open(folder / "original.jpg").convert("RGB")
    _write_variants(img, folder)


def photo_path(event_id: int, key: str, variant: str = "web") -> Path:
    if variant not in ("original", "web", "thumb"):
        raise ValueError(variant)
    return event_dir(event_id) / key / f"{variant}.jpg"


def delete_photo(event_id: int, key: str) -> None:
    shutil.rmtree(event_dir(event_id) / key, ignore_errors=True)


def write_photo_variant(event_id: int, key: str, variant: str, data: bytes) -> None:
    """Writes a variant file directly, bypassing save_photo's own validate/re-encode/
    key-generation -- used by app.export_import on import, where the storage_key and
    JPEG bytes both already came from a trusted export zip and must land at the
    exact key the imported Photo row references."""
    path = photo_path(event_id, key, variant)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_bytes(path, data)


def dir_size_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def delete_event(event_id: int) -> int:
    """Returns bytes freed (docs/15 "Delete event ... confirms the disk space freed")."""
    folder = event_dir(event_id)
    freed = dir_size_bytes(folder)
    shutil.rmtree(folder, ignore_errors=True)
    return freed


# ---------- branding assets (O3 "Look": cover photo, logo) ----------
BRANDING_NAMES = ("cover", "logo")


def _save_resized_jpeg(data: bytes, path: Path, max_size: int = 1600, quality: int = 88) -> None:
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Not a readable image") from exc
    img.thumbnail((max_size, max_size))
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_jpeg(img, path, quality)


def save_branding_image(event_id: int, name: str, data: bytes) -> None:
    if name not in BRANDING_NAMES:
        raise ValueError(name)
    _save_resized_jpeg(data, branding_path(event_id, name))


def branding_path(event_id: int, name: str) -> Path:
    if name not in BRANDING_NAMES:
        raise ValueError(name)
    return event_dir(event_id) / "branding" / f"{name}.jpg"


# ---------- organiser studio defaults (docs/13 O1 "First run" step 2) ----------
def organiser_logo_path() -> Path:
    return settings.data_dir / "organiser" / "logo.jpg"


def save_organiser_logo(data: bytes) -> None:
    _save_resized_jpeg(data, organiser_logo_path())
