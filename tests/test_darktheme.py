"""Contains test cases for the darktheme.py module."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_mainframe import OptionsTestCase
from youtube_dl_gui import darktheme
from youtube_dl_gui.optionsframe import PreferencesDialog


class TestApplyTheme(unittest.TestCase):
    """Simulate the systems and the versions of wxPython."""

    def apply(self, theme: str, windows: bool, gtk: bool, native: bool = True):
        app = mock.Mock(spec=["SetAppearance"] if native else [])
        with mock.patch.object(darktheme, "IS_WINDOWS", windows), mock.patch.object(
            darktheme, "_is_gtk", return_value=gtk
        ), mock.patch.object(
            darktheme, "_apply_gtk_theme"
        ) as mock_gtk, mock.patch.object(
            wx.App, "Appearance", create=True
        ) as appearance:
            darktheme.apply_theme(app, theme)
            names = {
                appearance.System: "s",
                appearance.Light: "l",
                appearance.Dark: "d",
            }
            calls = (
                [names[call[0][0]] for call in app.SetAppearance.call_args_list]
                if native
                else []
            )
        return calls, [call[0][0] for call in mock_gtk.call_args_list]

    def test_native(self):
        for theme, expected in (("light", ["l"]), ("dark", ["d"])):
            self.assertEqual(self.apply(theme, True, False), (expected, []))
            self.assertEqual(self.apply(theme, False, False), (expected, []))
            self.assertEqual(
                self.apply(theme, False, True), (expected, [theme == "dark"])
            )

    def test_system(self):
        """Only Windows needs to be told to follow the system."""
        self.assertEqual(self.apply("system", True, False), (["s"], []))
        self.assertEqual(self.apply("system", False, True), ([], []))
        self.assertEqual(self.apply("system", False, False), ([], []))

    def test_old_wxpython(self):
        for theme in ("system", "light", "dark"):
            self.assertEqual(self.apply(theme, True, False, False), ([], []))
            self.assertEqual(self.apply(theme, False, False, False), ([], []))
        self.assertEqual(self.apply("system", False, True, False), ([], []))
        self.assertEqual(self.apply("dark", False, True, False), ([], [True]))
        self.assertEqual(self.apply("light", False, True, False), ([], [False]))

    def test_missing_gtk_library(self):
        with mock.patch.object(darktheme.ctypes, "CDLL", side_effect=OSError):
            darktheme._apply_gtk_theme(True)


@unittest.skipUnless("gtk3" in wx.PlatformInfo, "GTK 3")
class TestGtk(unittest.TestCase):
    SCRIPT = """
import sys
import wx
sys.path.insert(0, sys.argv[1])
from youtube_dl_gui.darktheme import apply_theme, is_dark
app = wx.App()
apply_theme(app, sys.argv[2])
frame = wx.Frame(None)
background, text = (
    wx.SystemSettings.GetColour(index).GetLuminance()
    for index in (wx.SYS_COLOUR_WINDOW, wx.SYS_COLOUR_WINDOWTEXT)
)
print(is_dark(), background < text, abs(background - text) > 0.5)
"""

    def get_result(self, theme: str, gtk_settings: str) -> str:
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory, ".config", "gtk-3.0", "settings.ini")
            settings.parent.mkdir(parents=True)
            settings.write_text(f"[Settings]\n{gtk_settings}\n", encoding="utf-8")
            environ = {**os.environ, "HOME": directory}
            for name in ("GTK_THEME", "XDG_CONFIG_HOME"):
                environ.pop(name, None)
            result = subprocess.run(
                [sys.executable, "-c", self.SCRIPT, str(PATH.parent), theme],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=environ,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_themes(self):
        for system in (
            "gtk-theme-name=Adwaita",
            "gtk-theme-name=Adwaita-dark",
            "gtk-theme-name=Adwaita\ngtk-application-prefer-dark-theme=true",
        ):
            with self.subTest(system=system):
                self.assertEqual(self.get_result("light", system), "False False True")
                self.assertEqual(self.get_result("dark", system), "True True True")


class TestPreferences(OptionsTestCase):
    def test_theme(self):
        dialog = PreferencesDialog(self.frame, self.opt_manager)
        page = dialog.pages[0]
        self.assertEqual(page.theme.GetSelection(), 0)

        with mock.patch.object(dialog, "EndModal"):
            for index, theme in enumerate(("system", "light", "dark")):
                page.theme.SetSelection(index)
                dialog.accept()
                self.assertEqual(self.options["theme"], theme)

        dialog.reset_page(page)
        self.assertEqual(page.theme.GetSelection(), 0)

    def test_unavailable(self):
        with mock.patch.object(darktheme, "IS_WINDOWS", False), mock.patch.object(
            darktheme, "_is_gtk", return_value=False
        ):
            self.assertEqual(
                darktheme.can_change_theme(), hasattr(wx.App, "SetAppearance")
            )


if __name__ == "__main__":
    unittest.main()
