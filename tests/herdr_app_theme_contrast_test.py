"""Contrast of the generated herdr themes against the brand's own rules.

The brand `DESIGN.md` (Terminal) says text slots are at least 4.5:1 on the
scheme background, and that slots 0, 7 and 15 in light and slot 0 in dark are
background-class and exempt. Its Components table says `outline` is a non-text
boundary at 3:1. The themes are generated from the brand tokens, so a failure
here is a palette or brand-pin change, not a hand edit.
"""

from __future__ import annotations

import json

import pytest
from conftest import REPO_ROOT

THEMES = REPO_ROOT / "ai" / "herdr" / "app" / "themes"
TEXT_MIN = 4.5
NON_TEXT_MIN = 3.0

# Background-class ANSI slots the brand exempts, per scheme.
EXEMPT_ANSI = {"otto-light": {0, 7, 15}, "otto-dark": {0}}
# Colour fields that carry text or a status glyph, read on canvas and surface.
TEXT_FIELDS = ("foreground", "muted", "done", "blocked", "working")
SURFACES = ("canvas", "surface")


def _channel(value: int) -> float:
    c = value / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminance(hex_colour: str) -> float:
    r, g, b = (int(hex_colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def _ratio(fg: str, bg: str) -> float:
    hi, lo = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _theme(name: str) -> dict:
    return json.loads((THEMES / f"{name}.generated.json").read_text())


def test_ratio_matches_the_known_extremes():
    assert _ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert _ratio("#777777", "#777777") == pytest.approx(1.0)


@pytest.mark.parametrize("name", sorted(EXEMPT_ANSI))
def test_text_ansi_slots_meet_aa_on_the_background(name):
    theme = _theme(name)
    low = {
        i: round(_ratio(c, theme["background"]), 2)
        for i, c in enumerate(theme["ansi"])
        if i not in EXEMPT_ANSI[name] and _ratio(c, theme["background"]) < TEXT_MIN
    }
    assert not low, f"{name} ansi slots under {TEXT_MIN}:1 on the background: {low}"


@pytest.mark.parametrize("name", sorted(EXEMPT_ANSI))
def test_text_colours_meet_aa_on_canvas_and_surface(name):
    colours = _theme(name)["colors"]
    low = {
        f"{field} on {surface}": round(_ratio(colours[field], colours[surface]), 2)
        for field in TEXT_FIELDS
        for surface in SURFACES
        if _ratio(colours[field], colours[surface]) < TEXT_MIN
    }
    assert not low, f"{name} text colours under {TEXT_MIN}:1: {low}"


@pytest.mark.parametrize("name", sorted(EXEMPT_ANSI))
def test_input_boundary_meets_the_non_text_floor(name):
    colours = _theme(name)["colors"]
    low = {
        surface: round(_ratio(colours["input"], colours[surface]), 2)
        for surface in SURFACES
        if _ratio(colours["input"], colours[surface]) < NON_TEXT_MIN
    }
    assert not low, f"{name} input boundary under {NON_TEXT_MIN}:1: {low}"
