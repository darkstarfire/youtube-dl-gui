"""Contains test cases for the presets.py module."""

import sys
import tempfile
import unittest
from pathlib import Path

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.optionsmanager import OptionsManager
from youtube_dl_gui.parsers import OptionsParser, preview_filename
from youtube_dl_gui.presets import PRESETS, migrate_format, needs_ffmpeg


class TestPresets(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.options = OptionsManager(temp_dir.name).options

    def parse(self, preset: str) -> list:
        """Return only the options related with the format."""
        self.options["preset"] = preset
        command = OptionsParser().parse(self.options)
        self.assertEqual(self.options["preset"], preset)
        flags = ("-f", "--audio-format")
        return [
            option
            for index, option in enumerate(command)
            if option in (*flags, "-x") or command[index - 1] in flags
        ]

    def test_presets(self):
        self.assertEqual(self.parse("best"), [])
        self.assertEqual(
            self.parse("1080p"),
            [
                "-f",
                "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            ],
        )
        self.assertIn("bestvideo[height<=720]", self.parse("720p")[1])
        self.assertEqual(
            sorted(self.parse("mp3")),
            sorted(["-x", "--audio-format", "mp3", "-f", "bestaudio/best"]),
        )
        self.assertEqual(self.parse("audio"), ["-x", "-f", "bestaudio/best"])

    def test_presets_ignore_the_custom_options(self):
        self.options.update(video_format="22", audio_format="wav", to_audio=True)
        self.assertEqual(self.parse("best"), [])
        self.assertEqual(
            self.parse("custom"), ["-x", "--audio-format", "wav", "-f", "22"]
        )

    def test_needs_ffmpeg(self):
        expected = {"mp3", "audio"}
        for preset in PRESETS:
            self.options["preset"] = preset
            self.assertEqual(needs_ffmpeg(self.options), preset in expected)

        self.options.update(preset="custom", audio_format="wav")
        self.assertTrue(needs_ffmpeg(self.options))

    def test_migrate_format(self):
        for options, preset in (
            ({}, "best"),
            ({"selected_format": "0"}, "best"),
            ({"selected_format": "removed"}, "best"),
            ({"selected_format": "mp3"}, "mp3"),
            ({"selected_format": "22"}, "custom"),
            ({"selected_format": "wav"}, "custom"),
            ({"selected_format": "0", "to_audio": True}, "custom"),
        ):
            self.assertEqual(migrate_format(options), preset)


class TestPreviewFilename(unittest.TestCase):
    def preview(self, output_format: str, template: str = "", ascii_: bool = False):
        return preview_filename(
            {
                "output_format": output_format,
                "output_template": template,
                "restrict_filenames": ascii_,
            }
        )

    def test_preview(self):
        self.assertEqual(self.preview("1"), "My video.mp4")
        self.assertEqual(self.preview("4"), "My video-1080p.mp4")
        self.assertEqual(self.preview("1", ascii_=True), "My_video.mp4")
        self.assertEqual(
            self.preview("3", "%(uploader)s/%(title).50s.%(ext)s"),
            "Channel/My video.mp4",
        )
        self.assertEqual(self.preview("3", "%(like_count)d %(new"), "like_count %(new")


if __name__ == "__main__":
    unittest.main()
