"""Contains test cases for the catalogs and for the texts longer than English."""

import ast
import os
import re
import struct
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
from youtube_dl_gui import (
    aboutdialog,
    labels,
    mainframe,
    optionsframe,
    panels,
    queuepanel,
    widgets,
)
from youtube_dl_gui.events import AppUpdateReady, ReleaseFound, RequirementsChecked
from youtube_dl_gui.models import StagedUpdate
from youtube_dl_gui.utils import YOUTUBEDL_BIN

PACKAGE = PATH.parent / "youtube_dl_gui"
CATALOGS = {path.parts[-3]: path for path in PACKAGE.glob("locale/*/LC_MESSAGES/*.po")}
# The rest of the languages show some texts in English
COMPLETE = ("de_DE", "es_CU", "es_ES", "pt_BR", "ru_RU")


def read_catalog(path: Path) -> dict:
    """Return the translated messages. Like msgfmt, ignore the fuzzy ones."""
    messages = {}
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")):
        texts = {"msgid": "", "msgstr": ""}
        current = None
        for line in block.splitlines():
            match = re.match(r'(?:(msgid|msgstr) )?(".*")\s*$', line)
            if match:
                current = match[1] or current
                texts[current] += ast.literal_eval(match[2])
        if texts["msgstr"] and not re.search(r"^#,.*fuzzy", block, re.MULTILINE):
            messages[texts["msgid"]] = texts["msgstr"]
    return messages


def get_messages() -> set:
    """Return the messages of the source code."""
    return {
        node.args[0].value
        for path in PACKAGE.glob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }


class TestCatalogs(unittest.TestCase):
    def test_complete_languages(self):
        messages = get_messages()
        self.assertGreater(len(messages), 150)
        for language in COMPLETE:
            with self.subTest(language=language):
                self.assertEqual(
                    messages - set(read_catalog(CATALOGS[language])), set()
                )

    def test_placeholders(self):
        """A wrong placeholder raises an exception only in that language."""
        messages = get_messages()
        for language, path in CATALOGS.items():
            for text, translation in read_catalog(path).items():
                if text in messages:
                    with self.subTest(language=language, text=text):
                        self.assertEqual(
                            sorted(re.findall(r"\{.*?\}", text)),
                            sorted(re.findall(r"\{.*?\}", translation)),
                        )


class TestMissingLocale(unittest.TestCase):
    SCRIPT = """
import sys
from unittest import mock
import wx
sys.path.insert(0, sys.argv[1])
with mock.patch.object(wx.Locale, "IsAvailable", return_value=False):
    wx.Locale.AddCatalogLookupPathPrefix(sys.argv[2])
    from youtube_dl_gui import app
    for language in ("pt_BR", "en_US", "pt_BR"):
        app.app.updateLanguage(language)
        print(wx.GetTranslation("Start queue"))
app.frame.Destroy()
"""

    def test_translations_without_the_system_locale(self):
        with tempfile.TemporaryDirectory() as directory:
            # The compiled catalogs are not in the repository
            catalog = Path(directory, "pt_BR", "LC_MESSAGES", "youtube_dl_gui.mo")
            catalog.parent.mkdir(parents=True)
            header, text = b"Content-Type: text/plain; charset=UTF-8\n", b"Start queue"
            translation = b"Iniciar"
            catalog.write_bytes(
                struct.pack("<7I", 0x950412DE, 0, 2, 28, 44, 0, 60)
                + struct.pack("<4I", 0, 60, len(text), 61)
                + struct.pack(
                    "<4I", len(header), 73, len(translation), 74 + len(header)
                )
                + b"\0"
                + text
                + b"\0"
                + header
                + b"\0"
                + translation
                + b"\0"
            )
            result = subprocess.run(
                [sys.executable, "-c", self.SCRIPT, str(PATH.parent), directory],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env={**os.environ, "HOME": directory, "APPDATA": directory},
                text=True,
            )
        self.assertEqual(
            result.stdout.split("\n")[:3],
            ["Iniciar", "Start queue", "Iniciar"],
            result.stderr,
        )


