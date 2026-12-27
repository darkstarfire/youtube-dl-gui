"""Contains test cases for the downloaders.py module."""

import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui import downloaders
from youtube_dl_gui.models import DownloadResult, DownloadState

YOUTUBEDL_OUTPUT_VIDEO = PATH.joinpath(
    "fixtures/extract_data_video_output.txt"
).read_text(encoding="utf-8")
YOUTUBEDL_OUTPUT_PLAYLIST = PATH.joinpath(
    "fixtures/extract_data_playlist_output.txt"
).read_text(encoding="utf-8")

OUTPUT_VIDEO_EXPECTED = [
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {
        "status": "Downloading",
        "path": "",
        "filename": "Among Us Momentos Divertidos-among-us-momentos-divertidos-2020-09-24-18-28-12-525257.f0",
        "extension": ".mp4",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "1.13MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.3%",
        "filesize": "1.13MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.6%",
        "filesize": "1.13MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "1.3%",
        "filesize": "1.13MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "2.7%",
        "filesize": "1.13MiB",
        "speed": "330.59KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "5.4%",
        "filesize": "1.13MiB",
        "speed": "192.02KiB/s",
        "eta": "00:05",
    },
    {
        "status": "Downloading",
        "percent": "10.9%",
        "filesize": "1.13MiB",
        "speed": "198.19KiB/s",
        "eta": "00:05",
    },
    {
        "status": "Downloading",
        "percent": "22.0%",
        "filesize": "1.13MiB",
        "speed": "211.94KiB/s",
        "eta": "00:04",
    },
    {
        "status": "Downloading",
        "percent": "41.6%",
        "filesize": "1.13MiB",
        "speed": "261.50KiB/s",
        "eta": "00:02",
    },
    {
        "status": "Downloading",
        "percent": "72.2%",
        "filesize": "1.13MiB",
        "speed": "314.87KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "1.13MiB",
        "speed": "370.95KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "1.13MiB",
    },
    {
        "status": "Downloading",
        "path": "",
        "filename": "Among Us Momentos Divertidos-among-us-momentos-divertidos-2020-09-24-18-28-12-525257.f3",
        "extension": ".m4a",
    },
    {
        "status": "Downloading",
        "percent": "0.2%",
        "filesize": "569.83KiB",
        "speed": "64.50KiB/s",
        "eta": "00:08",
    },
    {
        "status": "Downloading",
        "percent": "0.5%",
        "filesize": "569.83KiB",
        "speed": "193.50KiB/s",
        "eta": "00:02",
    },
    {
        "status": "Downloading",
        "percent": "1.2%",
        "filesize": "569.83KiB",
        "speed": "451.50KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "2.6%",
        "filesize": "569.83KiB",
        "speed": "967.50KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "5.4%",
        "filesize": "569.83KiB",
        "speed": "1.95MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "11.1%",
        "filesize": "569.83KiB",
        "speed": "672.93KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "22.3%",
        "filesize": "569.83KiB",
        "speed": "739.49KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "44.8%",
        "filesize": "569.83KiB",
        "speed": "859.19KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "89.7%",
        "filesize": "569.83KiB",
        "speed": "884.08KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "569.83KiB",
        "speed": "810.46KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "569.83KiB",
    },
    {
        "status": "Post Processing",
        "path": "",
        "filename": "Among Us Momentos Divertidos-among-us-momentos-divertidos-2020-09-24-18-28-12-525257",
        "extension": ".mp4",
    },
    {},
    {},
]
OUTPUT_PLAYLIST_EXPECTED = [
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {"status": "Downloading"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {"status": "Downloading", "playlist_index": "1", "playlist_size": "3"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {
        "status": "Downloading",
        "path": "",
        "filename": "USO EFICIENTE DE DATOS-uso-eficiente-datos-2021-04-21-08-42-41-766550.f2",
        "extension": ".mp4",
    },
    {
        "status": "Downloading",
        "percent": "0.0%",
        "filesize": "2.62MiB",
        "speed": "64.07KiB/s",
        "eta": "00:41",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "2.62MiB",
        "speed": "192.20KiB/s",
        "eta": "00:13",
    },
    {
        "status": "Downloading",
        "percent": "0.3%",
        "filesize": "2.62MiB",
        "speed": "448.46KiB/s",
        "eta": "00:05",
    },
    {
        "status": "Downloading",
        "percent": "0.6%",
        "filesize": "2.62MiB",
        "speed": "960.98KiB/s",
        "eta": "00:02",
    },
    {
        "status": "Downloading",
        "percent": "1.2%",
        "filesize": "2.62MiB",
        "speed": "1.94MiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "2.4%",
        "filesize": "2.62MiB",
        "speed": "672.02KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "4.7%",
        "filesize": "2.62MiB",
        "speed": "739.22KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "9.5%",
        "filesize": "2.62MiB",
        "speed": "1.06MiB/s",
        "eta": "00:02",
    },
    {
        "status": "Downloading",
        "percent": "19.1%",
        "filesize": "2.62MiB",
        "speed": "1.39MiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "38.2%",
        "filesize": "2.62MiB",
        "speed": "1.73MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "76.4%",
        "filesize": "2.62MiB",
        "speed": "2.13MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "2.62MiB",
        "speed": "2.46MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "2.62MiB",
    },
    {
        "status": "Downloading",
        "path": "",
        "filename": "USO EFICIENTE DE DATOS-uso-eficiente-datos-2021-04-21-08-42-41-766550.f5",
        "extension": ".m4a",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "1.28MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.2%",
        "filesize": "1.28MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.5%",
        "filesize": "1.28MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "1.1%",
        "filesize": "1.28MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "2.4%",
        "filesize": "1.28MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "4.8%",
        "filesize": "1.28MiB",
        "speed": "807.38KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "9.7%",
        "filesize": "1.28MiB",
        "speed": "813.19KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "19.4%",
        "filesize": "1.28MiB",
        "speed": "1020.19KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "38.9%",
        "filesize": "1.28MiB",
        "speed": "991.25KiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "77.8%",
        "filesize": "1.28MiB",
        "speed": "1.52MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "1.28MiB",
        "speed": "1.79MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "1.28MiB",
    },
    {
        "status": "Post Processing",
        "path": "",
        "filename": "USO EFICIENTE DE DATOS-uso-eficiente-datos-2021-04-21-08-42-41-766550",
        "extension": ".mp4",
    },
    {},
    {},
    {"status": "Downloading", "playlist_index": "2", "playlist_size": "3"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {
        "status": "Downloading",
        "path": "",
        "filename": "VIDEOTUTORIAL APKLIS-videotutorial-apklis-2021-04-21-08-32-02-115958.f2",
        "extension": ".mp4",
    },
    {
        "status": "Downloading",
        "percent": "0.0%",
        "filesize": "3.51MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "3.51MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.2%",
        "filesize": "3.51MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.4%",
        "filesize": "3.51MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.9%",
        "filesize": "3.51MiB",
        "speed": "1.94MiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "1.8%",
        "filesize": "3.51MiB",
        "speed": "671.81KiB/s",
        "eta": "00:05",
    },
    {
        "status": "Downloading",
        "percent": "3.5%",
        "filesize": "3.51MiB",
        "speed": "738.85KiB/s",
        "eta": "00:04",
    },
    {
        "status": "Downloading",
        "percent": "7.1%",
        "filesize": "3.51MiB",
        "speed": "960.07KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "14.2%",
        "filesize": "3.51MiB",
        "speed": "1.33MiB/s",
        "eta": "00:02",
    },
    {
        "status": "Downloading",
        "percent": "28.4%",
        "filesize": "3.51MiB",
        "speed": "1.64MiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "56.9%",
        "filesize": "3.51MiB",
        "speed": "1.85MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "3.51MiB",
        "speed": "1.74MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "3.51MiB",
    },
    {
        "status": "Downloading",
        "path": "",
        "filename": "VIDEOTUTORIAL APKLIS-videotutorial-apklis-2021-04-21-08-32-02-115958.f5",
        "extension": ".m4a",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "1.57MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.2%",
        "filesize": "1.57MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.4%",
        "filesize": "1.57MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.9%",
        "filesize": "1.57MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "1.9%",
        "filesize": "1.57MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "3.9%",
        "filesize": "1.57MiB",
        "speed": "1008.08KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "7.9%",
        "filesize": "1.57MiB",
        "speed": "812.77KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "15.9%",
        "filesize": "1.57MiB",
        "speed": "1020.26KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "31.8%",
        "filesize": "1.57MiB",
        "speed": "1.23MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "63.6%",
        "filesize": "1.57MiB",
        "speed": "1.78MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "1.57MiB",
        "speed": "2.39MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "1.57MiB",
    },
    {
        "status": "Post Processing",
        "path": "",
        "filename": "VIDEOTUTORIAL APKLIS-videotutorial-apklis-2021-04-21-08-32-02-115958",
        "extension": ".mp4",
    },
    {},
    {},
    {"status": "Downloading", "playlist_index": "3", "playlist_size": "3"},
    {"status": "Pre Processing"},
    {"status": "Pre Processing"},
    {
        "status": "Downloading",
        "path": "",
        "filename": "ENRED2 CORTAFUEGOS WIFI-enred2-cortafuegos-wifi-2021-04-14-09-49-03-477520.f2",
        "extension": ".mp4",
    },
    {
        "status": "Downloading",
        "percent": "0.0%",
        "filesize": "2.40MiB",
        "speed": "32.08KiB/s",
        "eta": "01:16",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "2.40MiB",
        "speed": "96.24KiB/s",
        "eta": "00:25",
    },
    {
        "status": "Downloading",
        "percent": "0.3%",
        "filesize": "2.40MiB",
        "speed": "224.56KiB/s",
        "eta": "00:10",
    },
    {
        "status": "Downloading",
        "percent": "0.6%",
        "filesize": "2.40MiB",
        "speed": "481.20KiB/s",
        "eta": "00:05",
    },
    {
        "status": "Downloading",
        "percent": "1.3%",
        "filesize": "2.40MiB",
        "speed": "661.86KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "2.6%",
        "filesize": "2.40MiB",
        "speed": "672.30KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "5.2%",
        "filesize": "2.40MiB",
        "speed": "625.53KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "10.4%",
        "filesize": "2.40MiB",
        "speed": "709.79KiB/s",
        "eta": "00:03",
    },
    {
        "status": "Downloading",
        "percent": "20.8%",
        "filesize": "2.40MiB",
        "speed": "1.10MiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "41.6%",
        "filesize": "2.40MiB",
        "speed": "1.45MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "83.3%",
        "filesize": "2.40MiB",
        "speed": "1.58MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "100.0%",
        "filesize": "2.40MiB",
        "speed": "1.71MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "speed": "",
        "eta": "",
        "percent": "100%",
        "filesize": "2.40MiB",
    },
    {
        "status": "Downloading",
        "path": "",
        "filename": "ENRED2 CORTAFUEGOS WIFI-enred2-cortafuegos-wifi-2021-04-14-09-49-03-477520.f5",
        "extension": ".m4a",
    },
    {
        "status": "Downloading",
        "percent": "0.1%",
        "filesize": "1.29MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.2%",
        "filesize": "1.29MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "0.5%",
        "filesize": "1.29MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "1.1%",
        "filesize": "1.29MiB",
        "speed": "Unknown",
        "eta": "ETA",
    },
    {
        "status": "Downloading",
        "percent": "2.3%",
        "filesize": "1.29MiB",
        "speed": "1.95MiB/s",
        "eta": "00:00",
    },
    {
        "status": "Downloading",
        "percent": "4.8%",
        "filesize": "1.29MiB",
        "speed": "672.94KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "9.6%",
        "filesize": "1.29MiB",
        "speed": "739.59KiB/s",
        "eta": "00:01",
    },
    {
        "status": "Downloading",
        "percent": "19.2%",
        "filesize": "1.29MiB",
        "speed": "1020.62KiB/s",
        "eta": "00:01",
    },
]


class TestDownloaders(unittest.TestCase):
    def setUp(self) -> None:
        self.expected_output = {
            "video": OUTPUT_VIDEO_EXPECTED,
            "playlist": OUTPUT_PLAYLIST_EXPECTED,
        }

    def process_data(self, output: str, expected: str) -> None:
        lines = [line for line in output.splitlines() if line]

        STEPS = len(lines) // 10

        for step in range(STEPS):
            for num, line in enumerate(lines[step * 10 : (step + 1) * 10]):
                data = downloaders.extract_data(line)
                # print(data)
                self.assertDictEqual(
                    self.expected_output[expected][num + (step * 10)], data
                )

    def test_extract_data_video(self):
        self.process_data(YOUTUBEDL_OUTPUT_VIDEO, "video")

    def test_extract_data_playlist(self):
        self.process_data(YOUTUBEDL_OUTPUT_PLAYLIST, "playlist")


class TestExtractData(unittest.TestCase):
    """Test cases for lines printed by the current versions of yt-dlp."""

    def assert_output_file(self, line: str, filename: str, extension: str):
        self.assertEqual(
            downloaders.extract_data(line),
            {
                "status": "Post Processing",
                "path": "",
                "filename": filename,
                "extension": extension,
            },
        )

    def test_post_processors_output_file(self):
        # Two spaces in a row are part of the filename
        for line in (
            '[Merger] Merging formats into "My  clip.mp4"',
            '[ffmpeg] Merging formats into "My  clip.mp4"',
            "[ExtractAudio] Destination: My  clip.mp4",
            "[ffmpeg] Destination: My  clip.mp4",
            "[ffmpeg] Converting video from webm to mp4, Destination: My  clip.mp4",
            "[VideoConvertor] Converting video from webm to mp4; "
            "Destination: My  clip.mp4",
            "[VideoRemuxer] Remuxing video from webm to mp4; Destination: My  clip.mp4",
        ):
            with self.subTest(line=line):
                self.assert_output_file(line, "My  clip", ".mp4")

    def test_post_processors_without_output_file(self):
        for line in (
            '[Metadata] Adding metadata to "My clip.mp4"',
            '[EmbedThumbnail] ffmpeg: Adding thumbnail to "My clip.mp3"',
            "[ExtractAudio] Not converting audio a.mp3; "
            "file is already in target format mp3",
            "[ffmpeg]",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    downloaders.extract_data(line), {"status": "Post Processing"}
                )

    def test_extractors_are_pre_processing(self):
        self.assertEqual(
            downloaders.extract_data("[youtube] id: Downloading webpage"),
            {"status": "Pre Processing"},
        )

    def test_playlist_item(self):
        for line in (
            "[download] Downloading item 2 of 15",
            "[download] Downloading video 2 of 15",
            "[download] Downloading video #2 of 15",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    downloaders.extract_data(line),
                    {
                        "status": "Downloading",
                        "playlist_index": "2",
                        "playlist_size": "15",
                    },
                )

    def test_playlist_item_ignores_filenames(self):
        data = downloaders.extract_data(
            "[download] Destination: Downloading item 2 of 5.mp4"
        )
        self.assertNotIn("playlist_index", data)
        self.assertEqual(data["filename"], "Downloading item 2 of 5")

    def test_already_downloaded(self):
        for suffix in ("", " and merged"):
            data = downloaders.extract_data(
                f"[download] My  clip.mp4 has already been downloaded{suffix}"
            )
            self.assertEqual(data["status"], "Already Downloaded")
            self.assertEqual(data["filename"], "My  clip")
            self.assertEqual(data["percent"], "100%")

    def test_progress_without_filesize(self):
        for line, percent in (
            ("[download] 100% in 00:00:05 at 1.00MiB/s", "100%"),
            ("[download]  10.0% at  1.00MiB/s ETA 00:09", "10.0%"),
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    downloaders.extract_data(line),
                    {"status": "Downloading", "percent": percent},
                )

    def test_unusual_lines(self):
        """An exception here means that the download fails."""
        for line in (
            "[download] 50.0% of 10MiB",
            "[download] 100% of",
            "[download] 50% of",
            "[hlsnative] one two three four five six",
            "[hlsnative] Downloading segment number 1 / 0",
        ):
            with self.subTest(line=line):
                data = downloaders.extract_data(line)
                self.assertEqual(data["status"], "Downloading")

    def test_incomplete_lines(self):
        for line in ("[download]", "[download] Downloading", "[download] x"):
            with self.subTest(line=line):
                self.assertEqual(
                    downloaders.extract_data(line), {"status": "Downloading"}
                )


class TestYoutubeDLDownloader(unittest.TestCase):
    """Run real processes using the Python interpreter as the CLI Backend."""

    def setUp(self):
        self.data = []
        self.log = []

    def create_downloader(self, path: str = sys.executable):
        downloader = downloaders.YoutubeDLDownloader(
            path, self.data.append, self.log.append
        )
        self.addCleanup(downloader.close)
        return downloader

    def run_script(self, script: str) -> int:
        return self.create_downloader().download("url", ["-c", script])

    def assert_last_data(self, state: DownloadState, error_message: str):
        self.assertIs(self.data[-1].state, state)
        self.assertEqual(self.data[-1].error_message, error_message)

    def test_success(self):
        code = self.run_script("print('[download] Destination: a.mp4')")

        self.assertEqual(code, downloaders.YoutubeDLDownloader.OK)
        self.assertEqual(self.data[0].filename, "a")
        self.assert_last_data(DownloadState.COMPLETED, "")

    def test_missing_binary(self):
        downloader = self.create_downloader(str(PATH / "missing" / "yt-dlp"))

        self.assertEqual(downloader.download("url"), downloader.ERROR)
        self.assertIs(self.data[-1].state, DownloadState.FAILED)
        self.assertIn("Failed to start CLI Backend", self.data[-1].error_message)

    def test_passwords_are_not_in_the_log(self):
        downloader = self.create_downloader(str(PATH / "missing" / "yt-dlp"))
        downloader.download("url", ["-p", "secret"])
        self.assertIn("missing", self.log[0])
        self.assertNotIn("secret", "".join(self.log))

    def test_process_is_not_left_running(self):
        """Something fails while its output is being read."""
        downloader = self.create_downloader()
        processes = []

        def fail(_update):
            processes.append(downloader._proc)
            raise RuntimeError

        downloader.data_hook = fail
        script = (
            "import sys, time; print('ERROR: old', file=sys.stderr, flush=True);"
            "print('[x] 1', flush=True); time.sleep(60)"
        )
        with self.assertRaises(RuntimeError):
            downloader.download("url", ["-c", script])
        self.assertIsNotNone(processes[0].returncode)

        # The next one does not have the errors of the previous one
        downloader.data_hook = self.data.append
        self.assertEqual(downloader.download("url", ["-c", ""]), downloader.OK)
        self.assert_last_data(DownloadState.COMPLETED, "")

    def test_missing_binary_after_success(self):
        """The result of the previous process must not be reused."""
        downloader = self.create_downloader()
        self.assertEqual(downloader.download("url", ["-c", ""]), downloader.OK)

        downloader.youtubedl_path = str(PATH / "missing" / "yt-dlp")
        self.assertEqual(downloader.download("url"), downloader.ERROR)

    def test_error_message(self):
        # Fast failures used to lose the stderr
        for _ in range(3):
            code = self.run_script(
                "import sys; sys.exit('WARNING: old\\nERROR: [x] 1: Private video"
                "\\nERROR: other')"
            )
            self.assertEqual(code, downloaders.YoutubeDLDownloader.ERROR)
            self.assert_last_data(DownloadState.FAILED, "[x] 1: Private video")
        self.assertIn("ERROR: [x] 1: Private video", self.log)

    def test_error_message_command_line(self):
        self.run_script(
            "import sys; print('Usage: yt-dlp\\n\\nyt-dlp: error: no such option: --x',"
            " file=sys.stderr); sys.exit(2)"
        )
        self.assert_last_data(DownloadState.FAILED, "no such option: --x")

    def test_error_message_after_ffmpeg_banner(self):
        self.run_script(
            "import sys; sys.exit('ffmpeg version 6\\n  built with gcc\\nERROR: failed')"
        )
        self.assert_last_data(DownloadState.FAILED, "failed")
        self.assertNotIn("  built with gcc", self.log)

    def test_failure_without_message(self):
        self.run_script("import sys; sys.exit(3)")
        self.assert_last_data(
            DownloadState.FAILED, "Child process exited with non-zero code: 3"
        )

    def test_message_belongs_to_one_download(self):
        downloader = self.create_downloader()
        downloader.download("url", ["-c", "import sys; sys.exit('ERROR: bad')"])
        self.assertEqual(downloader.download("url", ["-c", ""]), downloader.OK)
        self.assert_last_data(DownloadState.COMPLETED, "")

    def test_warning(self):
        code = self.run_script("import sys; print('WARNING: hmm', file=sys.stderr)")
        self.assertEqual(code, downloaders.YoutubeDLDownloader.WARNING)
        self.assert_last_data(DownloadState.COMPLETED, "hmm")
        self.assertIs(self.data[-1].result, DownloadResult.WARNING)

    def test_failure_is_not_hidden_by_already_downloaded(self):
        code = self.run_script(
            "import sys; print('[download] a.mp4 has already been downloaded',"
            " flush=True); sys.exit('ERROR: bad')"
        )
        self.assertEqual(code, downloaders.YoutubeDLDownloader.ERROR)

    def test_limit_reached_is_not_a_failure(self):
        code = self.run_script("import sys; sys.exit(101)")
        self.assertEqual(code, downloaders.YoutubeDLDownloader.OK)

    @unittest.skipIf(os.name == "nt", "POSIX signals")
    def test_killed_by_signal(self):
        code = self.run_script("import os; os.kill(os.getpid(), 9)")
        self.assertEqual(code, downloaders.YoutubeDLDownloader.ERROR)

    def test_undecodable_output(self):
        code = self.run_script(
            "import sys; sys.stdout.buffer.write("
            "b'[download] Destination: \\x81\\xff.mp4\\n[Merger] x\\n')"
        )
        self.assertEqual(code, downloaders.YoutubeDLDownloader.OK)
        self.assertIs(self.data[1].state, DownloadState.PROCESSING)

    def test_stop(self):
        started = threading.Event()
        downloader = self.create_downloader()
        downloader.data_hook = lambda data: (self.data.append(data), started.set())
        thread = threading.Thread(
            target=downloader.download,
            args=(
                "url",
                ["-c", "import time; print('[x] 1', flush=True); time.sleep(30)"],
            ),
        )
        thread.start()
        self.assertTrue(started.wait(20))

        start = time.monotonic()
        downloader.stop()
        thread.join(20)

        self.assertFalse(thread.is_alive())
        self.assertLess(time.monotonic() - start, 15)
        self.assert_last_data(DownloadState.CANCELLED, "")

    def test_stop_before_the_process_exists(self):
        downloader = self.create_downloader()
        downloader.stop()
        with mock.patch.object(downloader, "_create_process") as mock_create:
            self.assertEqual(downloader.download("url"), downloader.STOPPED)
        mock_create.assert_not_called()
        self.assert_last_data(DownloadState.CANCELLED, "")

        # The next download is not affected
        self.assertEqual(downloader.download("url", ["-c", ""]), downloader.OK)

    def test_filesize_abort(self):
        code = self.run_script(
            "print('[download] File is larger than max-filesize"
            " (9 bytes > 1 bytes). Aborting.')"
        )
        self.assertEqual(code, downloaders.YoutubeDLDownloader.FILESIZE_ABORT)
        self.assert_last_data(DownloadState.FAILED, "")
        self.assertIs(self.data[-1].result, DownloadResult.FILESIZE_ABORT)

    def test_stop_kills_process_tree_on_windows(self):
        downloader = self.create_downloader()
        downloader._proc = mock.Mock(pid=42)
        downloader._proc.poll.side_effect = [None, 1]

        with mock.patch.object(downloaders, "IS_WINDOWS", True), mock.patch.object(
            downloaders.subprocess, "run"
        ) as mock_run:
            downloader.stop()

        self.assertEqual(
            mock_run.call_args[0][0], ["taskkill", "/F", "/T", "/PID", "42"]
        )
        downloader._proc.kill.assert_not_called()

    def test_stop_when_taskkill_fails(self):
        for error in (
            OSError("missing"),
            downloaders.subprocess.TimeoutExpired("taskkill", 10),
        ):
            downloader = self.create_downloader()
            downloader._proc = mock.Mock(pid=42)
            downloader._proc.poll.return_value = None

            with self.subTest(error=error), mock.patch.object(
                downloaders, "IS_WINDOWS", True
            ), mock.patch.object(downloaders.subprocess, "run", side_effect=error):
                downloader.stop()
                downloader._proc.kill.assert_called_once()

    def test_process_group(self):
        """The children can only be killed if the process has its own group."""
        for is_windows in (True, False):
            downloader = self.create_downloader()

            with self.subTest(is_windows=is_windows), mock.patch.object(
                downloaders, "IS_WINDOWS", is_windows
            ), mock.patch.multiple(
                downloaders.subprocess,
                create=True,
                Popen=mock.DEFAULT,
                STARTUPINFO=mock.Mock(return_value=mock.Mock(dwFlags=0)),
                STARTF_USESHOWWINDOW=1,
                SW_HIDE=0,
                CREATE_NEW_PROCESS_GROUP=512,
            ) as mocks:
                downloader._create_process(["backend"])
                kwargs = mocks["Popen"].call_args[1]
                downloader._proc = None

            # The priority only has a value in Windows
            flags = 512 | downloaders.LOW_PRIORITY_FLAG if is_windows else 0
            self.assertEqual(kwargs["creationflags"], flags)
            self.assertEqual(kwargs.get("start_new_session", False), not is_windows)
            self.assertEqual(kwargs["startupinfo"] is not None, is_windows)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
