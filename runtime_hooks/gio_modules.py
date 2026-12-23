"""PyInstaller runtime hook for the Linux executable of the releases.

The executable has its own GLib, older than the one of most of the systems. The GIO
modules of the system (gvfs, dconf...) may need a newer one, and then yt-dlg can't
start: "libgvfscommon.so: undefined symbol: g_once_init_enter_pointer".
"""
import ctypes
import os
import sys


def skip_system_modules() -> None:
    """Make GIO look for its modules, only once, in a directory without them."""
    try:
        gio = ctypes.CDLL(os.path.join(sys._MEIPASS, "libgio-2.0.so.0"))
    except OSError:
        return  # GLib is not in the executable

    names = ("GIO_MODULE_DIR", "GIO_EXTRA_MODULES")
    values = {name: os.environ.pop(name, None) for name in names}
    os.environ["GIO_MODULE_DIR"] = os.path.join(sys._MEIPASS, "no-gio-modules")
    gio.g_vfs_get_default.restype = ctypes.c_void_p
    gio.g_vfs_get_default()

    # The browser, the file manager... need the modules
    for name, value in values.items():
        os.environ.pop(name, None)

        if value is not None:
            os.environ[name] = value


skip_system_modules()