class TestLongTexts(OptionsTestCase):
    """Use texts 40% longer than English, German and Russian need up to that."""

    def setUp(self):
        super().setUp()
        for module in (
            aboutdialog,
            labels,
            mainframe,
            optionsframe,
            panels,
            queuepanel,
            widgets,
        ):
            patcher = mock.patch.object(
                module, "_", lambda text: text + "\u0436" * (len(text) * 2 // 5 + 1)
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def get_cut_controls(self, window: wx.Window) -> list:
        cut = []
        for child in window.GetChildren():
            if isinstance(child, wx.TopLevelWindow) or not child.IsShown():
                continue
            if isinstance(child, wx.InfoBar) and "gtk3" not in wx.PlatformInfo:
                # wx makes its layout and it cuts the longest messages
                continue
            if isinstance(child, (wx.Button, wx.CheckBox, wx.StaticText)):
                # The paths can be cut, their minimum width is 1
                right = child.GetPosition().x + child.GetSize().width
                if child.GetMinSize().width != 1 and (
                    child.GetSize().width < child.GetBestSize().width
                    or right > window.GetClientSize().width + 1
                ):
                    cut.append(
                        (
                            type(child).__name__,
                            child.GetLabel() or child.GetToolTipText(),
                            tuple(child.GetSize()),
                            tuple(child.GetBestSize()),
                        )
                    )
            cut.extend(self.get_cut_controls(child))
        return cut

    def test_main_window(self):
        window = mainframe.MainFrame(self.opt_manager)
        window._show_requirements(RequirementsChecked(True, None))
        window.controller.add(["https://site/" + "a" * 300])
        window.SetSize(window.GetMinSize())
        window.Layout()
        self.assertEqual(self.get_cut_controls(window), [])

    def test_js_runtime_notice(self):
        window = mainframe.MainFrame(self.opt_manager)
        window.controller.requirements = RequirementsChecked(True, None)
        window._show_js_runtime()
        window.SetSize(window.GetMinSize())
        window.Layout()
        self.assertTrue(window.info_bar.IsShown())
        self.assertEqual(self.get_cut_controls(window), [])

    def test_release_notice(self):
        for can_install in (True, False):
            window = mainframe.MainFrame(self.opt_manager)
            window._on_backend_event(ReleaseFound("10.10.10", "url", can_install))
            window.SetSize(window.GetMinSize())
            window.Layout()
            with self.subTest(can_install=can_install):
                self.assertTrue(window.info_bar.IsShown())
                self.assertEqual(self.get_cut_controls(window), [])

    def test_app_update_notice(self):
        window = mainframe.MainFrame(self.opt_manager)
        path = Path("yt-dlg")
        update = StagedUpdate("10.10.10", path, "", path)
        window._on_backend_event(AppUpdateReady(update))
        window.SetSize(window.GetMinSize())
        window.Layout()
        self.assertTrue(window.info_bar.IsShown())
        self.assertEqual(self.get_cut_controls(window), [])

    def test_about(self):
        dialog = aboutdialog.AboutDialog(self.frame)
        # The pages don't have a size until then
        dialog.Show()
        for index in range(dialog.book.GetPageCount()):
            dialog.book.SetSelection(index)
            dialog.Layout()
            with self.subTest(page=index):
                self.assertEqual(self.get_cut_controls(dialog), [])

    def test_status(self):
        """The status of a row is not cut in the smallest window."""
        window = mainframe.MainFrame(self.opt_manager)
        window.controller.add(["a"])
        window.SetSize(window.GetMinSize())
        window.Layout()
        (row,) = window.queue_panel.rows.values()
        texts = [*map(labels.get_state_label, labels.DownloadState)]
        texts.extend(labels.get_result_labels().values())
        for text in texts:
            self.assertGreater(
                row.status.GetSize().width, row.status.GetTextExtent(text).width
            )

    def test_preferences(self):
        # It has a note
        self.options["cli_backend"] = YOUTUBEDL_BIN
        dialog = optionsframe.PreferencesDialog(self.frame, self.opt_manager)
        dialog.SetSize(dialog.GetMinSize())
        for index, page in enumerate(dialog.pages):
            dialog.book.SetSelection(index)
            dialog.Layout()
            page.Layout()
            with self.subTest(page=index):
                self.assertEqual(self.get_cut_controls(page), [])


if __name__ == "__main__":
    unittest.main()
