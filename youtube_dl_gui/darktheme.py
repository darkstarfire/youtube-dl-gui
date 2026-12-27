"""yt-dlg module for the themes: the one of the system, light and dark.

The theme can be changed while the windows are open:

    * wxPython 4.3 or newer (wxWidgets 3.3) can change the theme on GTK and macOS.
    * With wxPython 4.2 on GTK the settings of GTK are changed, only for yt-dlg.
    * Windows only allows to change the theme before creating the windows, and
      wxPython 4.2 has no dark theme there. The colours of the widgets are
      changed if they are not the ones of the selected theme.
    * With wxPython 4.2 on macOS it's only possible to follow the system.

The colours of the buttons don't depend on the theme of the system. On GTK they are
the ones of a style sheet of yt-dlg, that has more priority than the themes and is
only applied to its windows.

"""
from __future__ import annotations

import contextlib
import ctypes
import html

import wx

from .contrast import (
    TEXT_CONTRAST,
    ButtonColours,
    ensure_contrast,
    get_button_colours,
    get_contrast,
    get_faded_colour,
    is_dark_colour,
)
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

GTK_BUTTON_IMAGES = b"gtk-button-images"
GTK_ICONS_CSS = b'spinbutton button { -gtk-icon-theme: "Adwaita"; }'
GTK_PRIORITY_APPLICATION = 600
# The themes (200) and the style sheet of the user (800) have less priority
GTK_PRIORITY_COLOURS = 900
GTK_WINDOW_TOPLEVEL = 0

# Class of the widgets of yt-dlg, the native dialogs don't have it
GTK_CLASS = b"yt-dlg"
GTK_COLOURS_CSS = """
button.yt-dlg:not(.link) {{
    background-color: {background};
    background-image: none;
    border: 1px solid {border};
    border-image: none;
    box-shadow: none;
    color: {text};
    opacity: 1;
    outline-style: none;
}}
button.yt-dlg:not(.link):hover {{ background-color: {hover}; }}
button.yt-dlg:not(.link):active {{ background-color: {pressed}; }}
button.yt-dlg:not(.link).default {{ border-color: {focus}; }}
button.yt-dlg:not(.link):focus {{
    border-color: {focus};
    box-shadow: inset 0 0 0 1px {focus};
}}
button.yt-dlg:not(.link) *, .yt-dlg:disabled * {{
    color: inherit;
    opacity: 1;
    text-shadow: none;
    -gtk-icon-effect: none;
    -gtk-icon-shadow: none;
}}
.yt-dlg:disabled {{
    color: {disabled_text};
    opacity: 1;
    text-shadow: none;
}}
button.yt-dlg:not(.link):disabled, entry.yt-dlg:disabled,
.yt-dlg:disabled entry, .yt-dlg:disabled button {{
    background-color: {disabled_background};
    background-image: none;
    border-image: none;
    box-shadow: none;
    color: {disabled_text};
}}
"""

# wx uses the theme of Windows to draw the disabled buttons, this is the light one
WINDOWS_DISABLED_BUTTON = wx.Colour(204, 204, 204)

# Objects and content of the style sheets of GTK, by priority
_providers: dict[int, int] = {}
_styles: dict[int, bytes] = {}
# Colours of the buttons by theme
_colours: dict[bool, ButtonColours] = {}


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
    """Don't use the icons of the theme of the system in the buttons.

    Some desktops add their icons to the buttons to accept and to cancel.

    In the buttons of the numbers, GTK 3.22 (included in the Linux executable) uses the
    icon to remove something. It's a minus sign in the default theme, but a cross in
    others.

    """
    if not _is_gtk():
        return

    with contextlib.suppress(OSError, AttributeError):
        gtk, gobject, settings = _load_gtk()

        if not settings:
            return

        # The images of yt-dlg are always shown
        gobject.g_object_set(
            settings, GTK_BUTTON_IMAGES, ctypes.c_int(0), ctypes.c_void_p(None)
        )

        if gtk.gtk_get_minor_version() >= 24:
            return

        _set_gtk_css(gtk, gobject, GTK_ICONS_CSS, GTK_PRIORITY_APPLICATION)


