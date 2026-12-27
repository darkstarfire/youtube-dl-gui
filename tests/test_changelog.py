"""Contains test cases for the changelog.py module and its page."""

import sys
import tempfile
from pathlib import Path
from unittest import mock

import wx
import wx.adv

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.wtc import WidgetTestCase

from youtube_dl_gui import aboutdialog, changelog, contrast
from youtube_dl_gui.version import __version__

TEXT = """# Changelog
- Not a change
- **version**: neither

## [Unreleased]

## [2.0.0] - 2026-01-02
### Added
- First `one`
  of two lines
- Second

### Fixed
- Third

## [1.0.0] - 2025-01-02
### Added
- Old
"""


class TestChangelog(WidgetTestCase):
    def use_files(self, *contents):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = []
        for index, content in enumerate(contents):
            paths.append(Path(directory.name, str(index)))
            if content is not None:
                paths[-1].write_bytes(content)
        patcher = mock.patch.object(changelog, "PATHS", paths)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_version(self):
        self.use_files(TEXT.encode())
        (release,) = changelog.get_changes("2.0.0")
        self.assertEqual(release[:2], ("2.0.0", "2026-01-02"))
        self.assertEqual(
            release.changes,
            {"Added": ["First one of two lines", "Second"], "Fixed": ["Third"]},
        )

    def test_unreleased(self):
        text = TEXT.replace("[Unreleased]\n", "[Unreleased]\n### Fixed\n- New\n")
        self.use_files(text.encode())
        names = [release.name for release in changelog.get_changes("2.0.0")]
        self.assertEqual(names, ["Unreleased", "2.0.0"])

    def test_other_files(self):
        """The files that are missing or are not the right ones are ignored."""
        self.use_files(None, b"\xff\xfe\x00", b"", b"# Other project", TEXT.encode())
        self.assertEqual(len(changelog.get_changes("2.0.0")), 1)
        self.assertEqual(changelog.get_changes("3.0.0"), [])

    def test_file_of_the_project(self):
        """The current version always has its changes."""
        releases = changelog.get_changes(__version__)
        self.assertEqual(releases[-1].name, __version__)
        self.assertTrue(releases[-1].date)

    def test_page(self):
        for dark in (False, True):
            page = aboutdialog.AboutDialog(self.frame, dark).changes
            text = page.text.GetValue()
            with self.subTest(dark=dark):
                self.assertIn(__version__, text)
                for release in page.releases:
                    for changes in release.changes.values():
                        for change in changes:
                            self.assertIn(change, text)
                self.assertEqual(page.text.GetInsertionPoint(), 0)
                self.assertFalse(page.text.IsEditable())
                self.assertGreaterEqual(
                    contrast.get_contrast(
                        page.text.GetForegroundColour(), page.text.GetBackgroundColour()
                    ),
                    4.5,
                )

    def test_page_without_changes(self):
        self.use_files(None)
        page = aboutdialog.AboutDialog(self.frame).changes
        self.assertIn("not available", page.text.GetValue())
        links = [
            child
            for child in page.GetChildren()
            if isinstance(child, wx.adv.HyperlinkCtrl)
        ]
        self.assertTrue(links[0].GetURL().endswith("/releases"))
