"""Contains test cases for the DownloadItem object."""

import sys
import unittest
from pathlib import Path

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.adapters import YtdlpAdapter
from youtube_dl_gui.models import (
    DownloadItem,
    DownloadResult,
    DownloadState,
    DownloadUpdate,
)


class TestDownloadItem(unittest.TestCase):
    def setUp(self):
        self.item = DownloadItem("url", ["-f", "flv"])

    def test_init(self):
        self.assertIs(self.item.state, DownloadState.QUEUED)
        self.assertEqual(self.item.object_id, hash("url" + str(["-f", "flv"])))
        self.assertEqual(self.item.title, "url")
        self.assertEqual(self.item.progress, 0.0)
        self.assertEqual(self.item.files, [])
        self.assertEqual(self.item.error_message, "")

    def test_comparison(self):
        self.assertEqual(self.item, DownloadItem("url", ["-f", "flv"]))
        self.assertNotEqual(self.item, DownloadItem("url2", ["-f", "flv"]))
        self.assertNotEqual(self.item, DownloadItem("url", ["-f", "mp4"]))
        self.assertNotEqual(self.item, "url")

    def test_progress(self):
        self.item.apply(
            DownloadUpdate(
                DownloadState.DOWNLOADING, progress=2.5, filesize=99, speed=10.0, eta=3
            )
        )
        self.assertEqual((self.item.progress, self.item.filesize), (2.5, 99))
        self.assertEqual((self.item.speed, self.item.eta), (10.0, 3))

        # The unknown values don't replace the progress
        self.item.apply(DownloadUpdate(DownloadState.PROCESSING))
        self.assertEqual((self.item.progress, self.item.filesize), (2.5, 99))
        self.assertEqual((self.item.speed, self.item.eta), (None, None))

        self.item.apply(DownloadUpdate(DownloadState.COMPLETED))
        self.assertEqual(self.item.progress, 100.0)

    def test_playlist(self):
        first = DownloadUpdate(playlist_index=1, playlist_size=10)
        file1 = DownloadUpdate(path="dir", filename="one.f1", extension=".mp4")
        file2 = DownloadUpdate(path="dir", filename="two", extension=".mp4")

        self.item.path = "destination"
        self.assertEqual(self.item.folder, "destination")
        self.item.apply(first)
        self.item.apply(file1)
        self.assertEqual(self.item.title, "one.f1")
        self.assertEqual(self.item.folder, "dir")

        self.item.apply(DownloadUpdate(playlist_index=2, playlist_size=10))
        self.item.apply(file2)
        self.assertEqual(self.item.files, [Path("dir", "two.mp4")])

        # "Maximum number of downloads reached", the user can open the last file
        self.item.apply(DownloadUpdate(playlist_index=3, playlist_size=10))
        self.assertEqual(self.item.files, [Path("dir", "two.mp4")])

    def test_merged_file_is_the_last_one(self):
        """Lines printed by yt-dlp."""
        adapter = YtdlpAdapter()

        for line in (
            "[download] Destination: clip.f137.mp4",
            '[yt-dlg] {"status": "finished", "downloaded_bytes": 5, "total_bytes": 5}',
            "[download] Destination: clip.f140.m4a",
            '[Merger] Merging formats into "clip.mp4"',
            "Deleting original file clip.f140.m4a (pass -k to keep)",
        ):
            self.item.apply(adapter.parse(line))

        self.assertIs(self.item.state, DownloadState.PROCESSING)
        self.assertEqual(self.item.files[-1], Path("clip.mp4"))

    def test_reset(self):
        for state in DownloadState:
            with self.subTest(state=state):
                item = DownloadItem("url", [])
                item.path = "destination"
                item.apply(
                    DownloadUpdate(
                        state,
                        DownloadResult.FILESIZE_ABORT,
                        progress=50.0,
                        filename="a",
                        error_message="bad",
                    )
                )

                if state.is_active:
                    self.assertRaises(RuntimeError, item.reset)
                    continue

                item.reset()
                self.assertIs(item.state, DownloadState.QUEUED)
                self.assertIs(item.result, DownloadResult.NONE)
                self.assertEqual((item.progress, item.files), (0.0, []))
                self.assertEqual((item.error_message, item.path), ("", "destination"))


def main():
    unittest.main()


if __name__ == "__main__":
    main()
