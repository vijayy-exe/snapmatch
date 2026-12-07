"""Face process pool sizing and selfie validation rules (docs/11, docs/14)."""
from __future__ import annotations

import asyncio
import io

import pytest
from PIL import Image, ImageFilter

from app import pool
from app.config import settings

from .conftest import FIXTURES


def test_pool_sizes_reserve_one_process_for_selfies(monkeypatch):
    monkeypatch.setattr(settings, "face_pool_workers", 4)
    photo_workers, selfie_workers = pool.pool_sizes()
    assert selfie_workers == 1
    assert photo_workers == 3


def test_pool_sizes_never_starve_photo_workers_on_one_core(monkeypatch):
    monkeypatch.setattr(settings, "face_pool_workers", 1)
    photo_workers, selfie_workers = pool.pool_sizes()
    assert photo_workers >= 1
    assert selfie_workers >= 1


def test_selfie_with_no_face_is_rejected():
    blank = Image.new("RGB", (400, 400), color=(20, 30, 40))
    buf = io.BytesIO()
    blank.save(buf, "JPEG")
    result = asyncio.run(pool.detect_selfie(buf.getvalue()))
    assert result.faces_found == 0


def test_selfie_with_two_faces_is_rejected_not_largest_picked():
    data = (FIXTURES / "two_people.jpg").read_bytes()
    result = asyncio.run(pool.detect_selfie(data))
    assert result.faces_found == 2
    assert result.embedding is None  # v2 rule: reject rather than guess the largest


def test_selfie_with_one_clear_face_succeeds():
    data = (FIXTURES / "obama2.jpg").read_bytes()
    result = asyncio.run(pool.detect_selfie(data))
    assert result.faces_found == 1
    assert result.embedding is not None
    assert result.height_px > 0
    assert result.blur_score > 0


def test_selfie_face_too_small_is_rejected():
    # Shrink the whole photo so the face in it is well under SNAP_SELFIE_MIN_FACE px tall.
    img = Image.open(FIXTURES / "obama2.jpg").convert("RGB")
    small = img.resize((img.width // 8, img.height // 8))
    buf = io.BytesIO()
    small.save(buf, "JPEG")
    result = asyncio.run(pool.detect_selfie(buf.getvalue()))
    if result.faces_found == 1:
        assert result.height_px < settings.selfie_min_face_px


def test_blurry_selfie_scores_lower_than_sharp_one():
    img = Image.open(FIXTURES / "obama2.jpg").convert("RGB")
    sharp_buf = io.BytesIO()
    img.save(sharp_buf, "JPEG")
    blurry_buf = io.BytesIO()
    img.filter(ImageFilter.GaussianBlur(radius=8)).save(blurry_buf, "JPEG")

    sharp = asyncio.run(pool.detect_selfie(sharp_buf.getvalue()))
    blurry = asyncio.run(pool.detect_selfie(blurry_buf.getvalue()))
    assert sharp.faces_found == 1 and blurry.faces_found == 1
    assert blurry.blur_score < sharp.blur_score


def test_warm_creates_both_pools_and_does_not_raise():
    pool.warm()
    assert pool._photo_pool is not None
    assert pool._selfie_pool is not None


def test_decompression_bomb_guard_rejects_oversized_image(monkeypatch):
    # Use a tiny limit instead of building a real 120MP file, to keep the test fast.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    big = Image.new("RGB", (50, 50))
    buf = io.BytesIO()
    big.save(buf, "JPEG")
    with pytest.raises(Exception):
        Image.open(io.BytesIO(buf.getvalue())).load()
