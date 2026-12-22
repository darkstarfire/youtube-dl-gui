#!/usr/bin/env python

"""Contains test cases for the downloadmanager.py module."""


import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import RLock, Thread
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.downloaders import YoutubeDLDownloader
from youtube_dl_gui.downloadmanager import DownloadManager, Worker
from youtube_dl_gui.events import ItemChanged, QueueFinished, QueueStopping
from youtube_dl_gui.ffmpegmanager import FFmpegLocation
from youtube_dl_gui.models import (
    DownloadItem,
    DownloadList,
    DownloadState,
    synchronized,
)

SLEEP = ["-c", "import time; print('[x] 1', flush=True); time.sleep(30)"]


class TestDownloadManager(unittest.TestCase):
    """Run real processes using the Python interpreter as the CLI Backend."""

    def setUp(self):
        self.events = []
        self.manager = None
        self.addCleanup(self.stop)

    def stop(self):
        if self.manager is not None and self.manager.is_alive():
            self.manager.stop_downloads()
            self.manager.join(20)

    def start(self, *scripts, workers_number=1):
        self.items = [
            DownloadItem(f"url{index}", script) for index, script in enumerate(scripts)
        ]
        self.downloads = DownloadList(list(self.items))
        options = {"workers_number": workers_number, "disable_update": True}

        with mock.patch(
            "youtube_dl_gui.downloadmanager.get_backend_path",
            return_value=Path(sys.executable),
        ), mock.patch("youtube_dl_gui.downloadmanager.find_ffmpeg", return_value=None):
            self.manager = DownloadManager(
                self.downloads, mock.Mock(options=options), emit=self.events.append
            )

    def wait(self, condition):
        limit = time.monotonic() + 20
        while not condition():
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.02)

    def get_states(self):
        return [item.state for item in self.items]

    def finish(self) -> QueueFinished:
        self.manager.join(20)
        self.assertFalse(self.manager.is_alive())
        self.assertIsInstance(self.events[-1], QueueFinished)
        return self.events[-1]

    def test_all_items(self):
        self.start(["-c", ""], ["-c", "import sys; sys.exit('ERROR: x: bad')"])
        event = self.finish()

        self.assertEqual((event.successful, event.stopped), (1, False))
        self.assertEqual(
            self.get_states(), [DownloadState.COMPLETED, DownloadState.FAILED]
        )
        self.assertEqual(self.items[1].error_message, "x: bad")
        self.assertIn(ItemChanged(self.items[0].object_id), self.events)

    def test_cancel_only_one_item(self):
        self.start(SLEEP, ["-c", ""])
        self.wait(lambda: self.items[0].state.is_active)
        self.manager.cancel(self.items[1].object_id)  # It's not active
        self.assertIs(self.items[1].state, DownloadState.QUEUED)
        self.manager.cancel(self.items[0].object_id)
        event = self.finish()

        self.assertFalse(event.stopped)
        self.assertEqual(
            self.get_states(), [DownloadState.CANCELLED, DownloadState.COMPLETED]
        )

    def test_cancel_with_several_active_items(self):
        """Only the worker of the item is stopped."""
        script = "import time; print('[x] 1', flush=True); time.sleep({0})"
        self.start(
            ["-c", script.format(30)], ["-c", script.format(1.5)], workers_number=2
        )
        self.wait(lambda: all(item.state.is_active for item in self.items))
        with mock.patch.object(
            YoutubeDLDownloader,
            "stop",
            autospec=True,
            side_effect=YoutubeDLDownloader.stop,
        ) as mock_stop:
            self.manager.cancel(self.items[0].object_id)
            self.assertEqual(mock_stop.call_count, 1)

        self.assertFalse(self.finish().stopped)
        self.assertEqual(
            self.get_states(), [DownloadState.CANCELLED, DownloadState.COMPLETED]
        )

    def test_cancel_while_post_processing(self):
        """FFmpeg, a child of the CLI Backend, must also be stopped."""
        with tempfile.TemporaryDirectory() as directory:
            beat = Path(directory, "beat")
            child = (
                "import sys, time\n"
                "for _ in range(600):\n"
                "    with open(sys.argv[1], 'a') as file: file.write('.')\n"
                "    time.sleep(0.05)\n"
            )
            backend = (
                "import subprocess, sys\n"
                "print('[download] Destination: a.f1.mp4', flush=True)\n"
                "print('[Merger] Merging formats into \"a.mkv\"', flush=True)\n"
                f"subprocess.run([sys.executable, '-c', {child!r}, {str(beat)!r}])\n"
            )
            self.start(["-c", backend], ["-c", ""])
            self.wait(
                lambda: self.items[0].state is DownloadState.PROCESSING
                and beat.exists()
            )
            self.manager.cancel(self.items[0].object_id)
            self.assertFalse(self.finish().stopped)
            self.assertEqual(
                self.get_states(), [DownloadState.CANCELLED, DownloadState.COMPLETED]
            )

            size = beat.stat().st_size
            time.sleep(0.4)
            self.assertEqual(beat.stat().st_size, size)

    def test_stop_keeps_the_queued_items(self):
        self.start(SLEEP, SLEEP, ["-c", ""], workers_number=2)
        self.wait(lambda: all(item.state.is_active for item in self.items[:2]))
        self.manager.stop_downloads()

        self.assertTrue(self.finish().stopped)
        self.assertIn(QueueStopping(), self.events)
        self.assertEqual(
            self.get_states(),
            [DownloadState.CANCELLED, DownloadState.CANCELLED, DownloadState.QUEUED],
        )

    def test_paused_items_are_ignored(self):
        self.start(SLEEP, ["-c", ""])
        self.downloads.change_state(self.items[1].object_id, DownloadState.PAUSED)
        self.wait(lambda: self.items[0].state.is_active)
        self.manager.cancel(self.items[0].object_id)
        self.finish()
        self.assertIs(self.items[1].state, DownloadState.PAUSED)


