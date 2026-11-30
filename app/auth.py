"""Organiser profile: one local profile per install, optional dashboard password
(docs/11: 'Replace photographer signup and login with one local organiser profile').
"""
from __future__ import annotations

import hashlib
import hmac
import os

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from .db import Organiser, get_db

ORGANISER_ID = 1


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, dk = stored.split("$")
        test = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
        return hmac.compare_digest(test.hex(), dk)
    except ValueError:
        return False


def get_organiser(db: Session) -> Organiser | None:
    return db.get(Organiser, ORGANISER_ID)


def current_organiser(request: Request, db: Session = Depends(get_db)) -> Organiser:
    """Admin route dependency. No profile yet -> /setup. A password is set and this
    session has not logged in -> /login. Otherwise: the one organiser, no ownership
    check needed anywhere else in the admin app (there is only ever one)."""
    organiser = get_organiser(db)
    if not organiser:
        raise HTTPException(303, headers={"Location": "/setup"})
    if organiser.password_hash and not request.session.get("authenticated"):
        raise HTTPException(303, headers={"Location": "/login"})
    return organiser
