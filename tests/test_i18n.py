"""T17 Tamil (docs/12 "Voice"): app/i18n/en.json and ta.json must stay in lockstep
-- same keys, same {placeholder} set per key -- since app/i18n_loader.py embeds
both languages into the guest page at once for the instant client-side toggle
(docs/13 G1), with no server-side fallback if a key is missing from one of them.
"""
from __future__ import annotations

import re

from app.i18n_loader import I18N_DIR, strings

PLACEHOLDER_RE = re.compile(r"\{[a-z_]+\}")


def _real_keys(lang: str) -> set[str]:
    return {k for k in strings(lang) if not k.startswith("_")}


def test_ta_json_is_valid_and_loadable():
    assert (I18N_DIR / "ta.json").exists()
    assert len(strings("ta")) > 0


def test_en_and_ta_have_exactly_the_same_keys():
    assert _real_keys("en") == _real_keys("ta")


def test_every_placeholder_in_english_also_appears_in_the_tamil_string():
    en, ta = strings("en"), strings("ta")
    for key in _real_keys("en"):
        en_placeholders = set(PLACEHOLDER_RE.findall(en[key]))
        ta_placeholders = set(PLACEHOLDER_RE.findall(ta[key]))
        assert en_placeholders == ta_placeholders, f"{key}: {en_placeholders} != {ta_placeholders}"


def test_ta_json_has_no_remaining_todo_values_identical_to_plain_english_sentences():
    # Not every match of en==ta is wrong (e.g. "WhatsApp", "iPhone" are left as
    # brand names on purpose) -- but a handful of short, purely-English, non-brand
    # phrases slipping through untranslated would be a real regression worth
    # catching. Checks the longest, clearly-prose strings specifically.
    en, ta = strings("en"), strings("ta")
    prose_keys = ["g1_privacy_notice", "g8_delete_body", "g5_empty_body", "g2_error_no_face"]
    for key in prose_keys:
        assert en[key] != ta[key], f"{key} is still untranslated English"