def _set_gtk_css(
    gtk: ctypes.CDLL, gobject: ctypes.CDLL, css: bytes, priority: int
) -> None:
    """Add a style sheet, or replace the previous one with the same priority."""
    pointer = ctypes.c_void_p
    gtk.gtk_css_provider_new.restype = pointer
    gtk.gdk_screen_get_default.restype = pointer
    gtk.gtk_css_provider_load_from_data.argtypes = [
        pointer,
        ctypes.c_char_p,
        ctypes.c_ssize_t,
        pointer,
    ]
    gtk.gtk_style_context_add_provider_for_screen.argtypes = [
        pointer,
        pointer,
        ctypes.c_uint,
    ]
    gtk.gtk_style_context_add_provider_for_screen.restype = None
    gobject.g_object_unref.argtypes = [pointer]

    if css == _styles.get(priority):
        return

    if priority not in _providers:
        # It's used until yt-dlg is closed
        provider = gtk.gtk_css_provider_new()
        gtk.gtk_style_context_add_provider_for_screen(
            gtk.gdk_screen_get_default(), provider, priority
        )
        _providers[priority] = provider

    _styles[priority] = css
    gtk.gtk_css_provider_load_from_data(_providers[priority], css, -1, None)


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


def _get_gtk_window_colour() -> wx.Colour | None:
    """Return the background of the windows, wxPython does not know it.

    The value of wxPython is the one of the buttons, and it's wrong with some themes.

    """

    class Rgba(ctypes.Structure):
        _fields_ = [(name, ctypes.c_double) for name in ("r", "g", "b", "a")]

    with contextlib.suppress(OSError, AttributeError):
        gtk, _gobject, settings = _load_gtk()

        # wxPython can have its own GTK, then this one can't be used
        if not settings:
            return None

        pointer = ctypes.c_void_p
        gtk.gtk_window_new.restype = pointer
        gtk.gtk_widget_get_style_context.argtypes = [pointer]
        gtk.gtk_widget_get_style_context.restype = pointer
        gtk.gtk_style_context_get_background_color.argtypes = [
            pointer,
            ctypes.c_uint,
            pointer,
        ]
        gtk.gtk_style_context_get_background_color.restype = None
        gtk.gtk_widget_destroy.argtypes = [pointer]
        gtk.gtk_widget_destroy.restype = None

        rgba = Rgba()
        window = gtk.gtk_window_new(GTK_WINDOW_TOPLEVEL)
        gtk.gtk_style_context_get_background_color(
            gtk.gtk_widget_get_style_context(window), 0, ctypes.byref(rgba)
        )
        gtk.gtk_widget_destroy(window)

        # Some themes only have an image or a transparent colour
        if rgba.a > 0.99:
            return wx.Colour(
                *(round(value * 255) for value in (rgba.r, rgba.g, rgba.b))
            )

    return None


def _calculate_colours(dark: bool) -> ButtonColours:
    window = DARK_BACKGROUND_COLOUR if dark else LIGHT_BACKGROUND_COLOUR
    text = DARK_FOREGROUND_COLOUR if dark else LIGHT_FOREGROUND_COLOUR
    accent = wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
    is_native = _is_system_dark() == dark

    if not IS_WINDOWS and _is_gtk():
        native = _get_gtk_window_colour() if is_native else None

        # The theme can be other one, e.g. if it could not be changed
        if native is not None and is_dark_colour(native) == dark:
            window = native
            text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)

        colours = get_button_colours(window, text, accent)
        # wx makes the images of the disabled buttons transparent
        return colours._replace(
            disabled_icon=get_faded_colour(
                colours.disabled_text, colours.disabled_background
            )
        )

    if is_native:
        background = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE)
        text = wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNTEXT)
        disabled = background if dark else WINDOWS_DISABLED_BUTTON
    else:
        background = disabled = (
            DARK_BACKGROUND_COLOUR_BUTTON if dark else LIGHT_BACKGROUND_COLOUR_BUTTON
        )

    grey = wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
    disabled_text = ensure_contrast(grey, disabled)
    # The system draws the rest of the button
    return get_button_colours(window, text, accent)._replace(
        background=background,
        disabled_background=disabled,
        text=ensure_contrast(text, background),
        disabled_text=disabled_text,
        disabled_icon=disabled_text,
    )


def get_colours(dark: bool) -> ButtonColours:
    """Return the colours of the buttons with the selected theme."""
    if dark not in _colours:
        _colours[dark] = _calculate_colours(dark)

    return _colours[dark]


