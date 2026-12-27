"""Open yt-dlg inside of the AppImage of 32 bits.

The libraries look for their files (icons, schemas and image loaders) only once. Here
they do it before GTK is loaded, with the paths of the AppImage. The environment is
restored later: the browser, the file manager... are started with the environment of
yt-dlg, and they need the files of the system.
"""
from __future__ import annotations

import ctypes
import os
import runpy
import sys

SHARE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usr", "share")
# The files of the system go first, e.g. the theme of the user
DATA_DIRS = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"

# Library, function that looks for the files and its variables
CALLS: tuple[tuple[str, str, dict[str, str]], ...] = (
    (
        "libglib-2.0.so.0",
        "g_get_system_data_dirs",
        {"XDG_DATA_DIRS": f"{DATA_DIRS}:{SHARE}"},
    ),
    # The types of the files, it uses the directories of the previous function
    ("libgio-2.0.so.0", "g_content_type_get_mime_dirs", {}),
    (
        "libgio-2.0.so.0",
        "g_settings_schema_source_get_default",
        {"GSETTINGS_SCHEMA_DIR": os.path.join(SHARE, "glib-2.0", "schemas")},
    ),
    (
        "libgdk_pixbuf-2.0.so.0",
        "gdk_pixbuf_get_formats",
        {"GDK_PIXBUF_MODULE_FILE": os.path.join(SHARE, "loaders.cache")},
    ),
)


def find_files() -> None:
    for filename, function, values in CALLS:
        previous = {name: os.environ.get(name) for name in values}
        os.environ.update(values)

        try:
            call = getattr(ctypes.CDLL(filename), function)
            call.restype = ctypes.c_void_p
            call()
        finally:
            for name, value in previous.items():
                if value is None:
                    del os.environ[name]
                else:
                    os.environ[name] = value


if __name__ == "__main__":
    find_files()
    # It's also the name of the window
    sys.argv[0] = "yt-dlg"
    runpy.run_module("youtube_dl_gui", run_name="__main__")
