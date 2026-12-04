"""Signed image URLs (docs/14): HMAC over photo id, variant, guest id and a day
number (not a timestamp, so the URL -- and therefore the phone's HTTP cache --
stays valid for the whole day rather than invalidating on every request)."""
from __future__ import annotations

import hashlib
import hmac
from datetime import date

from .config import settings


def today_day_number() -> int:
    return date.today().toordinal()


def _digest(photo_id: int, variant: str, guest_id: int, day: int) -> str:
    msg = f"{photo_id}:{variant}:{guest_id}:{day}".encode()
    return hmac.new(settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:32]


def sign(photo_id: int, variant: str, guest_id: int, day: int | None = None) -> str:
    return _digest(photo_id, variant, guest_id, day if day is not None else today_day_number())


def verify(photo_id: int, variant: str, guest_id: int, day: int, sig: str) -> bool:
    # Accept today's and yesterday's day number so a URL handed out just before
    # midnight still works a few seconds into the next day.
    today = today_day_number()
    if day not in (today, today - 1):
        return False
    return hmac.compare_digest(_digest(photo_id, variant, guest_id, day), sig)


def image_url(photo_id: int, variant: str, guest_id: int) -> str:
    day = today_day_number()
    sig = sign(photo_id, variant, guest_id, day)
    return f"/i/{photo_id}/{variant}?g={guest_id}&d={day}&s={sig}"


# Face crops for the "Is this you?" step (phase 1 part 4) are signed over the face
# id rather than a photo id, with the same guest+day scheme. Reusing `sign` with a
# "face" variant would let a crop signature be replayed as a photo signature for
# the same id, so the message is namespaced separately instead.
def _face_digest(face_id: int, guest_id: int, day: int) -> str:
    msg = f"face:{face_id}:{guest_id}:{day}".encode()
    return hmac.new(settings.secret_key.encode(), msg, hashlib.sha256).hexdigest()[:32]


def sign_face(face_id: int, guest_id: int, day: int | None = None) -> str:
    return _face_digest(face_id, guest_id, day if day is not None else today_day_number())


def verify_face(face_id: int, guest_id: int, day: int, sig: str) -> bool:
    today = today_day_number()
    if day not in (today, today - 1):
        return False
    return hmac.compare_digest(_face_digest(face_id, guest_id, day), sig)


def face_crop_url(face_id: int, guest_id: int) -> str:
    day = today_day_number()
    sig = sign_face(face_id, guest_id, day)
    return f"/img/face/{face_id}?g={guest_id}&d={day}&s={sig}"
