"""A selfie with no face must show an error and never touch disk."""
from __future__ import annotations

import io

from PIL import Image

from app.config import settings

from .conftest import make_event, make_photographer


def _blank_jpeg() -> bytes:
    img = Image.new("RGB", (200, 200), color=(10, 20, 30))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def _files_under_data() -> set[str]:
    if not settings.data_dir.exists():
        return set()
    return {str(p) for p in settings.data_dir.rglob("*") if p.is_file()}


def test_selfie_with_no_face_shows_error_and_writes_nothing(db, client):
    owner = make_photographer(db, "noface-owner@test.com")
    event = make_event(db, owner)

    before = _files_under_data()
    resp = client.post(f"/e/{event.code}",
                        files={"selfie": ("blank.jpg", io.BytesIO(_blank_jpeg()), "image/jpeg")},
                        data={"email": "noface@test.com", "consent": "on", "adult": "on"})
    after = _files_under_data()

    assert resp.status_code == 400
    assert "find a face" in resp.text.lower() or "could not find" in resp.text.lower()
    assert after == before
