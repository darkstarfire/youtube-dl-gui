"""PyInstaller runtime hook for the Linux executable of the releases.

The executable has its own GTK, older than the one of most of the systems. The modules
of the system may need newer libraries, and then yt-dlg is closed:

- GIO (gvfs, dconf...), when it starts:
  "libgvfscommon.so: undefined symbol: g_once_init_enter_pointer"
- GdkPixbuf (SVG), when the preferences are opened:
  "librsvg-2.so.2: undefined symbol: pango_attr_overline_new"

Both libraries look for their modules only once. Here they do it before GTK is loaded,
in a place without modules. GTK doesn't use the SVG icons if there is no module for
them, it has its own PNG icons.
"""
import ctypes
import os
import sys

# Library, function that looks for the modules and environment variables to do it
LIBRARIES = (
    (
        "libgio-2.0.so.0",
        "g_vfs_get_default",
        {"GIO_MODULE_DIR": os.devnull, "GIO_EXTRA_MODULES": None},
    ),
    (
        "libgdk_pixbuf-2.0.so.0",
        "gdk_pixbuf_get_formats",
        {"GDK_PIXBUF_MODULE_FILE": os.devnull, "GDK_PIXBUF_MODULEDIR": None},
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
    for filename, function, values in LIBRARIES:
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
