"""Contains test cases for the preview.py module and its card."""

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
from tests.test_mainframe import FFMPEG, OptionsTestCase
from youtube_dl_gui import mainframe, preview
from youtube_dl_gui.events import PreviewLoaded, RequirementsChecked
from youtube_dl_gui.models import Preview
from youtube_dl_gui.panels import AddPanel, load_thumbnail
from youtube_dl_gui.preview import PreviewLoader

URL = "https://site/video"
INFO = {
    "title": "My\n video",
    "uploader": "Channel",
    "duration": 65.4,
    "thumbnails": [{"url": "https://site/a.jpg", "width": 480}],
}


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

    def load(self, url: str = URL, **options) -> PreviewLoaded:
        count = len(self.events)
        self.loader.request(url, options)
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
        self.assertEqual((event.url, event.preview.title), (URL, "My video"))
        self.assertEqual(event.preview.thumbnail.read_bytes(), create_png())

        # It's remembered
        event = self.load()
        self.assertTrue(self.loader.accept(event))
        self.mock_download.assert_called_once()

        self.loader.close()
        self.assertFalse(event.preview.thumbnail.parent.exists())

    def test_problems_with_the_thumbnail(self):
        """The rest of the information is still useful."""
        big = b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + struct.pack(">II", 60000, 60000)
        for effect in (OSError("offline"), [b"<html>"], [big]):
            with self.subTest(effect=effect):
                self.mock_download.side_effect = effect
                self.assertEqual(
                    self.load().preview, Preview(URL, "My video", "Channel", 65)
                )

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

    def test_new_url_cancels_the_previous_one(self):
        self.scripts["slow"] = "import time; time.sleep(30)"
        self.loader.request("slow", {})
        thread = self.loader._thread
        self.wait(lambda: thread._proc is not None)

        with mock.patch.object(preview, "IS_WINDOWS", False):
            event = self.load()
        thread.join(15)

        self.assertFalse(thread.is_alive())
        self.assertEqual([event.url for event in self.events], [URL])
        self.assertTrue(self.loader.accept(event))

    def test_windows_only_kills_the_process_if_needed(self):
        self.scripts["slow"] = "import time; time.sleep(30)"
        self.loader.request("slow", {})
        thread = self.loader._thread
        self.wait(lambda: thread._proc is not None)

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
        """The event was already emitted when the user changed the link."""
        event = self.load()
        self.loader.cancel()
        self.assertFalse(self.loader.accept(event))

    def test_socks_proxy_is_not_bypassed(self):
        thread = preview.PreviewThread.__new__(preview.PreviewThread)
        thread._options = {"proxy": "socks5://localhost:1"}
        mock.patch.stopall()
        with mock.patch.object(preview, "build_opener") as mock_opener:
            with self.assertRaises(ValueError):
                DOWNLOAD(thread, "https://site/a.jpg")
        mock_opener.assert_not_called()


DOWNLOAD = preview.PreviewThread._download


