"""yt-dlg module for the themes: the one of the system, light and dark.

The theme can be changed while the windows are open:

    * wxPython 4.3 or newer (wxWidgets 3.3) can change the theme on GTK and macOS.
    * With wxPython 4.2 on GTK the settings of GTK are changed, only for yt-dlg.
    * Windows only allows to change the theme before creating the windows, and
      wxPython 4.2 has no dark theme there. The colours of the widgets are
      changed if they are not the ones of the selected theme.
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

LIGHT_BACKGROUND_COLOUR = wx.Colour(249, 249, 249, 255)
LIGHT_FOREGROUND_COLOUR = wx.Colour(32, 33, 36, 255)
LIGHT_BACKGROUND_COLOUR_BUTTON = wx.Colour(232, 234, 237, 255)

# Included in GTK 3, it has light and dark variants
GTK_FALLBACK_THEME = b"Adwaita"

GTK_PREFER_DARK, GTK_THEME_NAME = (
    b"gtk-application-prefer-dark-theme",
    b"gtk-theme-name",
)

GTK_ICONS_CSS = b'spinbutton button { -gtk-icon-theme: "Adwaita"; }'
GTK_PRIORITY_APPLICATION = 600


def can_change_theme() -> bool:
    """Return True if the light and dark themes are available."""
    return IS_WINDOWS or hasattr(wx.App, "SetAppearance") or _is_gtk()


def apply_theme(app: wx.App, theme: str) -> None:
    """Select the theme.

    If there are open windows, call dark_mode() and load their icons after it.

    """
    set_appearance = getattr(app, "SetAppearance", None)
    is_system = theme == THEME_SYSTEM
    # Going back to the theme of the system is only needed after other theme
    is_changed = getattr(app, "is_theme_changed", False)

    if is_changed and not is_system and _is_gtk():
        _reset_gtk_theme()

    # Windows needs it even to follow the system
    if set_appearance is not None and (not is_system or is_changed or IS_WINDOWS):
        set_appearance(getattr(wx.App.Appearance, theme.capitalize()))

    if _is_gtk():
        if not is_system:
            _apply_gtk_theme(theme == THEME_DARK)
        elif is_changed:
            _reset_gtk_theme()

    app.is_theme_changed = not is_system


def _is_gtk() -> bool:
    return "gtk3" in wx.PlatformInfo


def _is_system_dark() -> bool:
    """Return True if the native widgets are dark now."""
    return wx.SystemSettings.GetAppearance().IsDark()


def _load_gtk() -> tuple[ctypes.CDLL, ctypes.CDLL, ctypes.c_void_p]:
    """Return the GTK library, the GObject one and the settings of GTK."""
    gtk = ctypes.CDLL("libgtk-3.so.0")
    gobject = ctypes.CDLL("libgobject-2.0.so.0")
    gtk.gtk_settings_get_default.restype = ctypes.c_void_p
    gtk.gtk_settings_reset_property.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    gtk.gtk_settings_reset_property.restype = None

    for function in (gobject.g_object_set, gobject.g_object_get):
        function.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        function.restype = None

    return gtk, gobject, ctypes.c_void_p(gtk.gtk_settings_get_default())


def _apply_gtk_theme(dark: bool) -> None:
    """Change the GTK settings of this process if the theme is not the expected one."""
    # Not all the systems allow to load the library, the theme is not essential
    with contextlib.suppress(OSError, AttributeError):
        _gtk, gobject, settings = _load_gtk()

        # The current theme may not have the variant, the last one always has it
        for name, value in (
            (GTK_PREFER_DARK, ctypes.c_int(dark)),
            (GTK_THEME_NAME, ctypes.c_char_p(GTK_FALLBACK_THEME)),
        ):
            if not settings or _is_system_dark() == dark:
                return

            gobject.g_object_set(settings, name, value, ctypes.c_void_p(None))


def fix_gtk_icons() -> None:
    """Use the right icons in the buttons of the numbers.

    GTK 3.22, included in the Linux executable, uses there the icon to remove
    something. It's a minus sign in the default theme, but a cross in others.

    """
    if not _is_gtk():
        return

    with contextlib.suppress(OSError, AttributeError):
        gtk, gobject, settings = _load_gtk()

        if not settings or gtk.gtk_get_minor_version() >= 24:
            return

        gtk.gtk_css_provider_new.restype = ctypes.c_void_p
        gtk.gdk_screen_get_default.restype = ctypes.c_void_p
        gtk.gtk_css_provider_load_from_data.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_ssize_t,
            ctypes.c_void_p,
        ]
        gtk.gtk_style_context_add_provider_for_screen.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint,
        ]
        gtk.gtk_style_context_add_provider_for_screen.restype = None
        gobject.g_object_unref.argtypes = [ctypes.c_void_p]

        provider = gtk.gtk_css_provider_new()
        gtk.gtk_css_provider_load_from_data(provider, GTK_ICONS_CSS, -1, None)
        gtk.gtk_style_context_add_provider_for_screen(
            gtk.gdk_screen_get_default(), provider, GTK_PRIORITY_APPLICATION
        )
        gobject.g_object_unref(provider)


def _reset_gtk_theme() -> None:
    """Use again the settings of the system.

    wxPython 4.4 changes the name of the theme for the light one, and it does not
    restore it.

    """
    with contextlib.suppress(OSError, AttributeError):
        gtk, gobject, settings = _load_gtk()

        if not settings:
            return

        # wxPython 4.4 also reads the preference of the desktop
        is_dark_preferred = ctypes.c_int()
        end = ctypes.c_void_p(None)
        gobject.g_object_get(
            settings, GTK_PREFER_DARK, ctypes.byref(is_dark_preferred), end
        )

        for name in (GTK_PREFER_DARK, GTK_THEME_NAME):
            gtk.gtk_settings_reset_property(settings, name)

        if hasattr(wx.App, "SetAppearance") and is_dark_preferred.value:
            gobject.g_object_set(settings, GTK_PREFER_DARK, ctypes.c_int(1), end)


def is_dark(theme: str = THEME_SYSTEM) -> bool:
    """Return True if the widgets have a dark background with the selected theme."""
    if IS_WINDOWS:
        if theme != THEME_SYSTEM:
            return theme == THEME_DARK

        # The native theme can be the one selected when yt-dlg was started
        are_apps_dark = getattr(
            wx.SystemSettings.GetAppearance(), "AreAppsDark", _is_system_dark
        )
        return are_apps_dark()

    return _is_system_dark()


def get_widgets(parent: wx.Window) -> list[wx.Window]:
    """Return a list with the parent and all its descendants."""
    items: list[wx.Window] = [parent]

    for child in parent.GetChildren():
        items.extend(get_widgets(child))

    return items


def dark_mode(parent: wx.Window, dark: bool = False) -> None:
    """Change the colours of the widgets if the native theme is not the expected one.

    The native colours are restored when they are the right ones.

    """
    if not IS_WINDOWS:
        return

    widgets = get_widgets(parent)
    painted = [item for item in widgets if getattr(item, "has_custom_colours", False)]
    is_native = _is_system_dark() == dark

    if is_native and not painted:
        return

    for widget in painted:
        widget.has_custom_colours = False

    parent.has_custom_colours = not is_native

    if is_native:
        background = foreground = button = wx.NullColour
    elif dark:
        background, foreground = DARK_BACKGROUND_COLOUR, DARK_FOREGROUND_COLOUR
        button = DARK_BACKGROUND_COLOUR_BUTTON
    else:
        background, foreground = LIGHT_BACKGROUND_COLOUR, LIGHT_FOREGROUND_COLOUR
        button = LIGHT_BACKGROUND_COLOUR_BUTTON

    for widget in widgets:
        if isinstance(widget, wx.StaticLine):
            continue

        is_button = isinstance(widget, wx.Button)
        widget.SetBackgroundColour(button if is_button else background)
        widget.SetForegroundColour(foreground)

        if is_native and isinstance(widget, wx.InfoBar):
            # It does not use the default colours
            widget.SetBackgroundColour(
                wx.SystemSettings.GetColour(wx.SYS_COLOUR_INFOBK)
            )
            widget.SetForegroundColour(
                wx.SystemSettings.GetColour(wx.SYS_COLOUR_INFOTEXT)
            )

    parent.Refresh()


def blend(first: wx.Colour, second: wx.Colour, ratio: float) -> wx.Colour:
    """Return the first colour mixed with the given ratio of the second one."""
    return wx.Colour(
        *(round(a + (b - a) * ratio) for a, b in zip(first.Get()[:3], second.Get()[:3]))
    )


def get_list_colours(dark: bool) -> tuple[wx.Colour, wx.Colour, wx.Colour]:
    """Return the background, the text and the selection colours of the lists."""
    highlight = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)

    if IS_WINDOWS and _is_system_dark() != dark:
        if dark:
            return DARK_BACKGROUND_COLOUR, DARK_FOREGROUND_COLOUR, highlight
        return LIGHT_BACKGROUND_COLOUR, LIGHT_FOREGROUND_COLOUR, highlight

    return (
        wx.SystemSettings.GetColour(wx.SYS_COLOUR_LISTBOX),
        wx.SystemSettings.GetColour(wx.SYS_COLOUR_LISTBOXTEXT),
        highlight,
    )


def refresh_widgets(parent: wx.Window) -> None:
    """Calculate the sizes and draw everything again, the theme has changed."""
    for widget in get_widgets(parent):
        widget.InvalidateBestSize()
        widget.Refresh()

    parent.Layout()
    parent.Update()
