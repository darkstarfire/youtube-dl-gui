"""Contains test cases for the darktheme.py module."""

import json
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

from youtube_dl_gui import darktheme, mainframe
from youtube_dl_gui.icons import (
    CIRCLE_ICONS,
    LINE_COLOURS,
    LINE_ICONS,
    MOON,
    SUN,
    SYMBOL_COLOURS,
    get_icon,
)
from youtube_dl_gui.models import DownloadState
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

    def test_back_to_the_system(self):
        """The theme of the system has to be selected again after other theme."""
        app = mock.Mock(spec=["SetAppearance"])
        with mock.patch.object(darktheme, "IS_WINDOWS", False), mock.patch.object(
            darktheme, "_is_gtk", return_value=False
        ), mock.patch.object(wx.App, "Appearance", create=True) as appearance:
            for theme in ("dark", "system", "system"):
                darktheme.apply_theme(app, theme)
            self.assertEqual(
                [call[0][0] for call in app.SetAppearance.call_args_list],
                [appearance.Dark, appearance.System],
            )

    def test_windows_theme(self):
        """The native theme does not change while there are windows."""
        with mock.patch.object(darktheme, "IS_WINDOWS", True), mock.patch.object(
            wx.SystemSettings, "GetAppearance"
        ) as get_appearance:
            appearance = get_appearance.return_value
            appearance.IsDark.return_value = True
            appearance.AreAppsDark.return_value = False
            self.assertFalse(darktheme.is_dark("light"))
            self.assertTrue(darktheme.is_dark("dark"))
            self.assertFalse(darktheme.is_dark("system"))

            # wxPython 4.2
            del appearance.AreAppsDark
            self.assertTrue(darktheme.is_dark("system"))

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

    # The window is open while the theme changes
    HOT_SCRIPT = """
import sys
import tempfile
import wx
sys.path.insert(0, sys.argv[1])
from youtube_dl_gui.darktheme import is_dark
from youtube_dl_gui.mainframe import MainFrame
from youtube_dl_gui.optionsframe import PreferencesDialog
from youtube_dl_gui.optionsmanager import OptionsManager

def get_brightness(panel):
    size = panel.GetClientSize()
    bitmap = wx.Bitmap(size.width, size.height)
    wx.MemoryDC(bitmap).Blit(0, 0, size.width, size.height, wx.ClientDC(panel), 0, 0)
    image = bitmap.ConvertToImage()
    return image.GetRed(size.width // 2, size.height - 2)

app = wx.App()
window = MainFrame(OptionsManager(tempfile.mkdtemp(dir=sys.argv[2])))
window.SetPosition((0, 0))
window.Show()
dialog = PreferencesDialog(window, window.opt_manager)
dialog.SetPosition((window.GetSize().width + 20, 0))
dialog.Show()
first = is_dark()
for theme in ("dark", "light", "dark", "system", "light", "system"):
    window.set_theme(theme)
    for _index in range(10):
        wx.Yield()
        wx.MilliSleep(10)
    expected = first if theme == "system" else theme == "dark"
    print(
        theme,
        (get_brightness(dialog.categories) < 128) == expected,
        is_dark() == expected,
        (get_brightness(window.footer) < 128) == expected,
    )
window.close()
"""

    def test_open_window(self):
        for system in (
            "gtk-theme-name=Adwaita",
            "gtk-theme-name=Adwaita-dark",
            "gtk-theme-name=Adwaita\ngtk-application-prefer-dark-theme=true",
        ):
            with self.subTest(system=system):
                with tempfile.TemporaryDirectory() as directory:
                    result = self.get_result(directory, system, self.HOT_SCRIPT)
                lines = result.splitlines()
                self.assertEqual(len(lines), 6)
                for line in lines:
                    self.assertTrue(line.endswith(" True True True"), result)

    def get_result(self, theme: str, gtk_settings: str, script: str = SCRIPT) -> str:
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory, ".config", "gtk-3.0", "settings.ini")
            settings.parent.mkdir(parents=True)
            settings.write_text(f"[Settings]\n{gtk_settings}\n", encoding="utf-8")
            environ = {**os.environ, "HOME": directory}
            for name in ("GTK_THEME", "XDG_CONFIG_HOME"):
                environ.pop(name, None)
            result = subprocess.run(
                [sys.executable, "-c", script, str(PATH.parent), theme],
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

    ICONS_SCRIPT = """
import sys
import wx
sys.path.insert(0, sys.argv[1])
from youtube_dl_gui import darktheme
app = wx.App()
gtk, gobject, settings = darktheme._load_gtk()
calls = []

class Library:
    gtk_get_minor_version = staticmethod(lambda: int(sys.argv[2]))

    def __getattr__(self, name):
        calls.append(name)
        return getattr(gtk, name)

darktheme._load_gtk = lambda: (Library(), gobject, settings)
darktheme.fix_gtk_icons()
frame = wx.Frame(None)
wx.SpinCtrl(frame)
frame.Show()
wx.SafeYield()
print("gtk_style_context_add_provider_for_screen" in calls)
"""

    def test_icons_of_the_numbers(self):
        """The old versions of GTK use other icon, a cross in some themes."""
        for version, is_changed in ((22, True), (24, False)):
            with self.subTest(version=version):
                result = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        self.ICONS_SCRIPT,
                        str(Path(__file__).parent.parent),
                        str(version),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), str(is_changed))
                # The CSS is valid
                self.assertNotIn("CssProvider", result.stderr)
                self.assertNotIn("parsing", result.stderr)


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


