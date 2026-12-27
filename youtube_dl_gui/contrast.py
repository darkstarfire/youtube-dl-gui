"""yt-dlg module with the colours that can always be read.

The themes of the system can mix the colours of several sources (e.g. white text of
the default theme over the white buttons of other one). The functions of this module
use the formulas of the WCAG to correct them.

"""
from __future__ import annotations

from typing import NamedTuple

import wx

# Minimum contrast of the WCAG for the texts, and the enhanced one
TEXT_CONTRAST, HIGH_CONTRAST = 4.5, 7.0
# The same for the borders and the images
IMAGE_CONTRAST = 3.0

BLACK, WHITE = wx.Colour(0, 0, 0), wx.Colour(255, 255, 255)


class ButtonColours(NamedTuple):
    """Colours of the states of a button."""

    background: wx.Colour
    hover: wx.Colour
    pressed: wx.Colour
    disabled_background: wx.Colour
    text: wx.Colour
    disabled_text: wx.Colour
    disabled_icon: wx.Colour
    border: wx.Colour
    # Also for the button that is used with the Enter key
    focus: wx.Colour


def blend(first: wx.Colour, second: wx.Colour, ratio: float) -> wx.Colour:
    """Return the first colour mixed with the given ratio of the second one."""
    return wx.Colour(
        *(round(a + (b - a) * ratio) for a, b in zip(first.Get()[:3], second.Get()[:3]))
    )


def get_luminance(colour: wx.Colour) -> float:
    """Return the relative luminance, from 0 (black) to 1 (white)."""
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in (channel / 255 for channel in colour.Get()[:3])
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def get_contrast(first: wx.Colour, second: wx.Colour) -> float:
    """Return the contrast ratio, from 1 (the same colour) to 21."""
    low, high = sorted((get_luminance(first), get_luminance(second)))
    return (high + 0.05) / (low + 0.05)


def get_faded_colour(result: wx.Colour, background: wx.Colour) -> wx.Colour:
    """Return the colour that is seen as the given one with a transparency of 50%."""
    return wx.Colour(
        *(
            min(max(2 * a - b, 0), 255)
            for a, b in zip(result.Get()[:3], background.Get()[:3])
        )
    )


def is_dark_colour(colour: wx.Colour) -> bool:
    """Return True if a white text is easier to read than a black one over it."""
    return get_contrast(colour, WHITE) > get_contrast(colour, BLACK)


def ensure_contrast(
    colour: wx.Colour, *backgrounds: wx.Colour, minimum: float = TEXT_CONTRAST
) -> wx.Colour:
    """Return the most similar colour that can be read over all the backgrounds.

    If there is none, it returns the best one of black and white.

    """

    def get_worst(candidate: wx.Colour) -> float:
        return min(get_contrast(candidate, item) for item in backgrounds)

    target = max((BLACK, WHITE), key=get_worst)

    for step in range(21):
        candidate = blend(colour, target, step / 20)
        if get_worst(candidate) >= minimum:
            return candidate

    return target


def get_button_colours(
    window: wx.Colour, text: wx.Colour, accent: wx.Colour
) -> ButtonColours:
    """Calculate the colours of the buttons.

    Args:
        window (wx.Colour): Background of the window.

        text (wx.Colour): Text of the theme, it's corrected if it can't be read.

        accent (wx.Colour): Colour of the selected elements of the theme.

    """
    is_dark = is_dark_colour(window)
    background = blend(window, WHITE, 0.1 if is_dark else 0.8)
    contrary = WHITE if is_dark else BLACK
    hover = blend(background, contrary, 0.07)
    pressed = blend(background, contrary, 0.15)
    disabled_background = blend(window, background, 0.35)
    # Softer than the other one, but it's still a text
    disabled_text = ensure_contrast(
        blend(text, disabled_background, 0.5), disabled_background, window
    )

    return ButtonColours(
        background,
        hover,
        pressed,
        disabled_background,
        ensure_contrast(text, background, hover, pressed, minimum=HIGH_CONTRAST),
        disabled_text,
        disabled_text,
        blend(window, contrary, 0.25),
        ensure_contrast(accent, window, background, minimum=IMAGE_CONTRAST),
    )
