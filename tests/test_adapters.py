"""Contains test cases for the adapters.py module."""

import sys
import unittest
from pathlib import Path

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.adapters import (
    BackendAdapter,
    YtdlpAdapter,
    get_adapter,
    parse_eta,
    parse_percent,
    parse_size,
)
from youtube_dl_gui.models import DownloadResult, DownloadState, DownloadUpdate


class TestConversions(unittest.TestCase):
    def test_parse_size(self):
        self.assertEqual(parse_size("1.50KiB"), 1536)
        self.assertEqual(parse_size("~2.00MiB"), 2 * 1024**2)
        self.assertEqual(parse_size("1.00GiB/s"), 1024**3)
        self.assertEqual(parse_size("12B"), 12)
        for text in ("", "Unknown", "Unknown speed"):
            self.assertIsNone(parse_size(text))

    def test_parse_eta(self):
        self.assertEqual(parse_eta("00:38"), 38)
        self.assertEqual(parse_eta("01:02:03"), 3723)
        for text in ("", "ETA", "Unknown", "--:--"):
            self.assertIsNone(parse_eta(text))

    def test_parse_percent(self):
        self.assertEqual(parse_percent("12.5%"), 12.5)
        self.assertEqual(parse_percent("100.1%"), 100)
        self.assertIsNone(parse_percent(""))


class TestBackendAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = BackendAdapter()

    def test_progress(self):
        self.assertEqual(self.adapter.get_options(), [])
        self.assertEqual(
            self.adapter.parse(
                "[download]  10.0% of ~5.00MiB at 1.00MiB/s ETA 01:02:03"
            ),
            DownloadUpdate(
                state=DownloadState.DOWNLOADING,
                progress=10.0,
                filesize=5 * 1024**2,
                speed=1024**2,
                eta=3723,
            ),
        )

    def test_unknown_values(self):
        update = self.adapter.parse(
            "[download]   0.1% of 5.00MiB at Unknown speed ETA Unknown ETA"
        )
        self.assertEqual((update.progress, update.speed, update.eta), (0.1, None, None))

    def test_playlist(self):
        update = self.adapter.parse("[download] Downloading video 2 of 5")
        self.assertEqual((update.playlist_index, update.playlist_size), (2, 5))

    def test_already_downloaded(self):
        update = self.adapter.parse("[download] a.mp4 has already been downloaded")
        self.assertIs(update.result, DownloadResult.ALREADY_DOWNLOADED)
        # The playlist may have more items
        self.assertIs(update.state, DownloadState.DOWNLOADING)
        self.assertEqual(update.filename, "a")

    def test_other_lines(self):
        for line in ("", "x", "[debug] x"):
            self.assertEqual(self.adapter.parse(line), DownloadUpdate())


class TestYtdlpAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = YtdlpAdapter()

    def parse(self, data: str) -> DownloadUpdate:
        return self.adapter.parse(self.adapter.TAG + data)

    def test_options(self):
        flag, template = self.adapter.get_options()
        self.assertEqual(flag, "--progress-template")
        self.assertTrue(template.startswith("download:[yt-dlg] "))

    def test_progress(self):
        self.assertEqual(
            self.parse(
                '{"status": "downloading", "downloaded_bytes": 7, "total_bytes": 28,'
                ' "speed": 5.5, "eta": 4}'
            ),
            DownloadUpdate(
                state=DownloadState.DOWNLOADING,
                progress=25.0,
                filesize=28,
                speed=5.5,
                eta=4,
            ),
        )

    def test_estimated_size(self):
        """The estimation of the fragments can be smaller than the download."""
        update = self.parse(
            '{"status": "downloading", "downloaded_bytes": 9,'
            ' "total_bytes_estimate": 8.5, "speed": null, "eta": null}'
        )
        self.assertEqual((update.progress, update.filesize), (100.0, 8))
        self.assertEqual((update.speed, update.eta), (None, None))

    def test_unknown_size(self):
        self.assertIsNone(
            self.parse('{"status": "downloading", "downloaded_bytes": 9}').progress
        )
        self.assertEqual(self.parse('{"status": "finished"}').progress, 100.0)

    def test_damaged_line(self):
        self.assertEqual(self.parse('{"status": "downl'), DownloadUpdate())

    def test_messages(self):
        update = self.adapter.parse("[download] Destination: a.mp4")
        self.assertEqual((update.filename, update.extension), ("a", ".mp4"))

    def test_null_values(self):
        line = '{"status": "downloading", "downloaded_bytes": null, "total_bytes": 5}'
        update = self.adapter.parse(YtdlpAdapter.TAG + line)
        self.assertEqual((update.progress, update.filesize), (0.0, 5))


class TestGetAdapter(unittest.TestCase):
    def test_get_adapter(self):
        self.assertIsInstance(get_adapter("/usr/bin/yt-dlp"), YtdlpAdapter)
        self.assertIsInstance(get_adapter("yt-dlp.exe"), YtdlpAdapter)
        for path in ("/home/yt-dlp/youtube-dl", "youtube-dl.exe"):
            self.assertNotIsInstance(get_adapter(path), YtdlpAdapter)


if __name__ == "__main__":
    unittest.main()
