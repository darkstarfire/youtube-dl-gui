"""PyInstaller runtime hook for the Linux executable of the releases.

The executable has its own GTK, older than the one of most of the systems. The modules
of the system may need newer libraries, and then yt-dlg is closed:

- GIO (gvfs, dconf...), when it starts:
  "libgvfscommon.so: undefined symbol: g_once_init_enter_pointer"
- GdkPixbuf (SVG), when the preferences are opened:
  "librsvg-2.so.2: undefined symbol: pango_attr_overline_new"

Both libraries look for their modules only once. Here they do it before GTK is loaded,
and they only find the SVG loader of the executable, that has the right version. The
themes need it, most of their icons are SVG files.
"""
from __future__ import annotations

import ctypes
import os
import sys

# Added to the executable by the workflow of the releases
SVG_LOADER = os.path.join("pixbuf", "libpixbufloader-svg.so")

# Written by gdk-pixbuf-query-loaders, the path is only known when yt-dlg is started
LOADERS_CACHE = """"{path}"
"svg" 6 "gdk-pixbuf" "Scalable Vector Graphics" "LGPL"
"image/svg+xml" "image/svg" "image/svg-xml" "image/vnd.adobe.svg+xml" "text/xml-svg" \
"image/svg+xml-compressed" ""
"svg" "svgz" "svg.gz" ""
" <svg" "*    " 100
" <!DOCTYPE svg" "*             " 100

"""


def get_loaders_cache(directory: str) -> str:
    """Return the path of the file with the image loaders of the executable."""
    loader = os.path.join(directory, SVG_LOADER)
    cache = os.path.join(directory, "loaders.cache")

    if not os.path.exists(loader):
        return os.devnull

    loader = loader.replace("\\", r"\\").replace('"', r"\"")

    try:
        with open(cache, "w", encoding="utf-8", errors="surrogateescape") as file:
            file.write(LOADERS_CACHE.format(path=loader))
    except OSError:
        return os.devnull

    return cache


def get_libraries(directory: str) -> tuple:
    """Return the libraries, the functions that look for modules and their variables."""
    return (
        (
            "libgio-2.0.so.0",
            "g_vfs_get_default",
            {"GIO_MODULE_DIR": os.devnull, "GIO_EXTRA_MODULES": None},
        ),
        (
            "libgdk_pixbuf-2.0.so.0",
            "gdk_pixbuf_get_formats",
            {
                "GDK_PIXBUF_MODULE_FILE": get_loaders_cache(directory),
                "GDK_PIXBUF_MODULEDIR": None,
            },
        ),
    )


def set_environment(values: dict) -> None:
    for name, value in values.items():
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value


def skip_system_modules(directory: str) -> None:
    """Load the libraries of the directory without the modules of the system."""
    for filename, function, values in get_libraries(directory):
        try:
            library = ctypes.CDLL(os.path.join(directory, filename))
        except OSError:
            continue  # It's not in the executable

        # The browser, the file manager... are started with the environment of yt-dlg,
        # and they do need the modules
        previous = {name: os.environ.get(name) for name in values}
        set_environment(values)

        try:
            call = getattr(library, function)
            call.restype = ctypes.c_void_p
            call()
        finally:
            set_environment(previous)


if hasattr(sys, "_MEIPASS"):
    skip_system_modules(sys._MEIPASS)
