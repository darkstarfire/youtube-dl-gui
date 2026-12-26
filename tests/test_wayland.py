"""Contains test cases for the wayland.py module."""

import ctypes
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui import wayland

try:
    LIBRARY = ctypes.CDLL(wayland.WAYLAND_LIBRARY)
except OSError:
    LIBRARY = None


class TestIsAvailable(unittest.TestCase):
    def is_available(self, connection, **variables) -> bool:
        library = mock.Mock()
        library.wl_display_connect.return_value = connection
        environ = {k: v for k, v in os.environ.items() if k != "GDK_BACKEND"}
        environ.update(variables)
        with mock.patch.dict(os.environ, environ, clear=True), mock.patch.object(
            wayland.ctypes, "CDLL", return_value=library
        ):
            result = wayland.is_available()
        self.assertEqual(library.wl_display_disconnect.called, result)
        return result

    def test_backends(self):
        self.assertTrue(self.is_available(1))
        for backend in ("wayland", "x11,wayland", "*", "x11,*"):
            self.assertTrue(self.is_available(1, GDK_BACKEND=backend), backend)
        self.assertFalse(self.is_available(1, GDK_BACKEND="x11"))

    def test_no_compositor(self):
        self.assertFalse(self.is_available(None, GDK_BACKEND="wayland"))

    def test_missing_library(self):
        with mock.patch.dict(os.environ, GDK_BACKEND="wayland"), mock.patch.object(
            wayland.ctypes, "CDLL", side_effect=OSError
        ):
            self.assertFalse(wayland.is_available())


class TestFixDecorations(unittest.TestCase):
    def is_fixed(self, gdk, display=1, proxy=1, platform=("gtk3",)) -> bool:
        with mock.patch.object(wx, "PlatformInfo", platform), mock.patch.object(
            wayland.ctypes, "CDLL", return_value=gdk
        ), mock.patch.object(
            wayland, "_get_wayland_display", return_value=display
        ), mock.patch.object(
            wayland, "DecorationManager"
        ) as manager, mock.patch.object(
            wayland, "_watch_windows"
        ) as watch:
            manager.return_value.proxy = proxy
            wayland.fix_decorations()
        return watch.called

    def test_old_gtk(self):
        self.assertTrue(self.is_fixed(mock.Mock(spec=[])))

    def test_new_gtk(self):
        """GTK 3.24 already asks for the decorations."""
        gdk = mock.Mock(spec=["gdk_wayland_window_announce_ssd"])
        self.assertFalse(self.is_fixed(gdk))

    def test_not_needed(self):
        """X11, or a compositor that does not decorate the windows."""
        self.assertFalse(self.is_fixed(mock.Mock(spec=[]), display=None))
        self.assertFalse(self.is_fixed(mock.Mock(spec=[]), proxy=None))

    def test_other_systems(self):
        with mock.patch.object(wx, "PlatformInfo", ("__WXMSW__",)), mock.patch.object(
            wayland.ctypes, "CDLL"
        ) as library:
            wayland.fix_decorations()
        library.assert_not_called()

    def test_missing_library(self):
        with mock.patch.object(wx, "PlatformInfo", ("gtk3",)), mock.patch.object(
            wayland.ctypes, "CDLL", side_effect=OSError
        ):
            wayland.fix_decorations()