def update_colours(dark: bool) -> bool:
    """Read again the colours of the system. Return True if they are different."""
    previous = _colours.get(dark)
    _colours.clear()
    return get_colours(dark) != previous


def _apply_gtk_colours(widgets: list[wx.Window], dark: bool) -> None:
    """Use the colours of yt-dlg in the buttons and the disabled widgets."""
    css = GTK_COLOURS_CSS.format(
        **{
            name: colour.GetAsString(wx.C2S_HTML_SYNTAX)
            for name, colour in get_colours(dark)._asdict().items()
        }
    )

    # wxPython can be older, then the colours are the ones of the theme
    with contextlib.suppress(OSError, AttributeError):
        gtk, gobject, settings = _load_gtk()

        if not settings:
            return

        pointer = ctypes.c_void_p
        gtk.gtk_widget_get_style_context.argtypes = [pointer]
        gtk.gtk_widget_get_style_context.restype = pointer
        gtk.gtk_style_context_add_class.argtypes = [pointer, ctypes.c_char_p]
        gtk.gtk_style_context_add_class.restype = None

        _set_gtk_css(gtk, gobject, css.encode(), GTK_PRIORITY_COLOURS)

        for widget in widgets:
            handle = widget.GetGtkWidget()

            if handle:
                gtk.gtk_style_context_add_class(
                    gtk.gtk_widget_get_style_context(int(handle)), GTK_CLASS
                )


def dark_mode(parent: wx.Window, dark: bool = False) -> None:
    """Change the colours of the widgets that can't be read or have other theme.

    Call it after creating the widgets and after changing the theme.

    """
    widgets = get_widgets(parent)

    if IS_WINDOWS:
        _paint_widgets(widgets, dark)

        for widget in widgets:
            if isinstance(widget, Button):
                widget.set_dark(dark)
    elif _is_gtk():
        _apply_gtk_colours(widgets, dark)


class Button(wx.Button):
    """Button with a text that can also be read if it's disabled."""

    _dark = False
    _is_painted = False

    def set_dark(self, dark: bool) -> None:
        self._dark = dark

        # Some versions of Windows draw light buttons with the dark theme
        if IS_WINDOWS and dark:
            colours = get_colours(dark)
            self.SetBackgroundColour(colours.background)
            self.SetForegroundColour(colours.text)
            self._is_painted = True
        elif IS_WINDOWS and self._is_painted and not _is_system_dark():
            self.SetBackgroundColour(wx.NullColour)
            self.SetForegroundColour(wx.NullColour)
            self._is_painted = False

        self._update_text()

    def _update_text(self) -> None:
        if IS_WINDOWS:
            paint_disabled_text(self, self._dark)

    # noinspection PyPep8Naming
    def Enable(self, enable: bool = True) -> bool:
        is_changed = super().Enable(enable)
        self._update_text()
        return is_changed

    # noinspection PyPep8Naming
    def Disable(self) -> bool:
        return self.Enable(False)

    # noinspection PyPep8Naming
    def SetLabel(self, label: str) -> None:
        super().SetLabel(label)
        self._update_text()


def paint_disabled_text(button: wx.Button, dark: bool) -> None:
    """Change the colour of the text of a disabled button on Windows.

    wx always uses the grey colour of the system, also with the dark theme, but not if
    the text has its own colour.

    """
    label = button.GetLabel()

    if not label:
        return

    colours = get_colours(dark)
    grey = wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT)
    is_painted = getattr(button, "has_custom_text", False)

    if (
        not button.IsThisEnabled()
        and get_contrast(grey, colours.disabled_background) < TEXT_CONTRAST
    ):
        colour = colours.disabled_text.GetAsString(wx.C2S_HTML_SYNTAX)
        button.SetLabelMarkup(
            f'<span foreground="{colour}">{html.escape(label)}</span>'
        )
        button.has_custom_text = True
    elif is_painted:
        # It removes the colour, but only if the text changes. The method of the
        # class would call this function
        wx.Button.SetLabel(button, "")
        wx.Button.SetLabel(button, label)
        button.has_custom_text = False


def _paint_widgets(widgets: list[wx.Window], dark: bool) -> None:
    """Use other colours if the native theme is not the expected one.

    The native colours are restored when they are the right ones.

    """
    parent = widgets[0]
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

    parent.Refresh()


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
