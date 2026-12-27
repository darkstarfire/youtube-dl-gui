"""Contains test cases for the contrast.py module and the widgets that use it."""

import itertools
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
from tests.wtc import WidgetTestCase

from youtube_dl_gui import contrast, darktheme
from youtube_dl_gui.icons import APP_ICON_SIZES, CIRCLE_ICONS, get_app_icons
from youtube_dl_gui.panels import NoticeBar

# Window, text and selection of real themes, and other ones that can't be read
THEMES = (
    ("#ececee", "#18181c", "#b5d5ff"),
    ("#f6f5f4", "#2e3436", "#3584e4"),
    ("#cecece", "#212121", "#398ee7"),
    ("#353535", "#eeeeec", "#15539e"),
    ("#202326", "#fcfcfc", "#3daee9"),
    ("#ffffff", "#ffffff", "#ffffff"),
    ("#000000", "#000000", "#000000"),
    ("#777777", "#777777", "#777777"),
    ("#0000ff", "#ff0000", "#00ff00"),
)


class TestContrast(WidgetTestCase):
    def test_contrast(self):
        get_contrast = contrast.get_contrast
        self.assertAlmostEqual(get_contrast(contrast.BLACK, contrast.WHITE), 21)
        self.assertAlmostEqual(get_contrast(contrast.WHITE, contrast.WHITE), 1)
        # Example of the WCAG
        grey = wx.Colour("#767676")
        self.assertAlmostEqual(get_contrast(grey, contrast.WHITE), 4.54, 2)

    def test_ensure_contrast(self):
        values = [
            wx.Colour(*rgb) for rgb in itertools.product((0, 90, 180, 255), repeat=3)
        ]
        for colour, background in itertools.product(values, values):
            result = contrast.ensure_contrast(colour, background)
            self.assertGreaterEqual(contrast.get_contrast(result, background), 4.5)
        # The valid colours don't change
        blue = wx.Colour("#1967d2")
        self.assertEqual(contrast.ensure_contrast(blue, contrast.WHITE), blue)

    def test_buttons(self):
        for theme in THEMES:
            window, text, accent = map(wx.Colour, theme)
            colours = contrast.get_button_colours(window, text, accent)
            with self.subTest(theme=theme):
                for name in ("background", "hover", "pressed"):
                    self.assertGreaterEqual(
                        contrast.get_contrast(colours.text, getattr(colours, name)),
                        4.5,
                        name,
                    )
                self.assertGreaterEqual(
                    contrast.get_contrast(
                        colours.disabled_text, colours.disabled_background
                    ),
                    4.5,
                )
                self.assertGreaterEqual(contrast.get_contrast(colours.focus, window), 3)
                self.assertNotEqual(colours.text, colours.disabled_text)

    def test_disabled_icons(self):
        """The colour that is seen after the transparency that wx adds."""
        for theme in THEMES[:5]:
            colours = contrast.get_button_colours(*map(wx.Colour, theme))
            background = colours.disabled_background
            icon = contrast.get_faded_colour(colours.disabled_text, background)
            seen = contrast.blend(icon, background, 0.5)
            with self.subTest(theme=theme):
                self.assertGreaterEqual(contrast.get_contrast(seen, background), 3)


