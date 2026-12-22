"""Contains test cases for the optionsmanager.py module."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.optionsmanager import OptionsManager


class TestOptionsManager(unittest.TestCase):
    def setUp(self) -> None:
        self.config_path: str = str(PATH.joinpath("fixtures"))

    def test_init(self):
        opt_mng = OptionsManager(self.config_path)
        self.assertEqual(
            opt_mng.settings_file,
            str(Path(self.config_path) / Path(OptionsManager.SETTINGS_FILENAME)),
        )

    @mock.patch("youtube_dl_gui.optionsmanager.OptionsManager", autospec=True)
    def test_save_to_file(self, mock_optionsmanager):
        opt_mng = mock_optionsmanager.return_value
        opt_mng.save_to_file()
        opt_mng.save_to_file.assert_called_once()


class TestLoadFromFile(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.config_path = temp_dir.name
        self.settings = Path(self.config_path, OptionsManager.SETTINGS_FILENAME)
        self.defaults = OptionsManager(self.config_path).options

    def load(self, settings) -> dict:
        self.settings.write_text(json.dumps(settings), encoding="utf-8")
        return OptionsManager(self.config_path).options

    def test_missing_options(self):
        """Settings file from an old version."""
        options = self.load({"proxy": "http://localhost", "retries": 3})
        self.assertEqual(
            options, {**self.defaults, "proxy": "http://localhost", "retries": 3}
        )

    def test_invalid_options_keep_default(self):
        invalid = {
            "retries": "many",
            "workers_number": 0,
            "audio_quality": "42",
            "dark_mode": "yes",
            "save_path": None,
            "save_path_dirs": "/tmp",
            "selected_format": "removed",
            "main_win_size": "big",
            "opts_win_size": "10/10",
        }
        options = self.load({**invalid, "proxy": "http://localhost"})
        self.assertEqual(options, {**self.defaults, "proxy": "http://localhost"})

    def test_invalid_list_items(self):
        options = self.load({"selected_video_formats": ["mp4", "removed", 1]})
        self.assertEqual(options["selected_video_formats"], ["mp4"])

    def test_unknown_options_are_kept(self):
        self.assertEqual(self.load({"new_option": [1]})["new_option"], [1])

    def test_round_trip(self):
        opt_mng = OptionsManager(self.config_path)
        opt_mng.options.update(
            {"main_win_size": (900, 600), "dark_mode": True, "password": "secret"}
        )
        opt_mng.save_to_file()

        options = OptionsManager(self.config_path).options
        self.assertEqual(
            options, {**self.defaults, "main_win_size": (900, 600), "dark_mode": True}
        )

    def test_migration(self):
        """Settings without schema_version, the window had other layout."""
        options = self.load(
            {
                "selected_format": "wav",
                "audio_format": "wav",
                "main_win_size": "740/490",
                "opts_win_size": "640/490",
            }
        )
        self.assertEqual(options["schema_version"], OptionsManager.SCHEMA_VERSION)
        self.assertEqual(
            (options["preset"], options["audio_format"]), ("custom", "wav")
        )
        self.assertEqual(options["main_win_size"], self.defaults["main_win_size"])

    def test_current_version_is_not_migrated(self):
        options = self.load(
            {"schema_version": 2, "selected_format": "mp3", "main_win_size": "900/700"}
        )
        self.assertEqual(options["preset"], "best")
        self.assertEqual(options["main_win_size"], (900, 700))

    def test_newer_version_is_kept(self):
        self.assertEqual(self.load({"schema_version": 99})["schema_version"], 99)

    def test_video_format(self):
        for value, expected in (("bv*[height<=480]+ba", None), ("", "0"), (" ", "0")):
            options = self.load({"video_format": value})
            self.assertEqual(options["video_format"], expected or value)

    def test_damaged_file(self):
        for content in (b'{"proxy": "x"', b"[]", b"null", b"\xff\xfe", b""):
            with self.subTest(content=content):
                self.settings.write_bytes(content)
                self.assertEqual(
                    OptionsManager(self.config_path).options, self.defaults
                )
                backup = Path(f"{self.settings}.bak")
                self.assertEqual(backup.read_bytes(), content)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
