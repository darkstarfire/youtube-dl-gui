import os
import sys

from .info import (
    __appname__,
    __author__,
    __contact__,
    __description__,
    __descriptionfull__,
    __githubrepo__,
    __githuburl__,
    __license__,
    __licensefull__,
    __maintainer__,
    __originalmaintainer__,
    __originalrepo__,
    __originalurl__,
    __originalversion__,
    __packagename__,
    __projecturl__,
)
from .version import __version__

if sys.platform == "linux":
    if getattr(sys, "frozen", False):
        # PyInstaller adds its temporary directory, that is only for yt-dlg. The other
        # programs (file manager, browser, CLI Backend...) need their own libraries
        _library_path = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)

        if _library_path is None:
            os.environ.pop("LD_LIBRARY_PATH", None)
        else:
            os.environ["LD_LIBRARY_PATH"] = _library_path

    if os.environ.get("WAYLAND_DISPLAY"):
        # The native backend is only used if there is not an X server (XWayland).
        # The user can always select it with GDK_BACKEND=wayland
        os.environ.setdefault("GDK_BACKEND", "x11,wayland")

    if not os.path.exists(os.environ.get("SSL_CERT_DIR", "")):
        os.environ["SSL_CERT_DIR"] = "/etc/ssl/certs:/usr/local/ssl/certs"