class TestCard(OptionsTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("youtube_dl_gui.controller.PreviewLoader")
        self.loader = patcher.start().return_value
        self.addCleanup(patcher.stop)
        # The time is simulated
        patcher = mock.patch.object(wx.Timer, "StartOnce")
        self.mock_timer = patcher.start()
        self.addCleanup(patcher.stop)

        self.window = mainframe.MainFrame(self.opt_manager)
        self.panel = self.window.add_panel
        self.controller = self.window.controller
        self.emit(RequirementsChecked(True, FFMPEG))
        self.mock_timer.reset_mock()

    def emit(self, event):
        self.controller.emit(event)
        self.controller.flush()

    def write(self, text: str):
        self.panel.urls.ChangeValue(text)
        self.panel._on_urls(mock.Mock())

    def fire(self):
        self.panel._on_preview_timer(mock.Mock())

    def get_urls(self) -> list:
        return [call[0][0] for call in self.loader.request.call_args_list]

    def is_shown(self) -> bool:
        return self.panel.preview.IsShown()

    def test_debounce(self):
        self.assertTrue(450 <= AddPanel.PREVIEW_DELAY <= 600)

        for length in range(len("https://s"), len(URL) + 1):
            self.write(URL[:length])
        self.assertEqual(self.mock_timer.call_count, len(URL) - len("https://s") + 1)
        self.mock_timer.assert_called_with(AddPanel.PREVIEW_DELAY)
        self.loader.request.assert_not_called()

        self.fire()
        self.assertEqual(self.get_urls(), [URL])
        self.assertTrue(self.is_shown())

        # A change that does not affect the link
        self.mock_timer.reset_mock()
        self.write(URL + "\n")
        self.mock_timer.assert_not_called()
        self.assertTrue(self.is_shown())

    def test_text_event(self):
        """Pasting or clearing the text sends the event."""
        self.panel.add_text(URL)
        self.mock_timer.assert_called_once_with(AddPanel.PREVIEW_DELAY)
        self.panel.urls.Clear()
        self.assertEqual(self.panel._preview_url, "")

    def test_last_link(self):
        self.write("https://site/1\nhttps://site/2\n")
        self.fire()
        self.assertEqual(self.get_urls(), ["https://site/2"])

        self.panel.show_preview(Preview("https://site/2", "b"))
        self.panel._remove_previewed_url()
        self.assertEqual(self.panel.get_urls(), ["https://site/1"])
        self.assertFalse(self.is_shown())

    def test_preview(self):
        self.window.SetSize(self.window.GetMinSize())
        self.window.Layout()
        self.window._panel.Layout()
        self.write(URL)
        self.fire()
        loading_height = self.panel.preview.GetSize().height
        path = Path(self.options["save_path"], "a.png")
        path.write_bytes(create_png())
        self.emit(
            PreviewLoaded(1, URL, Preview(URL, "A & B", "Me", 3723, thumbnail=path))
        )

        card = self.panel.preview
        self.assertTrue(self.is_shown())
        self.assertEqual(card.title.GetLabelText(), "A & B")
        self.assertIn("1:02:03", card.detail.GetLabelText())
        self.assertTrue(card.thumbnail.IsShown())
        # The thumbnail is not cut
        self.assertEqual(card.GetSize().height, loading_height)
        self.assertGreaterEqual(
            loading_height, card.FromDIP(wx.Size(*card.THUMBNAIL_SIZE)).height
        )
        self.assertEqual(
            card.thumbnail.GetSize(), card.FromDIP(wx.Size(*card.THUMBNAIL_SIZE))
        )

        # The next one does not have thumbnail
        self.panel.show_preview(Preview(URL, "B"))
        self.assertFalse(card.thumbnail.IsShown())

        self.write("")
        self.loader.cancel.assert_called()
        self.assertFalse(self.is_shown())

    def test_no_preview(self):
        """The problems are not reported and it's possible to download."""
        self.write(URL)
        self.fire()
        self.emit(PreviewLoaded(1, URL, None))
        self.assertFalse(self.is_shown())
        self.assertFalse(self.window.info_bar.IsShown())
        self.assertTrue(self.panel.download_button.IsEnabled())

    def test_obsolete_preview(self):
        self.write(URL)
        self.loader.accept.return_value = False
        self.emit(PreviewLoaded(1, URL, Preview(URL, "old")))
        self.assertFalse(self.is_shown())

    def test_text_without_links(self):
        self.write("ytsearch:cats")
        self.mock_timer.assert_not_called()
        self.assertFalse(self.is_shown())

    def test_missing_backend(self):
        self.emit(RequirementsChecked(False, None))
        self.write(URL)
        self.fire()
        self.loader.request.assert_not_called()
        self.assertFalse(self.is_shown())

        self.mock_timer.reset_mock()
        self.emit(RequirementsChecked(True, FFMPEG))
        self.mock_timer.assert_called_with(AddPanel.PREVIEW_DELAY)

    def test_update_cancels_the_preview(self):
        self.write(URL)
        self.fire()
        with mock.patch("youtube_dl_gui.controller.UpdateThread"):
            self.window.update_backend()
        self.loader.cancel.assert_called_with(force=True)
        self.assertFalse(self.is_shown())

    def test_long_title_does_not_change_the_window(self):
        width = self.window._panel.GetSizer().GetMinSize().width
        self.panel.show_preview(Preview(URL, "W" * 500, "W" * 500))
        self.assertLessEqual(self.window._panel.GetSizer().GetMinSize().width, width)

    def test_thumbnail_keeps_the_aspect_ratio(self):
        path = Path(self.options["save_path"], "a.png")
        path.write_bytes(create_png(20, 40))
        bitmap = load_thumbnail(path, (96, 54)).GetBitmap(wx.Size(96, 54))
        image = bitmap.ConvertToImage()
        self.assertEqual(image.GetSize(), (96, 54))
        visible = [x for x in range(96) if image.GetAlpha(x, 27) > 128]
        self.assertAlmostEqual(len(visible), 27, delta=1)

        path.write_bytes(b"not an image")
        self.assertIsNone(load_thumbnail(path, (96, 54)))


if __name__ == "__main__":
    unittest.main()
