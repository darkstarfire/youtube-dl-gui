"""yt-dlg module to load the SVG icons."""
from __future__ import annotations

from pathlib import Path

import wx

from .darktheme import is_dark

ICONS_PATH = Path(__file__).parent / "data" / "svg"
ICON_SIZE = 18


def get_icon(name: str, dark_mode_option: bool = False) -> wx.BitmapBundle:
    """Return the icon for the current theme, it's scaled to the DPI by wx."""
    theme = "dark" if is_dark(dark_mode_option) else "light"

    return wx.BitmapBundle.FromSVGFile(
        str(ICONS_PATH / theme / f"{name}.svg"), wx.Size(ICON_SIZE, ICON_SIZE)
    )
