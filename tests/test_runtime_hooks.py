#!/usr/bin/env python3
"""Tests of the hooks that only run in the executables of the releases."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).parent.parent / "runtime_hooks" / "system_modules.py"

VARIABLES = {
    "GIO_MODULE_DIR": "/own/gio",
    "GIO_EXTRA_MODULES": "/own/extra",
    "GDK_PIXBUF_MODULE_FILE": "/own/loaders.cache",
    "GDK_PIXBUF_MODULEDIR": "/own/loaders",
}

# Print the path of the libraries of the system
FIND_LIBRARIES = """
import ctypes, os
for name in ("libgio-2.0.so.0", "libgdk_pixbuf-2.0.so.0"):
    ctypes.CDLL(name)
for line in open("/proc/self/maps"):
    if "libgio-2.0.so" in line or "libgdk_pixbuf-2.0.so" in line:
        print(line.split(maxsplit=5)[5].strip())
"""

# Run the hook like PyInstaller and then use the libraries like GTK
RUN_HOOK = """
import ctypes, json, os, runpy, sys
hook, directory = sys.argv[1:]
if directory:
    sys._MEIPASS = directory
before = dict(os.environ)
runpy.run_path(hook)
result = {"same_environment": dict(os.environ) == before}
# The programs started by yt-dlg use the environment of C
getenv = ctypes.CDLL(None).getenv
getenv.restype = ctypes.c_char_p
result["same_c_environment"] = all(
    getenv(name.encode()) == (before[name].encode() if name in before else None)
    for name in %r
)
if os.listdir(directory):
    pixbuf = ctypes.CDLL("libgdk_pixbuf-2.0.so.0")
    glib = ctypes.CDLL("libglib-2.0.so.0")
    gio = ctypes.CDLL("libgio-2.0.so.0")
    for library, name, arguments, restype in (
        (pixbuf, "gdk_pixbuf_get_formats", [], ctypes.c_void_p),
        (glib, "g_slist_length", [ctypes.c_void_p], ctypes.c_uint),
        (glib, "g_slist_nth_data", [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p),
        (pixbuf, "gdk_pixbuf_format_get_name", [ctypes.c_void_p], ctypes.c_char_p),
        (gio, "g_vfs_get_default", [], ctypes.c_void_p),
    ):
        function = getattr(library, name)
        function.argtypes, function.restype = arguments, restype
    formats = pixbuf.gdk_pixbuf_get_formats()
    result["formats"] = [
        pixbuf.gdk_pixbuf_format_get_name(glib.g_slist_nth_data(formats, i)).decode()
        for i in range(glib.g_slist_length(formats))
    ]
    gio.g_vfs_get_default()
    maps = open("/proc/self/maps").read()
    result["modules"] = [
        name for name in ("gvfs", "dconf", "librsvg", "pixbufloader") if name in maps
    ]
print(json.dumps(result))
""" % (
    tuple(VARIABLES),
)


@unittest.skipUnless(sys.platform == "linux", "Only for the Linux executable")
class TestSystemModules(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.environment = {
            name: value for name, value in os.environ.items() if name not in VARIABLES
        }

    def run_hook(self, **variables):
        process = subprocess.run(
            [sys.executable, "-c", RUN_HOOK, str(HOOK), str(self.directory)],
            env={**self.environment, **variables},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    def add_libraries(self):
        process = subprocess.run(
            [sys.executable, "-c", FIND_LIBRARIES],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
        )

        if process.returncode:
            self.skipTest("GTK is not installed")

        for path in set(process.stdout.split("\n")) - {""}:
            name = Path(path).name.split(".so")[0] + ".so.0"
            (self.directory / name).symlink_to(path)

    def test_modules_are_not_loaded(self):
        """The SVG loader of the system closed yt-dlg in the preferences."""
        self.add_libraries()

        for variables in ({}, VARIABLES):
            with self.subTest(variables=variables):
                result = self.run_hook(**variables)
                self.assertEqual(result["modules"], [])
                self.assertNotIn("svg", result["formats"])
                self.assertIn("png", result["formats"])
                self.assertTrue(result["same_environment"])
                self.assertTrue(result["same_c_environment"])

    def test_without_libraries(self):
        for variables in ({}, VARIABLES):
            with self.subTest(variables=variables):
                result = self.run_hook(**variables)
                self.assertTrue(result["same_environment"])
                self.assertTrue(result["same_c_environment"])

    def test_release_uses_the_hook(self):
        root = HOOK.parent.parent
        release = (root / ".github" / "workflows" / "release.yml").read_text("utf-8")
        self.assertIn(f"--runtime-hook=runtime_hooks/{HOOK.name}", release)


if __name__ == "__main__":
    unittest.main()
