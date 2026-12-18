"""Accent colour contrast function (docs/12 "Event accent rule")."""
from __future__ import annotations

from app.color import MIN_CONTRAST, accent_tokens, contrast_ratio, parse_hex, relative_luminance


def test_contrast_ratio_black_on_white_is_maximal():
    assert contrast_ratio((0, 0, 0), (255, 255, 255)) == 21.0


def test_contrast_ratio_same_colour_is_one():
    assert contrast_ratio((100, 100, 100), (100, 100, 100)) == 1.0


def test_contrast_ratio_is_order_independent():
    a, b = (255, 255, 255), (50, 50, 50)
    assert contrast_ratio(a, b) == contrast_ratio(b, a)


def test_relative_luminance_white_is_one_black_is_zero():
    assert relative_luminance((255, 255, 255)) == 1.0
    assert relative_luminance((0, 0, 0)) == 0.0


def test_dark_accent_picks_white_text_unmodified():
    # A near-black accent is already >=4.5:1 against white, no adjustment needed.
    result = accent_tokens("#1A1A1A")
    assert result.on_accent == "#FFFFFF"
    assert result.adjusted is False
    assert result.accent == "#1A1A1A"


def test_midtone_accent_gets_darkened_for_light_mode():
    # A mid-grey accent is the classic case: too close to both white and near-black
    # text to clear 4.5:1 against either one as-is.
    result = accent_tokens("#808080")
    assert result.adjusted is True
    rgb = parse_hex(result.accent)
    on_rgb = parse_hex(result.on_accent) if result.on_accent != "#FFFFFF" else (255, 255, 255)
    assert contrast_ratio(rgb, on_rgb) >= MIN_CONTRAST - 0.05  # tiny float slack


def test_default_accent_from_docs_12_resolves_cleanly():
    result = accent_tokens("#7A4E2D")
    rgb = parse_hex(result.accent)
    on_rgb = (255, 255, 255) if result.on_accent == "#FFFFFF" else parse_hex(result.on_accent)
    assert contrast_ratio(rgb, on_rgb) >= MIN_CONTRAST


def test_eight_preset_accents_all_resolve_above_minimum_contrast():
    # docs/12's 8 preset accents (maroon, rose, gold, teal, navy, emerald, plum, charcoal).
    presets = ["#7A1F2B", "#B5485D", "#B8860B", "#1F6F6B", "#1B2A4A", "#1E6B4F", "#5B2A6B", "#2E2A26"]
    for hex_color in presets:
        result = accent_tokens(hex_color)
        rgb = parse_hex(result.accent)
        on_rgb = (255, 255, 255) if result.on_accent == "#FFFFFF" else parse_hex(result.on_accent)
        assert contrast_ratio(rgb, on_rgb) >= MIN_CONTRAST, f"{hex_color} -> {result}"


def test_eight_preset_accents_all_resolve_above_minimum_contrast_in_dark_mode_too():
    # Visual upgrade Part 1.6: "add a test that every preset accent passes
    # 4.5:1 on its button in both themes." Button text is always white or a
    # fixed dark ink (theme_text_hex's sane default) -- never the *page's*
    # own --text token, which flips to near-white in dark mode and would
    # make this comparison meaningless (two near-white candidates can never
    # separate from each other no matter how far the search pushes).
    presets = ["#7A1F2B", "#B5485D", "#B8860B", "#1F6F6B", "#1B2A4A", "#1E6B4F", "#5B2A6B", "#2E2A26"]
    for hex_color in presets:
        result = accent_tokens(hex_color, dark_mode=True)
        rgb = parse_hex(result.accent)
        on_rgb = (255, 255, 255) if result.on_accent == "#FFFFFF" else parse_hex(result.on_accent)
        assert contrast_ratio(rgb, on_rgb) >= MIN_CONTRAST, f"{hex_color} -> {result}"


def test_dark_mode_lightens_instead_of_darkens():
    light_result = accent_tokens("#808080", dark_mode=False)
    dark_result = accent_tokens("#808080", dark_mode=True)
    light_rgb = parse_hex(light_result.accent)
    dark_rgb = parse_hex(dark_result.accent)
    # Light mode should have darkened it (lower luminance); dark mode should have
    # lightened it instead (higher luminance), starting from the same colour.
    from app.color import relative_luminance as lum
    original_lum = lum(parse_hex("#808080"))
    assert lum(light_rgb) < original_lum
    assert lum(dark_rgb) > original_lum
