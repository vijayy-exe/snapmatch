"""Local file storage. Each photo gets original.jpg, web.jpg and thumb.jpg.
Swap for S3 in production: keep the same three keys per photo."""
from __future__ import annotations

import io
import shutil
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


def save_photo(event_id: int, data: bytes) -> tuple[str, int, int]:
    """Validate and store an upload. Returns (storage_key, width, height). Raises ValueError if not an image."""
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Not a readable image") from exc
    key = uuid.uuid4().hex
    folder = event_dir(event_id) / key
    folder.mkdir(parents=True, exist_ok=True)
    img.save(folder / "original.jpg", "JPEG", quality=95)
    _write_variants(img, folder)
    return key, img.width, img.height


def _write_variants(img: Image.Image, folder: Path) -> None:
    quality = {"web": WEB_QUALITY, "thumb": THUMB_QUALITY}
    for name, side in SIZES.items():
        copy = img.copy()
        copy.thumbnail((side, side))
        copy.save(folder / f"{name}.jpg", "JPEG", quality=quality[name])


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


def delete_event(event_id: int) -> None:
    shutil.rmtree(event_dir(event_id), ignore_errors=True)