class TestNoticeBar(WidgetTestCase):
    def create(self, message="A new version", dark=False, labels=("Update", "Close")):
        self.frame.SetClientSize(wx.Size(600, 300))
        bar = NoticeBar(self.frame, dark)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(bar, 0, wx.EXPAND)
        self.frame.SetSizer(sizer)
        for index, label in enumerate(labels):
            bar.add_button(5000 + index, label)
        bar.show_message(message, "INFORMATION")
        return bar

    def test_colours(self):
        for dark in (False, True):
            bar = self.create(dark=dark)
            for name, (colours, _symbol) in CIRCLE_ICONS.items():
                bar.show_message("Message", name)
                background = bar.GetBackgroundColour()
                with self.subTest(name=name, dark=dark):
                    self.assertEqual(bar.text.GetBackgroundColour(), background)
                    text = bar.text.GetForegroundColour()
                    self.assertGreaterEqual(
                        contrast.get_contrast(text, background), 4.5
                    )
                    self.assertGreaterEqual(
                        contrast.get_contrast(wx.Colour(colours[dark]), background), 3
                    )

    def test_buttons(self):
        bar = self.create()
        self.assertTrue(bar.IsShown())
        self.assertEqual([item.GetLabel() for item in bar.buttons], ["Update", "Close"])
        pressed = []
        self.frame.Bind(wx.EVT_BUTTON, lambda event: pressed.append(event.GetId()))
        for button in bar.buttons:
            event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button.GetId())
            button.ProcessEvent(event)
        self.assertEqual(pressed, [5000, 5001])

        bar.dismiss()
        self.assertFalse(bar.IsShown())
        self.assertEqual(bar.buttons, [])
        self.assertEqual(len(bar.GetChildren()), 2)

    def test_long_message(self):
        """The whole message and the buttons can be seen."""
        height = self.create().GetSize().height
        for labels in (("Close",), ("A long label " * 3, "Another label " * 2)):
            message = "A message with many words. " * 8
            bar = self.create(message, labels=labels)
            width = self.frame.GetClientSize().width
            with self.subTest(labels=labels):
                self.assertIn("\n", bar.text.GetLabel())
                self.assertEqual(
                    bar.text.GetLabel().replace("\n", " ").split(), message.split()
                )
                self.assertGreater(bar.GetSize().height, height)
                for child in (bar.text, *bar.buttons):
                    rect = child.GetRect()
                    self.assertGreaterEqual(rect.width, child.GetBestSize().width)
                    self.assertLessEqual(rect.x + rect.width, width)
                    self.assertLessEqual(rect.y + rect.height, bar.GetSize().height)
                for button in bar.buttons:
                    self.assertFalse(button.GetRect().Intersects(bar.text.GetRect()))

    def test_resize(self):
        message = "A message with some words. " * 3
        bar = self.create(message)
        heights = []
        for width in (900, 420, 900):
            self.frame.SetClientSize(wx.Size(width, 300))
            bar.SetSize(wx.Size(width, -1))
            self.assertEqual(bar._width, width)
            heights.append(bar.GetBestSize().height)
            for button in bar.buttons:
                self.assertLessEqual(button.GetRect().GetRight(), width)
        self.assertEqual(heights[0], heights[2])
        self.assertGreater(heights[1], heights[0])


