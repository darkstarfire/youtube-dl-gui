"""Contains test cases for the controller.py module."""

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from pubsub import pub as Publisher

from youtube_dl_gui import controller as module
from youtube_dl_gui.binaries import BinaryError
from youtube_dl_gui.controller import QueueController
from youtube_dl_gui.events import (
    AppUpdateReady,
    Component,
    ItemChanged,
    PreviewLoaded,
    QueueFinished,
    RequirementsChecked,
    UpdateFailed,
    UpdateFinished,
    UpdateProgress,
)
from youtube_dl_gui.models import (
    DownloadState,
    DownloadUpdate,
    Preview,
    PreviewState,
    StagedUpdate,
)
from youtube_dl_gui.optionsmanager import OptionsManager


class ControllerTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.options = OptionsManager(temp_dir.name)

        for name in (
            "wx",
            "DownloadManager",
            "PreviewLoader",
            "UpdateThread",
            "RequirementsThread",
            "ReleaseChecker",
            "AppUpdateThread",
            "install_update",
            "remove_leftovers",
            "start_update_helper",
        ):
            patcher = mock.patch.object(module, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

        self.controller = QueueController(self.options)
        self.loader = self.PreviewLoader.return_value
        self.messages = []
        Publisher.subscribe(self.on_list, module.LIST_TOPIC)
        Publisher.subscribe(self.on_items, module.ITEMS_TOPIC)
        Publisher.subscribe(self.on_event, module.EVENT_TOPIC)

    def on_list(self):
        self.messages.append("list")

    def on_items(self, object_ids):
        self.messages.append(object_ids)

    def on_event(self, event):
        self.messages.append(event)

    def add(self, count: int = 3) -> list:
        self.controller.add(f"url{index}" for index in range(count))
        self.messages.clear()
        return self.controller.downloads.get_items()

    def get_urls(self) -> str:
        return "".join(i.url[-1] for i in self.controller.downloads.get_items())


class TestAppUpdate(ControllerTestCase):
    UPDATE = StagedUpdate("2.1.0", Path("new"), "0" * 64, Path("yt-dlg"))

    def send(self, event):
        self.controller.emit(event)
        self.controller.flush()

    def test_checks_depend_on_the_option(self):
        self.controller.check_releases()
        self.controller.check_releases()
        self.ReleaseChecker.assert_called_once()

        self.options.options["check_releases"] = False
        self.controller.check_releases()
        self.ReleaseChecker.return_value.cancel.assert_called_once()
        self.controller.check_releases()
        self.ReleaseChecker.assert_called_once()

    def test_update_does_not_block_the_downloads(self):
        self.add(1)
        self.controller.update_app()
        self.controller.update_app()
        self.AppUpdateThread.assert_called_once()
        self.assertFalse(self.controller.can_update_app)
        self.assertTrue(self.controller.can_download)
        self.assertTrue(self.controller.start())

    def test_installed_after_closing(self):
        self.controller.update_app()
        self.send(AppUpdateReady(self.UPDATE))
        self.assertFalse(self.controller.can_update_app)

        # The option can be enabled again, the new file is still needed
        self.controller.check_releases()
        self.remove_leftovers.assert_not_called()

        self.controller.close()
        self.install_update.assert_not_called()
        self.controller.install_app_update()
        self.controller.install_app_update()
        self.install_update.assert_called_once_with(self.UPDATE)

    def test_failed_download(self):
        self.controller.update_app()
        self.send(UpdateFailed(Component.APP, "offline"))
        self.assertTrue(self.controller.can_update_app)
        self.controller.install_app_update()
        self.install_update.assert_not_called()

    def test_failed_installation(self):
        self.controller.log_manager = mock.Mock()
        self.send(AppUpdateReady(self.UPDATE))
        self.install_update.side_effect = BinaryError("full disk")
        self.controller.install_app_update()
        self.assertIn("full disk", self.controller.log_manager.log.call_args[0][0])

    def test_restart(self):
        """The other process installs the new version and opens it."""
        self.options.options["locale_name"] = "pt_BR"
        self.send(AppUpdateReady(self.UPDATE))
        self.controller.request_restart()
        self.controller.close()
        self.start_update_helper.assert_not_called()
        self.assertEqual(self.controller.finish_app_update(), "")
        self.start_update_helper.assert_called_once_with(self.UPDATE, "pt_BR")
        self.install_update.assert_not_called()

        # Only once
        self.assertEqual(self.controller.finish_app_update(), "")
        self.start_update_helper.assert_called_once()
        self.install_update.assert_not_called()

    def test_close_without_restart(self):
        self.send(AppUpdateReady(self.UPDATE))
        self.controller.close()
        self.assertEqual(self.controller.finish_app_update(), "")
        self.start_update_helper.assert_not_called()
        self.install_update.assert_called_once_with(self.UPDATE)

    def test_restart_without_update(self):
        self.assertFalse(self.controller.is_app_update_ready)
        self.controller.request_restart()
        self.assertEqual(self.controller.finish_app_update(), "")
        self.start_update_helper.assert_not_called()
        self.install_update.assert_not_called()

    def test_failed_restart(self):
        """The new version is installed anyway, the user has to open it."""
        self.start_update_helper.side_effect = OSError("no memory")

        for error, text in (
            (None, "could not be opened"),
            (BinaryError("full disk"), "could not be installed: full disk"),
        ):
            with self.subTest(error=error):
                self.install_update.reset_mock()
                self.install_update.side_effect = error
                self.send(AppUpdateReady(self.UPDATE))
                self.controller.request_restart()
                self.assertIn(text, self.controller.finish_app_update())
                self.install_update.assert_called_once_with(self.UPDATE)


class TestEvents(ControllerTestCase):
    def test_events_are_batched(self):
        """A lot of events, from several threads, are only one update."""

        def emit():
            for index in range(200):
                self.controller.emit(ItemChanged(index % 4))
                self.controller.emit(UpdateProgress(Component.FFMPEG, index))

        threads = [threading.Thread(target=emit) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(self.messages, [])
        self.wx.CallAfter.assert_called_once_with(
            self.wx.CallLater, QueueController.FLUSH_INTERVAL, self.controller.flush
        )

        self.controller.flush()
        self.assertEqual(self.messages[0], {0, 1, 2, 3})
        self.assertEqual(len(self.messages), 2)
        self.assertIsInstance(self.messages[1], UpdateProgress)

        self.controller.emit(ItemChanged(9))
        self.assertEqual(self.wx.CallAfter.call_count, 2)

    def test_update_rate(self):
        """Between 4 and 10 times per second."""
        self.assertTrue(4 <= 1000 / QueueController.FLUSH_INTERVAL <= 10)

    def test_update_rate_with_real_time(self):
        """Simulate one second of events with the clock of the GUI."""
        scheduled = []
        self.wx.CallAfter.side_effect = lambda later, delay, function: (
            scheduled.append((now + delay, function))
        )

        for now in range(0, 1000, 5):
            while scheduled and scheduled[0][0] <= now:
                scheduled.pop(0)[1]()
            self.controller.emit(ItemChanged(now % 3))

        self.assertTrue(5 <= len(self.messages) <= 7, len(self.messages))
        self.assertEqual(self.messages[0], {0, 1, 2})

    def test_closed(self):
        self.controller.emit(ItemChanged(1))
        self.controller.close()
        self.controller.emit(ItemChanged(2))
        self.controller.flush()

        self.assertEqual(self.messages, [])
        self.assertEqual(self.wx.CallAfter.call_count, 1)

    def test_requirements(self):
        self.assertTrue(self.controller.can_download)
        self.controller.emit(RequirementsChecked(False, None))
        self.controller.flush()
        self.assertFalse(self.controller.can_download)

        self.add()
        self.assertFalse(self.controller.start())
        self.DownloadManager.assert_not_called()

    def test_update(self):
        self.assertTrue(self.controller.update_backend())
        self.assertFalse(self.controller.install_ffmpeg())
        self.assertFalse(self.controller.can_download)

        self.controller.emit(UpdateFinished())
        self.controller.flush()
        self.UpdateThread.return_value.join.assert_called_once()
        self.assertTrue(self.controller.install_ffmpeg())
        self.assertEqual(
            self.UpdateThread.call_args[1],
            {"update_backend": False, "reinstall_ffmpeg": True},
        )


class TestQueue(ControllerTestCase):
    def test_add(self):
        added = self.controller.add(["a", "b", "a"])
        self.assertEqual(len(added), 2)
        self.assertEqual(self.controller.add(["b"]), [])
        self.assertEqual(self.messages, ["list"])

        item = self.controller.downloads.get_items()[0]
        self.assertEqual(item.object_id, added[0])
        self.assertIs(item.state, DownloadState.READY)
        self.assertEqual(item.path, self.options.options["save_path"])
        self.DownloadManager.assert_not_called()

    def test_start_and_finish(self):
        self.assertFalse(self.controller.start())
        item = self.add(1)[0]
        self.assertTrue(self.controller.start(install_ffmpeg=True))
        self.assertTrue(self.controller.start())
        self.DownloadManager.assert_called_once()
        self.assertTrue(self.DownloadManager.call_args[1]["install_ffmpeg"])
        self.assertFalse(self.controller.update_backend())

        item.state = DownloadState.COMPLETED
        self.messages.clear()
        event = QueueFinished(1, 2.0, False)
        self.controller.emit(event)
        self.controller.flush()
        self.assertFalse(self.controller.is_running)
        self.assertEqual(self.messages, [event])

    def test_item_added_while_finishing(self):
        self.add(1)
        self.controller.start()
        self.messages.clear()
        self.controller.emit(QueueFinished(1, 2.0, False))
        self.controller.flush()

        self.assertTrue(self.controller.is_running)
        self.assertEqual(self.DownloadManager.call_count, 2)
        self.assertEqual(self.messages, [])

    def test_stopped_queue_does_not_start_again(self):
        (item,) = self.add(1)
        self.controller.start()
        self.assertIs(item.state, DownloadState.QUEUED)
        self.controller.stop()
        self.assertIs(item.state, DownloadState.READY)
        self.DownloadManager.return_value.stop_downloads.assert_called_once()
        self.controller.emit(QueueFinished(0, 2.0, True))
        self.controller.flush()
        self.assertFalse(self.controller.is_running)

    def test_finish_when_it_is_not_possible_to_start(self):
        """The user interface always knows that the queue is not running."""
        self.add(1)
        self.controller.start()
        self.messages.clear()
        self.controller.requirements = RequirementsChecked(False, None)
        self.controller.emit(QueueFinished(0, 2.0, False))
        self.controller.flush()
        self.assertEqual(len(self.messages), 1)

    def test_cancel(self):
        items = self.add()
        self.controller.start()
        items[1].state = DownloadState.DOWNLOADING
        items[2].state = DownloadState.PAUSED
        self.controller.cancel([item.object_id for item in items])

        self.assertIs(items[0].state, DownloadState.CANCELLED)
        self.assertIs(items[2].state, DownloadState.CANCELLED)
        self.DownloadManager.return_value.cancel.assert_called_once_with(
            items[1].object_id
        )

    def test_pause_resume_and_retry(self):
        items = self.add()
        ids = [item.object_id for item in items]
        items[1].state = DownloadState.DOWNLOADING
        items[2].state = DownloadState.FAILED

        self.controller.pause(ids)
        self.assertEqual(
            [item.state for item in items],
            [DownloadState.PAUSED, DownloadState.DOWNLOADING, DownloadState.FAILED],
        )
        self.controller.resume(ids)
        self.assertIs(items[0].state, DownloadState.QUEUED)
        self.controller.retry(ids)
        self.assertIs(items[1].state, DownloadState.DOWNLOADING)
        self.assertIs(items[2].state, DownloadState.QUEUED)
        self.assertTrue(self.controller.is_running)

    def test_remove(self):
        items = self.add(4)
        items[0].state = DownloadState.COMPLETED
        items[1].state = DownloadState.PROCESSING
        items[2].state = DownloadState.FAILED

        self.controller.remove_completed()
        self.assertEqual(self.get_urls(), "123")
        self.controller.remove([items[2].object_id, 999])
        self.assertEqual(self.get_urls(), "13")

    def test_remove_an_active_item(self):
        """It's cancelled and it disappears when its process ends."""
        items = self.add(2)
        self.controller.start()
        items[0].state = DownloadState.DOWNLOADING
        self.controller.remove([items[0].object_id])
        self.DownloadManager.return_value.cancel.assert_called_once_with(
            items[0].object_id
        )
        self.controller.flush()
        self.assertEqual(self.get_urls(), "01")

        items[0].state = DownloadState.CANCELLED
        self.controller.emit(ItemChanged(items[0].object_id))
        self.controller.flush()
        self.assertEqual(self.get_urls(), "1")
        self.assertIs(items[1].state, DownloadState.QUEUED)

    def test_remove_deletes_the_preview(self):
        (item,) = self.add(1)
        item.preview = Preview("url0", "title")
        self.controller.remove([item.object_id])
        self.loader.cancel.assert_called_once_with(item.object_id)
        self.loader.delete_files.assert_called_once_with(item.preview)

    def test_start_only_one(self):
        items = self.add(3)
        self.assertTrue(self.controller.start([items[1].object_id]))
        self.assertEqual(
            [item.state for item in items],
            [DownloadState.READY, DownloadState.QUEUED, DownloadState.READY],
        )
        # When it finishes the other ones are still waiting
        items[1].state = DownloadState.COMPLETED
        self.controller.emit(QueueFinished(1, 2.0, False))
        self.controller.flush()
        self.assertFalse(self.controller.is_running)
        self.assertEqual(self.DownloadManager.call_count, 1)

    def test_start_all(self):
        """Only the ready items, in the order of the list."""
        items = self.add(5)
        for item, state in zip(items, (DownloadState.COMPLETED, DownloadState.PAUSED)):
            item.state = state
        self.controller.move_before([items[4].object_id], items[0].object_id)
        self.controller.start()

        fetched = []
        while self.controller.downloads.fetch_next() is not None:
            item = self.controller.downloads.fetch_next()
            fetched.append(item.url)
            item.state = DownloadState.COMPLETED
        self.assertEqual(fetched, ["url4", "url2", "url3"])
        self.assertIs(items[1].state, DownloadState.PAUSED)

    def test_download_again(self):
        """Finished items use the current options, but not the old information."""
        (item,) = self.add(1)
        preview = item.preview = Preview("url0", "title")
        item.state = DownloadState.FAILED
        item.error_message = "bad"
        self.options.options["preset"] = "720p"
        self.controller.start([item.object_id])
        self.assertIs(item.state, DownloadState.QUEUED)
        self.assertEqual((item.error_message, item.preview), ("", preview))
        self.assertIn("720", " ".join(item.options))
        self.assertIsNone(item.reuse_key)

    def test_options_of_the_moment_of_the_download(self):
        items = self.add(2)
        items[1].options.append("--clip")
        self.options.options.update(preset="720p", save_path="/other")
        self.controller.start()
        for item in items:
            self.assertIn("720", " ".join(item.options))
            self.assertEqual(item.path, "/other")
        self.assertNotIn("--clip", items[0].options)
        self.assertEqual(items[1].options[-1], "--clip")

    def test_same_link_with_other_format(self):
        (item,) = self.add(1)
        self.options.options["preset"] = "720p"
        self.assertEqual(self.controller.add(["url0"]), [])
        item.state = DownloadState.COMPLETED
        self.assertEqual(len(self.controller.add(["url0"])), 1)

    def test_move(self):
        ids = [item.object_id for item in self.add(5)]

        for selection, up, expected in (
            ((3, 4), True, "01342"),
            ((3, 4), True, "03412"),
            ((0, 3), True, "03412"),
            ((1, 2), False, "03412"),
            ((0, 4), False, "30142"),
        ):
            self.controller.move([ids[index] for index in selection], up)
            self.assertEqual(self.get_urls(), expected)

    def test_move_before(self):
        ids = [item.object_id for item in self.add(4)]
        self.controller.move_before([ids[3]], ids[0])
        self.assertEqual(self.get_urls(), "3012")
        self.controller.move_before([ids[3]], ids[0])  # Same position
        self.assertEqual(self.messages, ["list"])


class TestPreviews(ControllerTestCase):
    URLS = ["https://site/1", "https://site/2"]

    def set_requirements(self, has_backend: bool = True):
        self.controller.emit(RequirementsChecked(has_backend, None))
        self.controller.flush()

    def get_requests(self) -> list:
        return [call[0][1] for call in self.loader.request.call_args_list]

    def get_states(self) -> list:
        return [i.preview_state for i in self.controller.downloads.get_items()]

    def test_one_request_for_each_link(self):
        self.set_requirements()
        self.controller.add(self.URLS)
        self.controller.add([*self.URLS, "ytsearch:a"])
        self.assertEqual(self.get_requests(), self.URLS)
        self.assertEqual(
            self.get_states(),
            [PreviewState.LOADING, PreviewState.LOADING, PreviewState.UNAVAILABLE],
        )

    def test_backend_available_later(self):
        self.controller.add(self.URLS)
        self.set_requirements(False)
        self.assertEqual(self.get_requests(), [])
        self.set_requirements()
        self.assertEqual(self.get_requests(), self.URLS)

    def test_result(self):
        self.set_requirements()
        first, second = self.controller.add(self.URLS)
        self.messages.clear()
        preview = Preview(self.URLS[0], "title")
        self.controller.emit(PreviewLoaded(1, first, preview))
        self.controller.emit(PreviewLoaded(2, second, None))
        self.controller.flush()
        self.assertEqual(self.messages, [{first, second}])
        self.assertEqual(
            self.get_states(), [PreviewState.LOADED, PreviewState.UNAVAILABLE]
        )
        self.assertIs(self.controller.downloads.get_item(first).preview, preview)

        # The preview is not affected by the download
        self.controller.start()
        item = self.controller.downloads.get_item(first)
        item.apply(DownloadUpdate(DownloadState.COMPLETED))
        self.controller.emit(QueueFinished(1, 2.0, False))
        self.controller.flush()
        self.assertIs(item.preview, preview)

    def test_order_of_the_previews(self):
        """The next downloads are the first ones."""
        self.set_requirements()
        ids = self.controller.add(f"https://site/{index}" for index in range(4))
        keys = {i.preview_key for i in self.controller.downloads.get_items()}
        self.assertNotIn(None, keys)

        self.controller.start([ids[2]])
        self.loader.prioritize.assert_called_with([ids[2], ids[0], ids[1], ids[3]])
        self.controller.start()
        self.loader.prioritize.assert_called_with(ids)
        self.controller.move_before([ids[3]], ids[0])
        self.loader.prioritize.assert_called_with([ids[3], *ids[:3]])
        self.controller.move([ids[3]], up=False)
        self.loader.prioritize.assert_called_with([ids[0], ids[3], *ids[1:3]])

    def test_obsolete_result(self):
        self.set_requirements()
        (first,) = self.controller.add(self.URLS[:1])
        self.loader.accept.return_value = False
        self.controller.emit(PreviewLoaded(1, first, Preview("a", "old")))
        self.controller.flush()
        self.assertEqual(self.get_states(), [PreviewState.LOADING])

    def test_update_of_the_backend(self):
        """The file of the CLI Backend can't be in use."""
        self.set_requirements()
        self.controller.add(self.URLS)
        self.controller.update_backend()
        self.loader.cancel_all.assert_called_once_with()
        self.assertEqual(self.get_states(), [PreviewState.PENDING] * 2)

        self.controller.emit(UpdateFinished())
        self.controller.flush()
        self.assertEqual(self.get_requests(), self.URLS * 2)

    def test_close(self):
        """The downloads use the files, they must finish first."""
        calls = mock.Mock()
        calls.attach_mock(self.loader.close, "close")
        calls.attach_mock(self.DownloadManager.return_value.join, "join")
        self.add(1)
        self.controller.start()
        self.controller.close()
        self.assertEqual(calls.mock_calls, [mock.call.join(), mock.call.close()])


if __name__ == "__main__":
    unittest.main()
