"""Local file storage. Each photo gets original.jpg, web.jpg (2048px) and thumb.jpg (480px).
Swap for S3 in production: keep the same three keys per photo."""
from __future__ import annotations

import io
import shutil
import uuid
from pathlib import Path

from PIL import Image, ImageOps

from .config import settings

SIZES = {"web": 2048, "thumb": 480}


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
    for name, side in SIZES.items():
        copy = img.copy()
        copy.thumbnail((side, side))
        copy.save(folder / f"{name}.jpg", "JPEG", quality=85)
    return key, img.width, img.height


def photo_path(event_id: int, key: str, variant: str = "web") -> Path:
    if variant not in ("original", "web", "thumb"):
        raise ValueError(variant)
    return event_dir(event_id) / key / f"{variant}.jpg"


def delete_photo(event_id: int, key: str) -> None:
    shutil.rmtree(event_dir(event_id) / key, ignore_errors=True)


def delete_event(event_id: int) -> None:
    shutil.rmtree(event_dir(event_id), ignore_errors=True)


def dhash(img: Image.Image, hash_size: int = 8) -> str:
    """Difference hash: a cheap perceptual fingerprint for catching duplicate guest uploads
    (the same photo forwarded by two guests on WhatsApp). Compare with hamming_distance;
    BUILD_PLAN task 6 treats distance <= 6 as "the same photo"."""
    small = img.convert("L").resize((hash_size + 1, hash_size), Image.LANCZOS)
    # get_flattened_data() is the non-deprecated replacement for getdata() on newer Pillow
    # (requirements.txt only pins pillow>=10.0, which may not have it yet).
    pixels = list(small.get_flattened_data()) if hasattr(small, "get_flattened_data") else list(small.getdata())
    bits = 0
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | int(pixels[offset + col] < pixels[offset + col + 1])
    return format(bits, f"0{hash_size * hash_size // 4}x")


def hamming_distance(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")
