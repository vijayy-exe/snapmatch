"""Regression for a CSS bug class hit three times (T5's "new photos" pill, T5's
bulk-bar-equivalent in T6's photo grid): a component class that sets its own
`display` beats the `hidden` attribute at equal CSS specificity, since author
styles always outrank the user-agent stylesheet. Fixed globally in app.css with
`[hidden] { display: none !important; }`. This test guards that rule directly
rather than any one component, so it can't regress silently again."""
from __future__ import annotations

from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "app.css"


def test_hidden_attribute_always_wins():
    text = CSS.read_text()
    assert "[hidden] { display: none !important; }" in text
