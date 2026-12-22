"""Contains test cases for the presets.py module."""

import importlib.util
import re
import sys
import tempfile
import unittest
from pathlib import Path

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.labels import get_preset_labels
from youtube_dl_gui.optionsmanager import OptionsManager
from youtube_dl_gui.parsers import OptionsParser, preview_filename
from youtube_dl_gui.presets import PRESETS, migrate_format, needs_ffmpeg

# Filters accepted by youtube-dl, yt-dlp has more fields and operators
YOUTUBE_DL_FILTER = re.compile(
    r"(width|height)(<|<=|>|>=|=|!=)\??\d+|(ext|vcodec|acodec)!?(=|\^=|\$=|\*=)\??\w+"
)


def video(format_id, codec, width, height, ext="mp4", audio="none", **fields) -> dict:
    return {
        "format_id": format_id,
        "url": f"http://site/{format_id}",
        "vcodec": codec,
        "acodec": audio,
        "width": width,
        "height": height,
        "ext": ext,
        "protocol": "http",
        **fields,
    }


AAC = video("aac", "none", None, None, "m4a", "mp4a.40.2")
OPUS = video("a251", "none", None, None, "webm", "opus")
YOUTUBE = [
    AAC,
    OPUS,
    video("sd", "avc1.42001E", 640, 360, audio="mp4a.40.2"),
    video("avc720", "avc1.4d401f", 1280, 720),
    video("vp720", "vp9", 1280, 720, "webm"),
    video("avc1080", "avc1.640028", 1920, 1080),
    video("av1080", "av01.0.08M.08", 1920, 1080),
    video("vp2160", "vp9", 3840, 2160, "webm"),
]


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

    def test_new_presets_are_the_first_ones(self):
        self.assertEqual(list(PRESETS)[:3], ["android_video", "desktop_1080p", "best"])
        self.assertEqual(list(get_preset_labels()), list(PRESETS))

    def test_mp4_presets(self):
        for preset, height in (("android_video", 720), ("desktop_1080p", 1080)):
            flag, selector = self.parse(preset)
            choices = selector.split("/")
            self.assertEqual(flag, "-f")
            self.assertEqual(
                choices[1],
                f"bestvideo[vcodec^=avc1][height<={height}]+bestaudio[acodec^=mp4a]",
            )
            # There is always something to download
            self.assertEqual(choices[-2:], [f"best[height<=?{height}]", "best"])

            for expression in re.findall(r"\[(.*?)\]", selector):
                self.assertTrue(YOUTUBE_DL_FILTER.fullmatch(expression), expression)

    def test_presets_ignore_the_custom_options(self):
        self.options.update(video_format="22", audio_format="wav", to_audio=True)
        self.assertEqual(self.parse("best"), [])
        self.assertEqual(
            self.parse("custom"), ["-x", "--audio-format", "wav", "-f", "22"]
        )

    def test_needs_ffmpeg(self):
        expected = {"mp3", "audio", "android_video", "desktop_1080p"}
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


@unittest.skipUnless(importlib.util.find_spec("yt_dlp"), "yt-dlp is not installed")
class TestSelection(unittest.TestCase):
    """Use the format selector of yt-dlp."""

    def select(self, preset: str, formats: list) -> str:
        from yt_dlp import YoutubeDL

        with YoutubeDL({"quiet": True, "ignoreconfig": True}) as ydl:
            info = {
                "id": "id",
                "title": "title",
                "extractor": "x",
                "extractor_key": "x",
                "formats": [dict(item) for item in formats],
            }
            selector = PRESETS[preset].video_format
            ydl.params["format"] = selector
            ydl.format_selector = ydl.build_format_selector(selector)
            return ydl.process_video_result(info, download=False)["format_id"]

    def assert_selected(self, formats: list, android: str, desktop: str):
        self.assertEqual(self.select("android_video", formats), android)
        self.assertEqual(self.select("desktop_1080p", formats), desktop)

    def test_h264(self):
        self.assert_selected(YOUTUBE, "avc720+aac", "avc1080+aac")

    def test_vertical_video(self):
        """The limit of a vertical video is its width."""
        formats = [
            AAC,
            video("v480", "avc1", 480, 854),
            video("v720", "avc1", 720, 1280),
            video("v1080", "avc1", 1080, 1920),
        ]
        self.assert_selected(formats, "v720+aac", "v1080+aac")

    def test_without_separate_h264(self):
        """Android prefers the compatible file, the computer the quality."""
        formats = [i for i in YOUTUBE if not i["format_id"].startswith("avc")]
        self.assertEqual(self.select("android_video", formats), "sd")
        self.assertIn(
            self.select("desktop_1080p", formats), ("av1080+a251", "av1080+aac")
        )

    def test_unknown_codecs(self):
        unknown = {"vcodec": None, "acodec": None}
        formats = [
            video("a", None, None, None, "flv", **unknown),
            video("b", None, None, None, "mp4", **unknown),
        ]
        self.assertEqual(self.select("android_video", formats), "b")
        self.assertIn(self.select("desktop_1080p", formats), ("a", "b"))

    def test_only_bigger_or_other_formats(self):
        formats = [video("big", "vp9", 3840, 2160, "webm", "opus")]
        self.assert_selected(formats, "big", "big")
        self.assert_selected([OPUS], "a251", "a251")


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
