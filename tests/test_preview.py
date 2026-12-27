"""Contains test cases for the preview.py module."""

import json
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import TempDirTestCase
from youtube_dl_gui import preview
from youtube_dl_gui.events import PreviewLoaded
from youtube_dl_gui.models import Preview
from youtube_dl_gui.preview import PreviewLoader

URL = "https://site/video"
INFO = {
    "title": "My\n video",
    "uploader": "Channel",
    "duration": 65.4,
    "thumbnails": [{"url": "https://site/a.jpg", "width": 480}],
}
VIDEO = {
    **INFO,
    "id": "1",
    "extractor_key": "Site",
    "webpage_url": URL,
    "formats": [{"url": "https://site/a.mp4"}],
}
OPTIONS = {"youtubedl_path": "dir", "cli_backend": "yt-dlp", "ignore_config": True}


def create_png(width: int = 32, height: int = 18) -> bytes:
    with tempfile.TemporaryDirectory() as directory:
        path = str(Path(directory, "a.png"))
        image = wx.Image(width, height)
        image.SaveFile(path, wx.BITMAP_TYPE_PNG)
        return Path(path).read_bytes()


class TestHelpers(unittest.TestCase):
    def test_is_url(self):
        for url in (URL, "HTTP://site", "http://127.0.0.1:80/a?b=c"):
            self.assertTrue(preview.is_url(url), url)
        for text in (
            "",
            "site",
            "ytsearch:a",
            "file:///a",
            "https://",
            "-x",
            "http://[",
        ):
            self.assertFalse(preview.is_url(text), text)
        self.assertFalse(preview.is_url("https://site/a b"))

    def test_command(self):
        options = {
            "youtubedl_path": "dir",
            "cli_backend": "yt-dlp",
            "ignore_config": True,
            "proxy": "http://proxy",
            "cmd_args": "--cookies a.txt --exec rm -o x --extractor-args=y",
        }
        with mock.patch.object(preview, "get_js_runtime_options", return_value=["js"]):
            command = preview.get_command(URL, options)

        self.assertEqual(command[0], str(Path("dir", "yt-dlp")))
        self.assertEqual(command[-2:], ["--", URL])
        self.assertIn("--dump-single-json", command)
        for expected in ("--ignore-config", "--proxy", "--cookies", "a.txt", "js"):
            self.assertIn(expected, command)
        self.assertIn("--extractor-args=y", command)
        # The preview must not have side effects
        self.assertFalse({"--exec", "rm", "-o", "x"} & set(command))

    def test_thumbnail_urls(self):
        sizes = {"small": 120, "big": 1280, "medium": 480, "best.webp": 480}
        info = {
            "thumbnail": "https://site/default",
            "thumbnails": [
                {"url": f"https://site/{name}", "width": width}
                for name, width in sizes.items()
            ]
            + [{"url": "file:///etc/passwd"}, {"id": "0"}, None],
        }
        names = [url.rsplit("/", 1)[1] for url in preview.get_thumbnail_urls(info)]
        self.assertEqual(names, ["medium", "big", "default", "small", "best.webp"])
        self.assertEqual(preview.get_thumbnail_urls({}), [])

    def test_image_size(self):
        self.assertEqual(preview.get_image_size(create_png()), (32, 18))
        self.assertEqual(preview.get_image_size(b"GIF89a\x20\x00\x12\x00"), (32, 18))
        segment = b"\xff\xe0\x00\x04ab"
        frame = b"\xff\xc0\x00\x11\x08" + struct.pack(">HH", 18, 32)
        self.assertEqual(
            preview.get_image_size(b"\xff\xd8" + segment + frame + b"rest"), (32, 18)
        )
        vp8x = b"RIFF1234WEBPVP8X" + b"\0" * 8 + b"\x1f\0\0\x11\0\0"
        self.assertEqual(preview.get_image_size(vp8x), (32, 18))
        for data in (
            b"",
            b"<html>",
            b"\xff\xd8",
            b"\xff\xd8\xff\xe0\x00\x00",
            b"GIF89a",
        ):
            self.assertIsNone(preview.get_image_size(data))

    def test_parse_info(self):
        expected = Preview(URL, "My video", "Channel", 65)
        self.assertEqual(preview.parse_info(URL, INFO), expected)
        self.assertEqual(
            preview.parse_info(
                URL, {"_type": "playlist", "title": "a", "playlist_count": 3}
            ),
            Preview(URL, "a", is_playlist=True, playlist_count=3),
        )
        self.assertEqual(
            preview.parse_info(URL, {"title": "a", "duration": "?", "uploader": 1}),
            Preview(URL, "a"),
        )
        self.assertIsNone(preview.parse_info(URL, {"title": None}))

    def test_reusable_information(self):
        self.assertTrue(preview.is_reusable(VIDEO))
        self.assertTrue(preview.is_reusable({**VIDEO, "live_status": "was_live"}))
        for changes in (
            {"_type": "playlist"},
            {"formats": []},
            {"id": None},
            {"extractor_key": None},
            {"webpage_url": None},
            {"is_live": True},
            {"live_status": "is_upcoming"},
        ):
            with self.subTest(changes=changes):
                self.assertFalse(preview.is_reusable({**VIDEO, **changes}))

    def test_reuse_key(self):
        """It depends on the options that change the information."""
        key = preview.get_reuse_key(OPTIONS)
        self.assertIsNotNone(key)
        for changes in ({"video_format": "22"}, {"to_audio": True}, {"retries": 2}):
            self.assertEqual(preview.get_reuse_key({**OPTIONS, **changes}), key)
        for changes in ({"proxy": "http://a"}, {"cmd_args": "--cookies a.txt"}):
            self.assertNotIn(preview.get_reuse_key({**OPTIONS, **changes}), (key, None))
        for changes in (
            {"cli_backend": "youtube-dl"},
            {"ignore_config": False},
            {"write_subs": True},
            {"cmd_args": "--live-from-start"},
        ):
            self.assertIsNone(preview.get_reuse_key({**OPTIONS, **changes}), changes)


