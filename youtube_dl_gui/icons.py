"""yt-dlg module that draws all the icons of the user interface.

The icons are SVG images written in this module, so they don't depend on the icon
theme of the system. There are three kinds:

    * Lines for the buttons, with the colour of their text.
    * Filled circles with a symbol, for the states and the dialogs. The symbol is
      also visible over the background of a selected row.
    * The icon of yt-dlg.

"""
from __future__ import annotations

import wx

from .darktheme import is_dark
from .models import DownloadItem, DownloadResult, DownloadState

# In DIP. Don't use FromDIP(), a wx.BitmapBundle is already scaled by wx
ICON_SIZE = 18
STATUS_ICON_SIZE = 16
DIALOG_ICON_SIZE = 32
NOTICE_ICON_SIZE = 20
ABOUT_ICON_SIZE = 48
# In pixels, the system selects one for the window, the task bar...
APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

SUN, MOON = "sun", "moon"

# Colours for the light and the dark themes
LINE_COLOURS = ("#3c4043", "#e8eaed")
SYMBOL_COLOURS = ("#ffffff", "#202124")
RED, GREEN, AMBER, BLUE, GREY = (
    ("#c5221f", "#f28b82"),
    ("#137333", "#81c995"),
    ("#a85500", "#fdd663"),
    ("#1967d2", "#8ab4f8"),
    ("#5f6368", "#bdc1c6"),
)

SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
    'viewBox="0 0 24 24" fill="none" stroke="{line}" stroke-width="{width}" '
    'stroke-linecap="round" stroke-linejoin="round">{shapes}</svg>'
)

# {line} is the colour of the lines. wx does not draw the lines without length, the
# dots have to be circles
LINE_ICONS = {
    "cancel": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "clear": '<path d="M4 7h9M4 12h7M4 17h5M12.5 15.5l3 3 5-6.5"/>',
    "download": '<path d="M12 4v10M7.5 10l4.5 4.5L16.5 10M5 19.5h14"/>',
    "folder": '<path d="M3.5 18.5v-12h6l2 2.5h9v9.5z"/>',
    "log": '<path d="M6 4h12v16H6zM9 8.5h6M9 12h6M9 15.5h4"/>',
    "more": (
        '<g fill="{line}" stroke="none"><circle cx="6" cy="12" r="1.8"/>'
        '<circle cx="12" cy="12" r="1.8"/><circle cx="18" cy="12" r="1.8"/></g>'
    ),
    "open": '<path d="M13 5h6v6M19 5l-8.5 8.5M16.5 13.5v5.5h-11v-11h5.5"/>',
    "pause": '<path d="M8.5 5.5v13M15.5 5.5v13"/>',
    "play": '<path d="M7.5 5l11 7-11 7z"/>',
    "remove": (
        '<path d="M5 7h14M9.5 7V4.5h5V7M7 7l1 12.5h8L17 7'
        'M10.5 10.5v5.5M13.5 10.5v5.5"/>'
    ),
    "retry": '<path d="M18.5 12a6.5 6.5 0 1 1-2-4.7M17.5 4v4h-4"/>',
    "settings": (
        '<path d="M4 7h8M17 7h3M4 17h3M12 17h8"/>'
        '<circle cx="14.5" cy="7" r="2.5"/><circle cx="9.5" cy="17" r="2.5"/>'
    ),
    "stop": '<path d="M6.5 6.5h11v11h-11z"/>',
    SUN: (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2.5v2.5M12 19v2.5M2.5 12h2.5M19 12h2.5'
        'M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>'
    ),
    MOON: '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>',
}

# Colours of the circle and symbol
CIRCLE_ICONS = {
    DownloadState.READY.name: (GREY, '<path d="M10 8l6 4-6 4z" fill="{line}"/>'),
    DownloadState.QUEUED.name: (GREY, '<path d="M12 7v5.5l3.5 2"/>'),
    DownloadState.PREPARING.name: (
        BLUE,
        '<g fill="{line}" stroke="none"><circle cx="7" cy="12" r="1.7"/>'
        '<circle cx="12" cy="12" r="1.7"/><circle cx="17" cy="12" r="1.7"/></g>',
    ),
    DownloadState.DOWNLOADING.name: (
        BLUE,
        '<path d="M12 7v9.5M8 12.5l4 4 4-4"/>',
    ),
    DownloadState.PROCESSING.name: (
        BLUE,
        '<path d="M16.5 12a4.5 4.5 0 1 1-1.4-3.2M16.5 6.5v3h-3"/>',
    ),
    DownloadState.PAUSED.name: (GREY, '<path d="M9.5 8v8M14.5 8v8"/>'),
    DownloadState.COMPLETED.name: (GREEN, '<path d="M7.5 12.5l3 3 6-6.5"/>'),
    DownloadState.FAILED.name: (RED, '<path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/>'),
    DownloadState.CANCELLED.name: (GREY, '<path d="M7.5 12h9"/>'),
    "WARNING": (
        AMBER,
        '<path d="M12 6.5v6.5"/>'
        '<circle cx="12" cy="17" r="1.5" fill="{line}" stroke="none"/>',
    ),
    "INFORMATION": (
        BLUE,
        '<path d="M12 11v6.5"/>'
        '<circle cx="12" cy="7" r="1.5" fill="{line}" stroke="none"/>',
    ),
}