class TestIcons(OptionsTestCase):
    @staticmethod
    def get_pixels(name: str, dark: bool, scale: int = 1) -> tuple:
        """Return the alpha channel and the brightness of the opaque pixels."""
        size = get_icon(name, dark).GetDefaultSize()
        image = (
            get_icon(name, dark)
            .GetBitmap(wx.Size(size.width * scale, size.height * scale))
            .ConvertToImage()
        )
        alpha, data = bytes(image.GetAlpha()), bytes(image.GetData())
        return alpha, [data[i * 3] for i, value in enumerate(alpha) if value > 200]

    def test_icons_are_drawn(self):
        """The icons need neither files nor the theme of the system."""
        with mock.patch.object(
            wx.BitmapBundle, "FromSVGFile", side_effect=AssertionError
        ), mock.patch.object(wx.ArtProvider, "GetBitmap", side_effect=AssertionError):
            shapes = set()
            for name in LINE_ICONS:
                for scale in (1, 2):
                    alpha, light = self.get_pixels(name, False, scale)
                    self.assertTrue(light)
                    self.assertLess(max(light), 100)
                    _alpha, dark = self.get_pixels(name, True, scale)
                    self.assertTrue(dark)
                    self.assertGreater(min(dark), 150)
                    shapes.add(alpha)
            self.assertEqual(len(shapes), len(LINE_ICONS) * 2)

            for name in CIRCLE_ICONS:
                for dark in (False, True):
                    # The symbol is lighter than the circle only in the light theme
                    _alpha, reds = self.get_pixels(name, dark, 2)
                    symbol = [red for red in reds if (red < 90 if dark else red > 200)]
                    self.assertGreater(len(symbol), 10, name)

                self.assertNotEqual(
                    self.get_pixels(name, False), self.get_pixels(name, True)
                )

    def test_nothing_uses_the_icons_of_the_system(self):
        for path in (PATH.parent / "youtube_dl_gui").glob("*.py"):
            code = path.read_text(encoding="utf-8")
            for name in ("ArtProvider", "FromSVGFile", "ICON_EXCLAMATION"):
                self.assertNotIn(name, code, path.name)

    def test_contrast(self):
        """Use the limits of the WCAG for the texts (4.5) and the images (3)."""

        def get_luminance(colour: str) -> float:
            values = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
            red, green, blue = (
                v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                for v in values
            )
            return 0.2126 * red + 0.7152 * green + 0.0722 * blue

        def get_contrast(*colours: str) -> float:
            dark, light = sorted(map(get_luminance, colours))
            return (light + 0.05) / (dark + 0.05)

        # Backgrounds of the windows, the buttons and the selected rows
        for index, (background, button, selection) in enumerate(
            (("#ffffff", "#e8eaed", "#3584e4"), ("#353535", "#454545", "#15539e"))
        ):
            for colour in (background, button):
                self.assertGreater(get_contrast(LINE_COLOURS[index], colour), 4.5)
            symbol = SYMBOL_COLOURS[index]
            for name, (colours, _symbol) in CIRCLE_ICONS.items():
                with self.subTest(name=name, dark=bool(index)):
                    circle = colours[index]
                    self.assertGreater(get_contrast(circle, symbol), 4.5)
                    self.assertGreater(get_contrast(circle, background), 3)
                    self.assertGreater(
                        max(
                            get_contrast(circle, selection),
                            get_contrast(symbol, selection),
                        ),
                        3,
                    )