class TestPreviewLoader(TempDirTestCase):
    """Run real processes using the Python interpreter as the CLI Backend."""

    def setUp(self):
        super().setUp()
        self.events = []
        self.output = json.dumps(INFO)
        self.scripts = {}
        patcher = mock.patch.object(preview, "get_command", self.get_command)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(
            preview.PreviewThread, "_download", side_effect=lambda url: create_png()
        )
        self.mock_download = patcher.start()
        self.addCleanup(patcher.stop)
        self.loader = PreviewLoader(self.events.append)
        self.addCleanup(self.loader.close)

    def get_command(self, url, _options):
        script = self.scripts.get(url, f"print({self.output!r})")
        return [sys.executable, "-c", script]

    def load(self, url: str = URL, object_id: int = 1, **options) -> PreviewLoaded:
        count = len(self.events)
        self.loader.request(object_id, url, options)
        self.wait(lambda: len(self.events) > count)
        return self.events[-1]

    def wait(self, condition):
        limit = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.01)

    def test_load(self):
        event = self.load()
        self.assertTrue(self.loader.accept(event))
        self.assertEqual((event.object_id, event.preview.title), (1, "My video"))
        self.assertEqual(event.preview.thumbnail.read_bytes(), create_png())
        self.assertIsNone(event.preview.info)

        self.loader.close()
        self.assertFalse(event.preview.thumbnail.parent.exists())

    def test_information_for_the_download(self):
        self.output = json.dumps(VIDEO)
        event = self.load(**OPTIONS)
        info = event.preview.info
        self.assertEqual(json.loads(info.path.read_text(encoding="utf-8")), VIDEO)
        self.assertEqual(info.key, preview.get_reuse_key(OPTIONS))
        self.assertIsNone(self.load(object_id=2, cli_backend="other").preview.info)

    def test_files_exist_until_the_item_is_removed(self):
        self.output = json.dumps(VIDEO)
        previews = []
        for object_id in range(1, 4):
            event = self.load(object_id=object_id, **OPTIONS)
            self.assertTrue(self.loader.accept(event))
            previews.append(event.preview)
        files = [path for loaded in previews for path in loaded.files]
        self.assertEqual(len(set(files)), 6)
        self.assertTrue(all(path.is_file() for path in files))

        self.loader.delete_files(previews[0])
        self.loader.delete_files(previews[0])  # It does not matter
        self.assertEqual([path.is_file() for path in files], [False] * 2 + [True] * 4)
        self.loader.close()
        self.assertFalse(any(path.exists() for path in files))

    def test_files_of_a_cancelled_preview(self):
        """The item is removed while its thumbnail is being downloaded."""
        self.output = json.dumps(VIDEO)
        self.mock_download.side_effect = lambda url: (
            self.loader.cancel(1) or create_png()
        )
        self.loader.request(1, URL, OPTIONS)
        thread = self.loader._threads[1]
        thread.join(20)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.events, [])
        self.assertEqual(list(self.loader._directory.iterdir()), [])

    def test_problems_with_the_thumbnail(self):
        """The rest of the information is still useful."""
        big = b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + struct.pack(">II", 60000, 60000)
        for effect in (OSError("offline"), [b"<html>"], [big]):
            with self.subTest(effect=effect):
                self.mock_download.side_effect = effect
                event = self.load()
                self.loader.accept(event)
                self.assertEqual(event.preview, Preview(URL, "My video", "Channel", 65))

    def test_problems_with_the_backend(self):
        for script in (
            "import sys; sys.exit('ERROR: private')",
            "print('{')",
            "print(1)",
        ):
            self.scripts[URL] = script
            with self.subTest(script=script):
                event = self.load()
                self.assertIsNone(event.preview)
                self.assertTrue(self.loader.accept(event))

        with mock.patch.object(preview, "get_command", return_value=["/missing"]):
            self.assertIsNone(self.load().preview)

    def start_slow(self, count: int = 1) -> list:
        self.scripts["slow"] = "import time; time.sleep(30)"
        for object_id in range(count):
            self.loader.request(object_id, "slow", {})
        threads = list(self.loader._threads.values())
        self.wait(lambda: all(thread._proc is not None for thread in threads))
        return threads

    def test_limit_of_threads(self):
        """A big batch does not start a lot of processes."""
        self.assertEqual(len(self.start_slow(5)), PreviewLoader.MAX_THREADS)
        self.assertEqual(len(self.loader._pending), 5 - PreviewLoader.MAX_THREADS)

    def test_prioritize(self):
        self.start_slow(PreviewLoader.MAX_THREADS)
        for object_id in (5, 6, 7, 8):
            self.loader.request(object_id, URL, {})
        self.loader.prioritize([8, 1, 6])
        self.assertEqual([item[0] for item in self.loader._pending], [8, 6, 5, 7])

    def test_requests_are_independent(self):
        slow = self.start_slow()[0]
        for object_id in (1, 2):
            event = self.load(object_id=object_id)
            self.assertEqual(event.object_id, object_id)
            self.assertTrue(self.loader.accept(event))
        self.assertTrue(slow.is_alive())

        with mock.patch.object(preview, "IS_WINDOWS", False):
            self.loader.cancel(0)
        slow.join(15)
        self.assertFalse(slow.is_alive())
        self.assertEqual(len(self.events), 2)

    def test_cancel_starts_the_next_one(self):
        self.start_slow(PreviewLoader.MAX_THREADS)
        self.loader.request(8, URL, {})
        self.loader.request(9, URL, {})
        self.loader.cancel(8)  # It was waiting
        self.loader.cancel(0)
        self.wait(lambda: self.events)
        self.assertEqual(self.events[0].object_id, 9)

    def test_cancel_all(self):
        threads = self.start_slow(5)
        self.loader.cancel_all()
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual((self.loader._pending, self.loader._threads), ([], {}))
        self.assertEqual(self.events, [])

    def test_windows_only_kills_the_process_if_needed(self):
        (thread,) = self.start_slow()

        with mock.patch.object(preview, "IS_WINDOWS", True), mock.patch.object(
            preview, "kill_process"
        ) as mock_kill:
            thread.cancel()
            mock_kill.assert_not_called()
            thread.cancel(force=True)
            mock_kill.assert_called_once()

        thread.cancel(force=True)
        thread.join(15)
        self.assertEqual(self.events, [])

    def test_obsolete_event(self):
        """The event was already emitted when the user removed the link."""
        event = self.load()
        self.loader.cancel(1)
        self.assertFalse(self.loader.accept(event))
        self.assertFalse(event.preview.thumbnail.exists())

    def test_socks_proxy_is_not_bypassed(self):
        thread = preview.PreviewThread.__new__(preview.PreviewThread)
        thread._options = {"proxy": "socks5://localhost:1"}
        mock.patch.stopall()
        with mock.patch.object(preview, "build_opener") as mock_opener:
            with self.assertRaises(ValueError):
                DOWNLOAD(thread, "https://site/a.jpg")
        mock_opener.assert_not_called()


DOWNLOAD = preview.PreviewThread._download


if __name__ == "__main__":
    unittest.main()