# The same drawing of the PNG and ICO files, those ones are only for the installers
APP_ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" '
    'viewBox="0 0 256 256"><defs>'
    '<linearGradient id="a" x1="0" y1="31" x2="0" y2="225" '
    'gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#e53439"/>'
    '<stop offset="1" stop-color="#aa2623"/></linearGradient>'
    '<linearGradient id="b" x1="0" y1="80" x2="0" y2="181" '
    'gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#ffffff"/>'
    '<stop offset="1" stop-color="#cfdee7"/></linearGradient></defs>'
    '<path fill="url(#a)" d="M128 31C160 31 190 34 211 40 224 44 230 50 234 60 '
    "239 80 242 104 242 128 242 152 239 176 234 196 230 206 224 212 211 216 "
    "190 222 160 225 128 225 96 225 66 222 45 216 32 212 26 206 22 196 "
    "17 176 14 152 14 128 14 104 17 80 22 60 26 50 32 44 45 40 "
    '66 34 96 31 128 31z"/>'
    '<path fill="url(#b)" d="M96 80h64v48h27l-59 53-59-53h27z"/></svg>'
)


def get_app_icon(size: int) -> wx.BitmapBundle:
    """Return the icon of yt-dlg."""
    return wx.BitmapBundle.FromSVG(APP_ICON.encode(), wx.Size(size, size))


def get_app_icons() -> wx.IconBundle:
    """Return the icon of yt-dlg with all the sizes that the systems use."""
    bundle = get_app_icon(ABOUT_ICON_SIZE)
    icons = wx.IconBundle()

    for size in APP_ICON_SIZES:
        icons.AddIcon(wx.Icon(bundle.GetBitmap(wx.Size(size, size))))

    return icons


def get_icon(
    name: str,
    dark: bool | None = None,
    size: int | None = None,
    colour: wx.Colour | None = None,
) -> wx.BitmapBundle:
    """Return the icon for the given theme, or for the current one.

    Args:
        name (str): One of the LINE_ICONS or the CIRCLE_ICONS.

        dark (bool | None): True for the dark theme.

        size (int | None): Size in DIP, there is a default one.

        colour (wx.Colour | None): Colour of the lines of the LINE_ICONS.

    """
    index = int(is_dark() if dark is None else dark)

    if name in LINE_ICONS:
        line, width, shapes = LINE_COLOURS[index], 1.8, LINE_ICONS[name]
        size = size or ICON_SIZE
        if colour is not None:
            line = colour.GetAsString(wx.C2S_HTML_SYNTAX)
    else:
        colours, symbol = CIRCLE_ICONS[name]
        line, width, size = SYMBOL_COLOURS[index], 2.2, size or STATUS_ICON_SIZE
        shapes = (
            f'<circle cx="12" cy="12" r="11" fill="{colours[index]}" stroke="none"/>'
            + symbol
        )

    svg = SVG_TEMPLATE.format(
        line=line, width=width, shapes=shapes.replace("{line}", line)
    )
    return wx.BitmapBundle.FromSVG(svg.encode(), wx.Size(size, size))


def get_placeholder(size: tuple[int, int], dark: bool = False) -> wx.BitmapBundle:
    """Return the image for the videos without thumbnail, the size is in DIP."""
    colours = ("#dadce0", "#5f6368") if not dark else ("#4a4d51", "#bdc1c6")
    width, height = size
    x, y = width / 2, height / 2
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<rect width="{width}" height="{height}" rx="4" fill="{colours[0]}"/>'
        f'<path d="M{x - 6} {y - 9}l15 9-15 9z" fill="{colours[1]}"/></svg>'
    )
    return wx.BitmapBundle.FromSVG(svg.encode(), wx.Size(width, height))


def get_spacer(width: int, height: int) -> wx.BitmapBundle:
    """Return a transparent image, the size is in DIP."""
    # An image without shapes is not valid with wxPython 4.4
    shapes = '<path d="M0 0h24v24h-24z" fill="#000000" fill-opacity="0"/>'
    svg = SVG_TEMPLATE.format(line="none", width=0, shapes=shapes)
    return wx.BitmapBundle.FromSVG(svg.encode(), wx.Size(width, height))


def get_status_icon_name(item: DownloadItem) -> str:
    """Return the name of the icon for the status column."""
    if item.state is DownloadState.COMPLETED and item.result is DownloadResult.WARNING:
        return "WARNING"

    return item.state.name
