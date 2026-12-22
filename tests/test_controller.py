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
from youtube_dl_gui.controller import QueueController
from youtube_dl_gui.events import (
    Component,
    ItemChanged,
    QueueFinished,
    RequirementsChecked,
    UpdateFinished,
    UpdateProgress,
)
from youtube_dl_gui.models import DownloadState
from youtube_dl_gui.optionsmanager import OptionsManager


class ControllerTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.options = OptionsManager(temp_dir.name)

        for name in ("wx", "DownloadManager", "UpdateThread", "RequirementsThread"):
            patcher = mock.patch.object(module, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

        self.controller = QueueController(self.options)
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
        self.assertEqual(self.controller.add(["a", "b", "a"]), 2)
        self.assertEqual(self.controller.add(["b"]), 0)
        self.assertEqual(self.messages, ["list"])

        item = self.controller.downloads.get_items()[0]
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
        event = QueueFinished(1, 2.0, False)
        self.controller.emit(event)
        self.controller.flush()
        self.assertFalse(self.controller.is_running)
        self.assertEqual(self.messages, [event])

    def test_item_added_while_finishing(self):
        self.add(1)
        self.controller.start()
        self.controller.emit(QueueFinished(1, 2.0, False))
        self.controller.flush()

        self.assertTrue(self.controller.is_running)
        self.assertEqual(self.DownloadManager.call_count, 2)
        self.assertEqual(self.messages, [])

    def test_stopped_queue_does_not_start_again(self):
        self.add(1)
        self.controller.start()
        self.controller.stop()
        self.DownloadManager.return_value.stop_downloads.assert_called_once()
        self.controller.emit(QueueFinished(0, 2.0, True))
        self.controller.flush()
        self.assertFalse(self.controller.is_running)

    def test_finish_when_it_is_not_possible_to_start(self):
        """The user interface always knows that the queue is not running."""
        self.add(1)
        self.controller.start()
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
        self.controller.remove([item.object_id for item in items[1:]])
        self.assertEqual(self.get_urls(), "1")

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


if __name__ == "__main__":
    unittest.main()
