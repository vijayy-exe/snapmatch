"""Photos uploaded as HEIC (iPhone's default format) must be accepted and processed like any JPEG."""
from __future__ import annotations

import io

import pillow_heif
from PIL import Image

from app import matching, storage
from app.db import Photo

from .conftest import FIXTURES, make_event, make_photographer


def _heic_bytes(source_jpeg: str) -> bytes:
    img = Image.open(FIXTURES / source_jpeg).convert("RGB")
    heif = pillow_heif.from_pillow(img)
    buf = io.BytesIO()
    heif.save(buf, quality=90)
    return buf.getvalue()


def test_heic_upload_is_saved_and_matched(db):
    owner = make_photographer(db, "heic-owner@test.com")
    event = make_event(db, owner)

    key, w, h = storage.save_photo(event.id, _heic_bytes("obama.jpg"))
    photo = Photo(event_id=event.id, original_name="selfie.heic", storage_key=key, width=w, height=h)
    db.add(photo)
    db.commit()

    matching.process_pending(db)
    db.refresh(photo)
    assert photo.status == "done"
    assert photo.face_count >= 1
    # the files stored on disk are always plain JPEG, regardless of the upload format
    assert storage.photo_path(event.id, key, "original").read_bytes()[:3] == b"\xff\xd8\xff"
