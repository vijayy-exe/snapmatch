"""Accent colour contrast (docs/12-design-system.md "Event accent rule").

The organiser picks any colour as an event's accent. We need a text colour that reads
on top of it: white or the theme's --text, whichever has the higher contrast, and if
neither reaches 4.5:1 (WCAG AA for normal text) we darken (light mode) or lighten
(dark mode) the accent until one does.
"""
from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")
MIN_CONTRAST = 4.5


def parse_hex(color: str) -> tuple[int, int, int]:
    m = HEX_RE.match(color.strip())
    if not m:
        raise ValueError(f"Not a 6-digit hex colour: {color!r}")
    h = m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, round(c))) for c in rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def _linear(c: float) -> float:
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb
    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def contrast_ratio(rgb_a: tuple[int, int, int], rgb_b: tuple[int, int, int]) -> float:
    """WCAG contrast ratio, always >= 1 regardless of argument order."""
    la, lb = relative_luminance(rgb_a), relative_luminance(rgb_b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def _adjust_lightness(rgb: tuple[int, int, int], delta: float) -> tuple[int, int, int]:
    """Move a colour's HLS lightness by delta (-1..1), keeping hue/saturation."""
    r, g, b = (c / 255 for c in rgb)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = max(0.0, min(1.0, l + delta))
    r2, g2, b2 = colorsys.hls_to_rgb(h, l, s)
    return (r2 * 255, g2 * 255, b2 * 255)


@dataclass
class AccentTokens:
    accent: str  # the (possibly adjusted) accent colour, as hex
    on_accent: str  # "#FFFFFF" or the theme's --text colour, whichever reads better
    adjusted: bool  # True if the original accent had to be darkened/lightened


def accent_tokens(accent_hex: str, theme_text_hex: str = "#1E1B18", dark_mode: bool = False) -> AccentTokens:
    """Implements docs/12's rule exactly: on_accent is white or --text, whichever has
    higher contrast against the accent; if neither reaches 4.5:1, adjust the accent's
    lightness (darker in light mode, lighter in dark mode) in small steps until one does,
    giving up after a generous number of steps (an extreme accent, e.g. mid-grey, may
    never cleanly clear 4.5:1 against both candidates -- we still return the best
    candidate found rather than loop forever).

    `theme_text_hex` must stay a fixed, near-black ink -- never swap in a *dark*
    theme's own --text token (near-white) here. Button text only ever needs to
    choose between white and a dark ink regardless of page theme; feeding it a
    near-white candidate alongside `dark_mode=True` (which searches by
    *lightening*) makes both candidates converge toward white with nothing to
    separate them, and the search silently returns a near-1:1 result instead of
    raising -- caught in tests/test_color.py's dark-mode preset test, which is
    exactly why this default must never vary by theme."""
    white = (255, 255, 255)
    text = parse_hex(theme_text_hex)
    accent = parse_hex(accent_hex)
    direction = 1 if dark_mode else -1  # lighten in dark mode, darken in light mode

    adjusted = False
    for step in range(41):  # up to +/-1.0 lightness in steps of 0.025
        white_ratio = contrast_ratio(accent, white)
        text_ratio = contrast_ratio(accent, text)
        best_is_white = white_ratio >= text_ratio
        best_ratio = white_ratio if best_is_white else text_ratio
        if best_ratio >= MIN_CONTRAST:
            on_accent = "#FFFFFF" if best_is_white else theme_text_hex
            return AccentTokens(accent=to_hex(accent), on_accent=on_accent, adjusted=adjusted)
        accent = tuple(round(c) for c in _adjust_lightness(accent, direction * 0.025 * (step + 1)))
        adjusted = True

    # Could not clear 4.5:1 within the search range (an unusual accent): use whichever
    # candidate is relatively better rather than fail outright.
    white_ratio = contrast_ratio(accent, white)
    text_ratio = contrast_ratio(accent, text)
    on_accent = "#FFFFFF" if white_ratio >= text_ratio else theme_text_hex
    return AccentTokens(accent=to_hex(accent), on_accent=on_accent, adjusted=True)