class Compositor(threading.Thread):
    """Minimal server, it saves the requests: object, number and arguments."""

    def __init__(self, connection, interfaces):
        super().__init__(daemon=True)
        self.connection = connection
        self.interfaces = interfaces
        self.requests = []

    def send(self, target: int, event: int, arguments: bytes) -> None:
        size = 8 + len(arguments)
        self.connection.sendall(
            struct.pack("=II", target, size << 16 | event) + arguments
        )

    def run(self) -> None:
        data = b""
        while True:
            received = self.connection.recv(4096)
            if not received:
                return
            data += received
            while len(data) >= 8:
                target, header = struct.unpack("=II", data[:8])
                size = header >> 16
                if len(data) < size:
                    break
                self.reply(target, header & 0xFFFF, data[8:size])
                data = data[size:]

    def reply(self, target: int, number: int, arguments: bytes) -> None:
        self.requests.append((target, number, arguments))
        if target != 1:
            return
        new_id = struct.unpack("=I", arguments)[0]
        if number == 0:  # sync
            self.send(new_id, 0, struct.pack("=I", 0))
        else:  # get_registry
            for index, interface in enumerate(self.interfaces, 1):
                text = interface + b"\0" * (4 - len(interface) % 4)
                self.send(
                    new_id,
                    0,
                    struct.pack("=II", index, len(interface) + 1)
                    + text
                    + struct.pack("=I", 1),
                )


@unittest.skipIf(LIBRARY is None, "libwayland-client")
class TestDecorationManager(unittest.TestCase):
    def connect(self, *interfaces: bytes):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        compositor = Compositor(server, interfaces)
        compositor.start()
        pointer = ctypes.c_void_p
        connect = wayland._declare(
            LIBRARY, "wl_display_connect_to_fd", pointer, ctypes.c_int
        )
        self.roundtrip = wayland._declare(
            LIBRARY, "wl_display_roundtrip", ctypes.c_int, pointer
        )
        disconnect = wayland._declare(LIBRARY, "wl_display_disconnect", None, pointer)
        display = connect(client.detach())
        self.addCleanup(compositor.join, 5)
        self.addCleanup(disconnect, display)
        return compositor, display

    def test_decorate(self):
        compositor, display = self.connect(b"wl_compositor", wayland.MANAGER_NAME)
        manager = wayland.DecorationManager(LIBRARY, display)
        self.assertTrue(manager.proxy)

        # Any object is valid as the surface for the library
        manager.decorate(manager.proxy)
        self.assertGreaterEqual(self.roundtrip(display), 0)

        requests = [item for item in compositor.requests if item[0] != 1]
        bind, create, request_mode = requests
        # Number of the global, its name with the size, the version and the new ID
        self.assertEqual(struct.unpack("=I", bind[2][:4])[0], 2)
        self.assertIn(wayland.MANAGER_NAME + b"\0", bind[2])
        manager_id = struct.unpack("=I", bind[2][-4:])[0]

        self.assertEqual(create[:2], (manager_id, 0))
        decoration_id, surface_id = struct.unpack("=II", create[2])
        self.assertEqual(surface_id, manager_id)
        self.assertEqual(request_mode, (decoration_id, 1, struct.pack("=I", 2)))

    def test_unavailable(self):
        _compositor, display = self.connect(b"wl_compositor")
        self.assertIsNone(wayland.DecorationManager(LIBRARY, display).proxy)


@unittest.skipUnless("gtk3" in wx.PlatformInfo, "GTK 3")
class TestApp(unittest.TestCase):
    SCRIPT = """
import sys
from unittest import mock
sys.path.insert(0, sys.argv[1])
import wx
from youtube_dl_gui import wayland
with mock.patch.object(wayland, "fix_decorations") as fix:
    from youtube_dl_gui.app import BaseApp
print(fix.call_count)
for has_x11, has_wayland in ((True, False), (False, True), (False, False)):
    with mock.patch.object(
        wx.App, "IsDisplayAvailable", return_value=has_x11
    ), mock.patch.object(wayland, "is_available", return_value=has_wayland):
        print(BaseApp.IsDisplayAvailable())
"""

    def test_start(self):
        with tempfile.TemporaryDirectory() as directory:
            environ = {**os.environ, "HOME": directory}
            environ.pop("XDG_CONFIG_HOME", None)
            result = subprocess.run(
                [sys.executable, "-c", self.SCRIPT, str(PATH.parent)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=environ,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["1", "True", "True", "False"])


if __name__ == "__main__":
    unittest.main()