class TestButton(WidgetTestCase):
    """The colours of the disabled buttons on Windows. The system is simulated."""

    def setUp(self):
        super().setUp()
        darktheme._colours.clear()
        self.addCleanup(darktheme._colours.clear)
        grey = wx.Colour("#6d6d6d")
        get_colour = wx.SystemSettings.GetColour
        for target, name, value in (
            (darktheme, "IS_WINDOWS", True),
            (darktheme, "_is_system_dark", lambda: False),
            (
                wx.SystemSettings,
                "GetColour",
                lambda index: (
                    grey if index == wx.SYS_COLOUR_GRAYTEXT else get_colour(index)
                ),
            ),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_text(self):
        button = darktheme.Button(self.frame, label="A & B")
        with mock.patch.object(button, "SetLabelMarkup") as set_markup:
            for dark in (True, False):
                set_markup.reset_mock()
                button.Enable()
                button.set_dark(dark)
                set_markup.assert_not_called()
                button.Disable()
                markup = set_markup.call_args[0][0]
                self.assertTrue(markup.endswith(">A &amp; B</span>"), markup)
                colours = darktheme.get_colours(dark)
                self.assertIn(
                    colours.disabled_text.GetAsString(wx.C2S_HTML_SYNTAX), markup
                )
                self.assertGreaterEqual(
                    contrast.get_contrast(
                        colours.disabled_text, colours.disabled_background
                    ),
                    4.5,
                )
        button.Enable()
        self.assertFalse(button.has_custom_text)
        self.assertEqual(button.GetLabel(), "A & B")

    def test_new_label(self):
        button = darktheme.Button(self.frame, label="Pause")
        button.set_dark(True)
        button.Disable()
        button.SetLabel("Resume")
        self.assertTrue(button.has_custom_text)
        self.assertEqual(button.GetLabelText(), "Resume")

    def test_background(self):
        """Windows can draw light buttons with the dark theme."""
        button = darktheme.Button(self.frame, label="Pause")
        button.set_dark(True)
        self.assertEqual(
            button.GetBackgroundColour(), darktheme.DARK_BACKGROUND_COLOUR_BUTTON
        )
        button.set_dark(False)
        self.assertNotEqual(
            button.GetBackgroundColour(), darktheme.DARK_BACKGROUND_COLOUR_BUTTON
        )


class TestAppIcon(OptionsTestCase):
    def test_sizes(self):
        icons = get_app_icons()
        self.assertEqual(icons.GetIconCount(), len(APP_ICON_SIZES))
        for size in APP_ICON_SIZES:
            icon = icons.GetIconOfExactSize(wx.Size(size, size))
            self.assertTrue(icon.IsOk(), size)
            bitmap = wx.Bitmap()
            bitmap.CopyFromIcon(icon)
            image = bitmap.ConvertToImage()
            centre, border = size // 2, size // 6
            # A white arrow over a red shape
            self.assertGreater(image.GetGreen(centre, centre), 200)
            self.assertGreater(image.GetRed(border, centre), 150)
            self.assertLess(image.GetGreen(border, centre), 80)


@unittest.skipUnless("gtk3" in wx.PlatformInfo, "Only for GTK")
class TestGtkTheme(unittest.TestCase):
    """Use a style sheet with the mistakes of real themes."""

    # The user style sheet has more priority than the themes
    CSS = """
window, dialog { background-color: %s; }
button, button:hover, infobar button { background: white; color: white; }
button label, button:hover label { color: white; }
button:disabled, entry:disabled { opacity: 0.4; color: #cccccc; }
button:disabled label { color: #dddddd; opacity: 0.5; }
"""

    SCRIPT = """
import ctypes, json, sys
import wx
sys.path.insert(0, sys.argv[1])
from youtube_dl_gui import darktheme
from youtube_dl_gui.contrast import get_contrast

app = wx.App()
theme = sys.argv[2]
darktheme.apply_theme(app, theme)
darktheme.fix_gtk_icons()
frame = wx.Frame(None)
panel = wx.Panel(frame)
buttons = [darktheme.Button(panel, label="Text"), darktheme.Button(panel, wx.ID_OK, "OK")]
entry = wx.TextCtrl(panel)
frame.Show()
darktheme.dark_mode(panel, theme == "dark")
wx.SafeYield()

gtk = darktheme._load_gtk()[0]
pointer = ctypes.c_void_p

class Rgba(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in "rgba"]

for name in ("get_color", "get_background_color", "get"):
    getattr(gtk, "gtk_style_context_" + name).restype = None
gtk.gtk_style_context_get_color.argtypes = [pointer, ctypes.c_uint, pointer]
gtk.gtk_style_context_get_background_color.argtypes = [pointer, ctypes.c_uint, pointer]
gtk.gtk_style_context_set_state.argtypes = [pointer, ctypes.c_uint]
gtk.gtk_style_context_get_state.argtypes = [pointer]
gtk.gtk_widget_get_style_context.argtypes = [pointer]
gtk.gtk_widget_get_style_context.restype = pointer
gtk.gtk_bin_get_child.argtypes = [pointer]
gtk.gtk_bin_get_child.restype = pointer
gtk.gtk_widget_set_state_flags.argtypes = [pointer, ctypes.c_uint, ctypes.c_int]
gtk.gtk_style_context_get.argtypes = [pointer, ctypes.c_uint, ctypes.c_char_p, pointer, pointer]

def read(widget, function, state):
    rgba = Rgba()
    context = gtk.gtk_widget_get_style_context(widget)
    getattr(gtk, "gtk_style_context_" + function)(context, state, ctypes.byref(rgba))
    return wx.Colour(*(round(v * 255) for v in (rgba.r, rgba.g, rgba.b))), rgba.a

def get_opacity(widget, state):
    value = ctypes.c_double()
    context = gtk.gtk_widget_get_style_context(widget)
    gtk.gtk_style_context_get(context, state, b"opacity", ctypes.byref(value), None)
    return value.value

result = []
for window in (*buttons, entry):
    widget = int(window.GetGtkWidget())
    # Normal, pressed, with the mouse, disabled and with the focus
    states = (8,) if window is entry else (0, 1, 2, 8, 32)
    for state in states:
        window.Enable(state != 8)
        gtk.gtk_widget_set_state_flags(widget, state, 1)
        background, alpha = read(widget, "get_background_color", state)
        text = widget if window is entry else gtk.gtk_bin_get_child(widget)
        # The texts of the buttons have the state of the button
        colour = read(text, "get_color", state)[0]
        result.append((state, get_contrast(colour, background), alpha,
                       get_opacity(widget, state), get_opacity(text, state)))
print(json.dumps(result))
"""

    def get_result(self, theme: str, window: str) -> list:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory, ".config", "gtk-3.0")
            folder.mkdir(parents=True)
            (folder / "settings.ini").write_text(
                "[Settings]\ngtk-theme-name=Adwaita\ngtk-button-images=1\n"
                "gtk-enable-animations=0\n",
                encoding="utf-8",
            )
            (folder / "gtk.css").write_text(self.CSS % window, encoding="utf-8")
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
        # The style sheet of yt-dlg is valid
        self.assertNotIn("CssProvider", result.stderr)
        self.assertNotIn("parsing", result.stderr)
        return json.loads(result.stdout)

    def test_states(self):
        for theme, window in (("light", "#f0f0f0"), ("dark", "#303030")):
            result = self.get_result(theme, window)
            self.assertEqual(len(result), 11)
            for state, ratio, alpha, *opacity in result:
                with self.subTest(theme=theme, state=state):
                    self.assertGreaterEqual(ratio, 4.4)
                    self.assertEqual(alpha, 1)
                    self.assertEqual(opacity, [1, 1])


if __name__ == "__main__":
    unittest.main()
