"""Loads app/i18n/<lang>.json (docs/12 "Voice": "Every string lives in
app/i18n/en.json and ta.json so translation is one file per language").

Named i18n_loader.py, not i18n.py, so it doesn't collide with the app/i18n/ data
directory on case-insensitive filesystems (macOS default) when both are imported.
"""
from __future__ import annotations

import json
from functools import lru_cache

from .config import BASE_DIR

I18N_DIR = BASE_DIR / "app" / "i18n"
SUPPORTED_LANGUAGES = ("en", "ta")
DEFAULT_LANGUAGE = "en"


@lru_cache(maxsize=len(SUPPORTED_LANGUAGES))
def _load(lang: str) -> dict:
    path = I18N_DIR / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def strings(lang: str = DEFAULT_LANGUAGE) -> dict:
    if lang not in SUPPORTED_LANGUAGES:
        lang = DEFAULT_LANGUAGE
    return _load(lang)


def all_strings() -> dict[str, dict]:
    """Every supported language's strings, keyed by language code -- used to embed
    both English and Tamil into the page at once for the instant client-side toggle
    (docs/13 G1 "Language toggle"), rather than a server round trip per switch."""
    return {lang: strings(lang) for lang in SUPPORTED_LANGUAGES}
