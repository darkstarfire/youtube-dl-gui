"""yt-dlg module for the themes: the one of the system, light and dark.

    * wxPython 4.3 or newer (wxWidgets 3.3) can change the theme on every system.
    * With wxPython 4.2 on GTK the settings of GTK are changed, only for yt-dlg.
    * With wxPython 4.2 on Windows there is no dark theme, so the colours of the
      widgets are changed.
    * With wxPython 4.2 on macOS it's only possible to follow the system.

"""
from __future__ import annotations

import contextlib
import ctypes

import wx

from .utils import IS_WINDOWS, THEME_DARK, THEME_SYSTEM

DARK_BACKGROUND_COLOUR = wx.Colour(29, 31, 33, 255)
DARK_FOREGROUND_COLOUR = wx.Colour(197, 200, 198, 255)
DARK_BACKGROUND_COLOUR_BUTTON = wx.Colour(48, 48, 49, 255)

# Included in GTK 3, it has light and dark variants
GTK_FALLBACK_THEME = b"Adwaita"


def can_change_theme() -> bool:
    """Return True if the light and dark themes are available."""
    return IS_WINDOWS or hasattr(wx.App, "SetAppearance") or _is_gtk()


def apply_theme(app: wx.App, theme: str) -> None:
    """Select the theme. Call it before creating the windows."""
    set_appearance = getattr(app, "SetAppearance", None)

    if set_appearance is not None:
        # Windows needs it even to follow the system
        if theme != THEME_SYSTEM or IS_WINDOWS:
            set_appearance(getattr(wx.App.Appearance, theme.capitalize()))

    if theme != THEME_SYSTEM and _is_gtk():
        _apply_gtk_theme(theme == THEME_DARK)


def _is_gtk() -> bool:
    return "gtk3" in wx.PlatformInfo


def _is_system_dark() -> bool:
    return wx.SystemSettings.GetAppearance().IsDark()


def _apply_gtk_theme(dark: bool) -> None:
    """Change the GTK settings of this process if the theme is not the expected one."""
    # Not all the systems allow to load the library, the theme is not essential
    with contextlib.suppress(OSError, AttributeError):
        gtk = ctypes.CDLL("libgtk-3.so.0")
        gobject = ctypes.CDLL("libgobject-2.0.so.0")
        gtk.gtk_settings_get_default.restype = ctypes.c_void_p
        gobject.g_object_set.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        gobject.g_object_set.restype = None
        settings = gtk.gtk_settings_get_default()

        # The current theme may not have the variant, the last one always has it
        for name, value in (
            (b"gtk-application-prefer-dark-theme", ctypes.c_int(dark)),
            (b"gtk-theme-name", ctypes.c_char_p(GTK_FALLBACK_THEME)),
        ):
            if not settings or _is_system_dark() == dark:
                return

            gobject.g_object_set(settings, name, value, ctypes.c_void_p(None))


def is_dark(dark_mode_option: bool = False) -> bool:
    """Return True if the widgets have a dark background."""
    return (IS_WINDOWS and dark_mode_option) or _is_system_dark()


def get_widgets(parent: wx.Window) -> list[wx.Window]:
    """Return a list with the parent and all its descendants."""
    items: list[wx.Window] = [parent]

    for child in parent.GetChildren():
        items.extend(get_widgets(child))

    return items


def dark_mode(parent: wx.Window, _dark_mode: bool = False) -> None:
    """Change the colours of the widgets if there is no native dark theme."""
    if not (IS_WINDOWS and _dark_mode) or _is_system_dark():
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
