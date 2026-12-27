"""Contains test cases for the ExtComboBox in widgets.py module."""

import sys
import unittest
from pathlib import Path

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.widgets import ExtComboBox


class TestExtComboBox(unittest.TestCase):
    """Test cases for the ExtComboBox widget."""

    def setUp(self) -> None:
        self.app = wx.App()
        self.frame = wx.Frame(None)
        self.combobox = ExtComboBox(self.frame, 3, style=wx.CB_READONLY)
        self.combobox.LoadMultiple(["a", "b", "c"])

    def tearDown(self):
        self.frame.Destroy()
        del self.app

    def test_set_value(self):
        self.combobox.SetValue("b")
        self.assertEqual(self.combobox.GetValue(), "b")

    def test_set_value_not_in_list(self):
        self.combobox.SetValue("new")
        self.assertEqual(self.combobox.GetValue(), "new")
        self.assertEqual(self.combobox.GetStrings(), ["b", "c", "new"])

    def test_set_value_with_other_case(self):
        """They are different directories on Linux."""
        self.combobox.SetValue("B")
        self.assertEqual(self.combobox.GetValue(), "B")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