class TestWorker(unittest.TestCase):
    def run_worker(self, path: str) -> DownloadItem:
        item = DownloadItem("url", [])
        self.worker = Worker(DownloadList([item]), path)
        self.worker.download(item, item.options)
        while not self.worker.available():
            self.worker.join(0.05)
        self.worker.close()
        self.worker.join(10)
        self.assertFalse(self.worker.is_alive())
        return item

    def test_missing_binary(self):
        """The item gets the error when the CLI Backend does not exist."""
        item = self.run_worker(str(PATH / "missing" / "yt-dlp"))

        self.assertEqual(self.worker.successful, 0)
        self.assertIs(item.state, DownloadState.FAILED)
        self.assertIn("Failed to start CLI Backend", item.error_message)

    def test_unexpected_error(self):
        """The item must not be active forever."""
        with mock.patch.object(
            YoutubeDLDownloader, "download", side_effect=RuntimeError("bug")
        ):
            item = self.run_worker("yt-dlp")

        self.assertIs(item.state, DownloadState.FAILED)
        self.assertIn("bug", item.error_message)


class TestCheckBinaries(unittest.TestCase):
    """Test case for the download of the missing binaries."""

    js_options: list = []

    def run_manager(
        self, backend_exists: bool, ffmpeg, install_ffmpeg: bool = False, **options
    ):
        module = "youtube_dl_gui.downloadmanager"
        path = Path(__file__) if backend_exists else PATH / "missing"
        opt_manager = mock.Mock(
            options={
                "youtubedl_path": str(path.parent),
                "cli_backend": path.name,
                "workers_number": 1,
                "disable_update": False,
                **options,
            }
        )
        dwl_list = DownloadList([DownloadItem("url", ["-i"])])

        with mock.patch(f"{module}.Worker") as mock_worker, mock.patch(
            f"{module}.UpdateThread"
        ) as mock_update, mock.patch(
            f"{module}.find_ffmpeg", return_value=ffmpeg
        ), mock.patch(
            f"{module}.get_js_runtime_options", return_value=self.js_options
        ):
            worker = mock_worker.return_value
            worker.successful = 0
            worker.download.side_effect = lambda item, _options: dwl_list.change_state(
                item.object_id, DownloadState.COMPLETED
            )
            manager = DownloadManager(
                dwl_list,
                opt_manager,
                daemon=True,
                install_ffmpeg=install_ffmpeg,
            )
            manager.join(10)

        self.assertFalse(manager.is_alive())
        return mock_update, worker.download.call_args[0][1]

    def setUp(self):
        self.ffmpeg = FFmpegLocation(Path("ffmpeg"), FFmpegLocation.MANAGED)

    def test_nothing_is_missing(self):
        mock_update, options = self.run_manager(True, self.ffmpeg)
        mock_update.assert_not_called()
        self.assertEqual(options, ["-i", "--ffmpeg-location", "ffmpeg"])

    def test_js_runtime(self):
        self.js_options = ["--js-runtimes", "node:/bin/node"]
        _update, options = self.run_manager(True, None)
        self.assertEqual(options, ["-i", *self.js_options])

    def test_missing_backend(self):
        mock_update, _ = self.run_manager(False, self.ffmpeg)
        self.assertTrue(mock_update.call_args[1]["update_backend"])

    def test_missing_ffmpeg(self):
        mock_update, options = self.run_manager(True, None, install_ffmpeg=True)
        self.assertFalse(mock_update.call_args[1]["update_backend"])
        self.assertTrue(mock_update.call_args[1]["install_ffmpeg"])
        self.assertEqual(options, ["-i"])

    def test_missing_ffmpeg_needs_confirmation(self):
        mock_update, _ = self.run_manager(True, None)
        mock_update.assert_not_called()

        mock_update, _ = self.run_manager(False, None)
        self.assertFalse(mock_update.call_args[1]["install_ffmpeg"])

    def test_updates_disabled(self):
        mock_update, _ = self.run_manager(False, None, disable_update=True)
        mock_update.assert_not_called()


class TestSynchronized(unittest.TestCase):
    def test_lock_is_released_after_exception(self):
        lock = RLock()

        @synchronized(lock)
        def fail():
            raise KeyError

        with self.assertRaises(KeyError):
            fail()

        # An RLock is reentrant so check it from another thread
        acquired = []
        thread = Thread(target=lambda: acquired.append(lock.acquire(timeout=1)))
        thread.start()
        thread.join()
        self.assertEqual(acquired, [True])


def main():
    unittest.main()


if __name__ == "__main__":
    main()