class TestHotTheme(OptionsTestCase):
    """Change the theme of the open window. The native theme is simulated."""

    def setUp(self):
        super().setUp()
        self.system_dark = self.native_dark = False
        self.applied = []

        def apply_theme(_app, theme):
            self.applied.append(theme)
            self.native_dark = (
                self.system_dark if theme == "system" else theme == "dark"
            )

        for target, name, value in (
            (mainframe, "apply_theme", apply_theme),
            (darktheme, "IS_WINDOWS", False),
            (darktheme, "_is_system_dark", lambda: self.native_dark),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, theme: str = "system", dark: bool = False):
        self.options["theme"] = theme
        self.system_dark = self.native_dark = dark
        return mainframe.MainFrame(self.opt_manager)

    @staticmethod
    def click(button: wx.Button) -> None:
        event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button.GetId())
        event.SetEventObject(button)
        button.ProcessEvent(event)

    def read_theme(self) -> str:
        with open(self.opt_manager.settings_file, encoding="utf-8") as settings:
            return json.load(settings)["theme"]

    def assert_theme(self, window, dark: bool) -> None:
        self.assertEqual(window._dark_mode, dark)
        add = window.add_panel
        rows = window.queue_panel.rows.values()
        panels = (add, window.queue_panel, window.action_bar, *rows)
        for panel in (*panels, window.footer):
            self.assertEqual(panel._dark, dark)
        self.assertEqual(
            window.footer._icons[window.footer.theme], MOON if dark else SUN
        )
        self.assertIn("light" if dark else "dark", window.footer.theme.GetToolTipText())

    def test_button(self):
        window = self.create("light")
        self.assert_theme(window, False)
        for theme in ("dark", "light", "dark"):
            self.click(window.footer.theme)
            self.assertEqual(self.options["theme"], theme)
            self.assertEqual(self.read_theme(), theme)
            self.assert_theme(window, theme == "dark")
        self.assertEqual(self.applied, ["dark", "light", "dark"])

    def test_button_from_the_system_theme(self):
        for dark, expected in ((True, "light"), (False, "dark")):
            with self.subTest(dark=dark):
                window = self.create("system", dark)
                self.assert_theme(window, dark)
                self.click(window.footer.theme)
                self.assertEqual(self.read_theme(), expected)
                self.assert_theme(window, not dark)

    def test_every_icon_is_loaded_again(self):
        window = self.create()
        window.action_bar.set_can_resume(True)
        with mock.patch("youtube_dl_gui.panels.get_icon", wraps=get_icon) as load:
            window.set_theme("dark")
        self.assertTrue(all(call[0][1] for call in load.call_args_list))
        names = {call[0][0] for call in load.call_args_list}
        # The icons of the current state, not the ones of the first one
        self.assertLessEqual({"play", "stop", "retry", "log", "cancel", MOON}, names)
        self.assertNotIn("pause", names)

    def test_state_is_kept(self):
        window = self.create()
        with mock.patch.object(window.controller, "start"):
            window.controller.add(["a", "b"])
        window._on_queue_list()
        item = window.controller.downloads.get_items()[1]
        item.state = DownloadState.FAILED
        item.error_message = "Private"
        window.queue_panel.update([item.object_id])
        window.queue_panel.select([item.object_id])
        window.queue_panel.update_detail()
        window.add_panel.urls.SetValue("https://example.com")
        window._show_error("error")
        window.set_theme("dark")
        self.assertEqual(window.add_panel.urls.GetValue(), "https://example.com")
        self.assertTrue(window.info_bar.IsShown())
        self.assertEqual(window.queue_panel.get_selection(), [item])
        self.assertTrue(window.queue_panel.detail.IsShown())
        self.assert_theme(window, True)
        # The icons of the rows are the ones of the new theme
        row = window.queue_panel.rows[item.object_id]
        self.assertTrue(row.is_selected)
        bitmap = row.status_icon.GetBitmap()
        expected = get_icon("FAILED", True).GetBitmap(bitmap.GetSize())
        self.assertEqual(
            bytes(bitmap.ConvertToImage().GetData()),
            bytes(expected.ConvertToImage().GetData()),
        )

    def test_colours_of_the_rows(self):
        """The text can be read, also when the row is selected."""

        def get_contrast(first, second) -> float:
            values = [
                0.2126 * r**2.2 + 0.7152 * g**2.2 + 0.0722 * b**2.2
                for r, g, b in (
                    [value / 255 for value in colour.Get()[:3]]
                    for colour in (first, second)
                )
            ]
            return (max(values) + 0.05) / (min(values) + 0.05)

        # The colours of the desktop where the tests run are not used
        native_colours = {
            wx.SYS_COLOUR_LISTBOX: ("#ffffff", "#2d2d2d"),
            wx.SYS_COLOUR_LISTBOXTEXT: ("#000000", "#ffffff"),
            wx.SYS_COLOUR_HIGHLIGHT: ("#3584e4", "#15539e"),
        }
        get_colour = wx.SystemSettings.GetColour

        def get_native_colour(index):
            if index in native_colours:
                return wx.Colour(native_colours[index][self.native_dark])
            return get_colour(index)

        for native_dark in (False, True):
            with mock.patch.object(darktheme, "IS_WINDOWS", True), mock.patch.object(
                mainframe, "apply_theme", lambda *_args: None
            ), mock.patch.object(wx.SystemSettings, "GetColour", get_native_colour):
                window = self.create(dark=native_dark)
                window.controller.add(["a", "b"])
                row, other = window.queue_panel.rows.values()
                window.queue_panel.select([row.item.object_id])

                for theme in ("dark", "light", "dark"):
                    with self.subTest(native_dark=native_dark, theme=theme):
                        window.set_theme(theme)
                        self.assertNotEqual(
                            row.GetBackgroundColour(), other.GetBackgroundColour()
                        )
                        is_dark = sum(other.GetBackgroundColour().Get()[:3]) < 384
                        self.assertEqual(is_dark, theme == "dark")
                        for text in (row.title, row.detail, other.title, other.status):
                            self.assertGreater(
                                get_contrast(
                                    text.GetForegroundColour(),
                                    text.GetBackgroundColour(),
                                ),
                                4.5,
                            )

    def test_settings_cannot_be_saved(self):
        window = self.create()
        with mock.patch.object(
            self.opt_manager, "save_to_file", side_effect=OSError("full")
        ):
            self.click(window.footer.theme)
        self.assert_theme(window, True)
        self.assertEqual(window._notice, "error")

    def test_unavailable(self):
        for available in (True, False):
            with self.subTest(available=available), mock.patch.object(
                mainframe, "can_change_theme", return_value=available
            ):
                self.assertIs(self.create().footer.theme.IsEnabled(), available)

    def open_preferences(self, window, theme=None) -> int:
        """Accept the dialog with the theme. Return the theme that it was showing."""
        shown = []

        def show(dialog):
            control = dialog.pages[0].theme
            shown.append(control.GetSelection())
            if theme is None:
                return wx.ID_CANCEL
            control.SetSelection(("system", "light", "dark").index(theme))
            with mock.patch.object(dialog, "EndModal"):
                dialog.accept()
            return wx.ID_OK

        with mock.patch.object(PreferencesDialog, "ShowModal", show), mock.patch.object(
            window.controller, "check_requirements"
        ):
            window.show_preferences()
        return shown[0]

    def test_preferences(self):
        window = self.create()
        self.assertEqual(self.open_preferences(window, "dark"), 0)
        self.assert_theme(window, True)
        self.click(window.footer.theme)
        self.assertEqual(self.open_preferences(window), 1)
        self.assertEqual(self.open_preferences(window, "system"), 1)
        self.assert_theme(window, False)
        # Without changes there is nothing to apply
        self.open_preferences(window, "system")
        self.assertEqual(self.applied, ["dark", "light", "system"])

    def test_the_system_theme_changes(self):
        window = self.create()
        self.native_dark = True
        window._follow_system_theme()
        self.assert_theme(window, True)
        self.assertEqual(self.options["theme"], "system")
        self.assertEqual(self.applied, [])

    def test_windows(self):
        """The colours of the widgets change, but only if they are not native."""
        window = self.create()
        dialog = PreferencesDialog(window, self.opt_manager)
        window._show_error("error")
        text = window.add_panel.urls
        native = text.GetBackgroundColour()

        with mock.patch.object(darktheme, "IS_WINDOWS", True), mock.patch.object(
            mainframe, "apply_theme", lambda *_args: None
        ), mock.patch.object(wx.SystemSettings, "GetAppearance") as appearance:
            appearance.return_value.AreAppsDark.return_value = False
            window.set_theme("dark")
            self.assert_theme(window, True)
            for widget in (text, dialog, window.queue_panel.view, window.footer.text):
                self.assertEqual(
                    widget.GetBackgroundColour(), darktheme.DARK_BACKGROUND_COLOUR
                )
            self.assertEqual(
                window.footer.theme.GetBackgroundColour(),
                darktheme.DARK_BACKGROUND_COLOUR_BUTTON,
            )
            window.set_theme("light")
            self.assert_theme(window, False)
            self.assertEqual(text.GetBackgroundColour(), native)

            # yt-dlg was started with the native dark theme
            self.native_dark = True
            window.set_theme("light")
            self.assertEqual(
                text.GetBackgroundColour(), darktheme.LIGHT_BACKGROUND_COLOUR
            )
            window.set_theme("dark")
            self.assertFalse(text.UseBackgroundColour())


if __name__ == "__main__":
    unittest.main()
