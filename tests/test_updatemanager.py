"""Contains test cases for the updatemanager.py module."""

import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase
from youtube_dl_gui import binaries, updatemanager
from youtube_dl_gui.events import UpdateFailed, UpdateFinished
from youtube_dl_gui.updatemanager import UpdateThread
from youtube_dl_gui.utils import YOUTUBEDL_BIN, YTDLP_BIN

DATA_JSON = PATH.joinpath("fixtures/updatemanager_releases_latest.json").read_text(
    encoding="utf-8"
)


class TestUpdateThread(TempDirTestCase):
    NEW = b"new backend"

    def setUp(self):
        super().setUp()
        self.backend = self.path / YTDLP_BIN
        self.options = {"youtubedl_path": str(self.path), "cli_backend": YTDLP_BIN}
        self.responses = {}
        self.events = []

        patcher = mock.patch.object(binaries, "urlopen", self.urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updatemanager, "install_ffmpeg")
        self.mock_install = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updatemanager, "find_ffmpeg")
        self.mock_find = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updatemanager, "install_deno")
        self.mock_deno = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(updatemanager, "find_js_runtime")
        self.mock_runtime = patcher.start()
        self.addCleanup(patcher.stop)

    def urlopen(self, request, timeout):
        url = request.full_url
        if url not in self.responses:
            raise OSError("offline")
        return FakeResponse(self.responses[url], url)

    def publish(self, digest: str = ""):
        digest = digest or hashlib.sha256(self.NEW).hexdigest()
        self.responses = {
            "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest": json.dumps(
                {
                    "assets": [
                        {
                            "name": YTDLP_BIN,
                            "digest": f"sha256:{digest}",
                            "browser_download_url": "https://site/backend",
                        }
                    ]
                }
            ).encode(),
            "https://site/backend": self.NEW,
        }

    def test_unexpected_answers(self):
        """Without the last event it's not possible to download anything."""
        (url,) = ["https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"]
        for answer in (b"[]", b"{}", b"1", b'{"assets": [1]}', b"<html>", b"\xff"):
            with self.subTest(answer=answer):
                self.events.clear()
                self.responses = {url: answer}
                self.update()
                self.assertIsInstance(self.events[-2], UpdateFailed)
                self.assertEqual(self.events[-1], UpdateFinished())

    def update(self, **kwargs) -> UpdateThread:
        thread = UpdateThread(
            mock.Mock(options=self.options), self.events.append, **kwargs
        )
        thread.join(20)
        self.assertFalse(thread.is_alive())
        return thread

    def get_signals(self) -> list:
        """Return the names of the events with their component."""
        return [
            " ".join(
                filter(
                    None,
                    (
                        type(event).__name__,
                        getattr(getattr(event, "component", None), "value", ""),
                    ),
                )
            )
            for event in self.events
        ]

    @mock.patch("youtube_dl_gui.downloadmanager.UpdateThread", autospec=True)
    def test_init_check_sig(self, mock_update):
        update_thread = mock_update(opt_manager=None, quiet=False, daemon=False)
        self.assertIsInstance(update_thread, UpdateThread)

    def test_update_backend(self):
        self.publish()
        thread = self.update()

        self.assertEqual(thread.name, "UpdateManager")
        self.assertEqual(self.backend.read_bytes(), self.NEW)
        self.assertEqual(
            self.get_signals(),
            ["UpdateStarted backend", "UpdateSucceeded backend", "UpdateFinished"],
        )

    def test_other_backend(self):
        """It's not always the selected one, the options are not accepted yet."""
        self.publish()
        self.options["cli_backend"] = YOUTUBEDL_BIN
        self.update(cli_backend=YTDLP_BIN)
        self.assertEqual(self.backend.read_bytes(), self.NEW)
        self.assertEqual({event.name for event in self.events[:2]}, {YTDLP_BIN})
        self.assertEqual(self.options["cli_backend"], YOUTUBEDL_BIN)

    def test_quiet(self):
        self.publish()
        self.update(quiet=True)
        self.assertNotIn("UpdateFinished", self.get_signals())

    def test_youtube_dl_nightly(self):
        """The stable releases of youtube-dl are too old."""
        self.assertEqual(
            UpdateThread.LATEST_YOUTUBE_DL_API,
            "https://api.github.com/repos/ytdl-org/ytdl-nightly/releases/latest",
        )

    def test_checksums_file(self):
        """Some releases don't have the digest of the assets."""
        self.options["cli_backend"] = YOUTUBEDL_BIN
        release = json.loads(DATA_JSON)
        assets = {asset["name"]: asset for asset in release["assets"]}
        self.assertFalse(assets[YOUTUBEDL_BIN].get("digest"))
        digest = hashlib.sha256(self.NEW).hexdigest()
        self.responses = {
            UpdateThread.LATEST_YOUTUBE_DL_API: DATA_JSON.encode(),
            assets[YOUTUBEDL_BIN]["browser_download_url"]: self.NEW,
            assets["SHA2-256SUMS"][
                "browser_download_url"
            ]: f"{digest}  {YOUTUBEDL_BIN}\n".encode(),
        }
        self.update()
        self.assertEqual((self.path / YOUTUBEDL_BIN).read_bytes(), self.NEW)

    def test_windows_x86(self):
        """yt-dlp.exe is only for 64 bits, but the file always has the same name."""
        self.publish()
        (url,) = [url for url in self.responses if url.endswith("latest")]
        release = json.loads(self.responses[url])
        x86 = {**release["assets"][0], "name": "yt-dlp_x86.exe"}
        x86["browser_download_url"] = "https://site/x86"

        for target, expected in (
            (("windows", "x86"), "https://site/x86"),
            (("windows", "x86_64"), "https://site/backend"),
            (("linux", "x86"), "https://site/backend"),
        ):
            self.responses = {
                url: json.dumps({"assets": [*release["assets"], x86]}).encode(),
                expected: self.NEW,
            }
            self.backend.write_bytes(b"old")
            with self.subTest(target=target), mock.patch.object(
                updatemanager, "get_platform", return_value=target
            ):
                self.update()
                self.assertEqual(self.backend.read_bytes(), self.NEW)

    def test_failed_update_keeps_the_current_backend(self):
        self.backend.write_bytes(b"old")
        self.mock_find.return_value = None

        self.publish(digest="0" * 64)
        self.update()
        self.responses = {}
        self.update()

        self.assertEqual(self.backend.read_bytes(), b"old")
        self.assertEqual(
            self.get_signals(),
            ["UpdateStarted backend", "UpdateFailed backend", "UpdateFinished"] * 2,
        )
        self.mock_install.assert_not_called()

    def test_update_does_not_download_a_working_ffmpeg(self):
        self.publish()
        self.options["ffmpeg_path"] = "custom"
        self.update(install_ffmpeg=True)
        self.mock_find.assert_called_once_with("custom")
        self.mock_install.assert_not_called()

    def test_update_installs_missing_ffmpeg(self):
        self.publish()
        self.mock_find.return_value = None
        self.update(install_ffmpeg=True)
        self.mock_install.assert_called_once()
        self.assertEqual(
            self.get_signals(),
            [
                "UpdateStarted backend",
                "UpdateSucceeded backend",
                "UpdateStarted ffmpeg",
                "UpdateSucceeded ffmpeg",
                "UpdateFinished",
            ],
        )

    def test_missing_ffmpeg_needs_confirmation(self):
        self.publish()
        self.mock_find.return_value = None
        self.update()
        self.mock_install.assert_not_called()

    def test_reinstall_ffmpeg_does_not_update_the_backend(self):
        self.backend.write_bytes(b"old")
        self.publish()
        self.update(update_backend=False, reinstall_ffmpeg=True)
        self.mock_install.assert_called_once()
        self.assertEqual(self.backend.read_bytes(), b"old")

    def test_ffmpeg_error(self):
        self.mock_install.side_effect = binaries.ChecksumError("bad")
        self.update(update_backend=False, reinstall_ffmpeg=True)
        self.assertEqual(
            self.get_signals(),
            ["UpdateStarted ffmpeg", "UpdateFailed ffmpeg", "UpdateFinished"],
        )

    def test_error_can_be_translated(self):
        self.mock_install.side_effect = binaries.ChecksumError("No {0}", "SHA256")
        self.update(update_backend=False, reinstall_ffmpeg=True)
        (message,) = [e.message for e in self.events if hasattr(e, "message")]
        self.assertEqual(message, "No SHA256")
        self.assertEqual((message.text, message.values), ("No {0}", ("SHA256",)))

    def test_install_deno(self):
        self.backend.write_bytes(b"old")
        self.publish()
        self.update(update_backend=False, install_deno=True)
        self.mock_deno.side_effect = binaries.ChecksumError("bad")
        self.update(update_backend=False, install_deno=True)
        self.assertEqual(
            self.get_signals(),
            [
                "UpdateStarted deno",
                "UpdateSucceeded deno",
                "UpdateFinished",
                "UpdateStarted deno",
                "UpdateFailed deno",
                "UpdateFinished",
            ],
        )
        self.mock_install.assert_not_called()
        self.assertEqual(self.backend.read_bytes(), b"old")

    def test_check_requirements(self):
        self.mock_find.return_value = None
        result = updatemanager.check_requirements(self.options)
        self.assertEqual((result.has_backend, result.ffmpeg), (False, None))
        self.assertIs(result.js_runtime, self.mock_runtime.return_value)

        self.backend.write_bytes(b"backend")
        self.assertTrue(updatemanager.check_requirements(self.options).has_backend)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
