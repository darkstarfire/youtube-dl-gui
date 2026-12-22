"""yt-dlg module for the light and dark themes.

GTK and macOS follow the theme of the system. On Windows the user selects the
dark theme in the preferences: wxWidgets 3.3 or newer has a native one, with
older versions the colours of the widgets are changed.

"""
from __future__ import annotations

import wx

from .utils import IS_WINDOWS

DARK_BACKGROUND_COLOUR = wx.Colour(29, 31, 33, 255)
DARK_FOREGROUND_COLOUR = wx.Colour(197, 200, 198, 255)
DARK_BACKGROUND_COLOUR_BUTTON = wx.Colour(48, 48, 49, 255)


def enable_native_dark_mode(app: wx.App) -> None:
    """Enable the native dark theme of Windows. Call it before creating windows."""
    # wxPython 4.2 does not have these attributes
    enable = getattr(app, "MSWEnableDarkMode", None)
    always = getattr(wx.App, "DarkMode_Always", None)

    if IS_WINDOWS and enable is not None and always is not None:
        enable(always)


def is_dark(dark_mode_option: bool = False) -> bool:
    """Return True if the widgets have a dark background."""
    return (
        IS_WINDOWS and dark_mode_option
    ) or wx.SystemSettings.GetAppearance().IsDark()


def get_widgets(parent: wx.Window) -> list[wx.Window]:
    """Return a list with the parent and all its descendants."""
    items: list[wx.Window] = [parent]

    for child in parent.GetChildren():
        items.extend(get_widgets(child))

    return items


def dark_mode(parent: wx.Window, _dark_mode: bool = False) -> None:
    """Change the colours of the widgets if there is no native dark theme."""
    if not (IS_WINDOWS and _dark_mode) or wx.SystemSettings.GetAppearance().IsDark():
        return

    for widget in get_widgets(parent):
        if isinstance(widget, wx.StaticLine):
            continue

        is_button = isinstance(widget, wx.Button)
        widget.SetBackgroundColour(
            DARK_BACKGROUND_COLOUR_BUTTON if is_button else DARK_BACKGROUND_COLOUR
        )
        widget.SetForegroundColour(DARK_FOREGROUND_COLOUR)

    parent.Refresh()
