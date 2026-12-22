#!/usr/bin/env python

"""Contains test cases for the downloadmanager.py module."""


import sys
import unittest
from pathlib import Path
from threading import RLock, Thread
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui.downloadmanager import (
    DownloadItem,
    DownloadList,
    DownloadManager,
    Worker,
    synchronized,
)


class TestDownloadManager(unittest.TestCase):
    @mock.patch("youtube_dl_gui.downloadmanager.DownloadManager", autospec=True)
    def test_init_check_sig(self, mock_dwlmng):
        dwn_manager = mock_dwlmng(parent=None, download_list=[], opt_manager=None)
        dwn_manager._running = True
        self.assertIsInstance(dwn_manager, DownloadManager)
        self.assertTrue(dwn_manager._running)

    @mock.patch("youtube_dl_gui.downloadmanager.Worker")
    @mock.patch("youtube_dl_gui.mainframe.MainFrame")
    @mock.patch("youtube_dl_gui.optionsmanager.OptionsManager")
    def test_downloadmanager(self, mock_opt_manager, mock_mainframe, mock_worker):
        config_path = "/home/user/.config"
        dwl_list = DownloadList(
            [
                DownloadItem("url1", ["-v", "-F"]),
                DownloadItem("url2", ["-v", "-F"]),
                DownloadItem("url3", ["-v", "-F"]),
            ]
        )
        opt_manager = mock_opt_manager(config_path)
        opt_manager.options = {
            "youtubedl_path": config_path,
            "workers_number": 3,
            "disable_update": True,
        }
        parent = mock_mainframe(opt_manager)
        mock_worker.available.return_value = True
        # End thread for this test like daemon
        # TODO: Finished join the thread
        dwn_manager = DownloadManager(parent, dwl_list, opt_manager, daemon=True)

        self.assertTrue(dwn_manager._running)
        self.assertEqual(dwn_manager.name, "DownloadManager")
        self.assertEqual(len(dwn_manager._workers), 3)
        dwn_manager.stop_downloads()
        self.assertFalse(dwn_manager._running)
        self.assertTrue(dwn_manager._jobs_done())

    @mock.patch("youtube_dl_gui.downloadmanager.Worker")
    def test_item_is_active_before_download(self, mock_worker):
        """A worker that fails immediately must have the last word."""
        dwl_list = DownloadList([DownloadItem("url", [])])
        stages = []

        def download(url, options, object_id):
            stages.append(dwl_list.get_item(object_id).stage)
            dwl_list.change_stage(object_id, "Error")

        mock_worker.return_value.available.return_value = True
        mock_worker.return_value.download.side_effect = download
        mock_worker.return_value.successful = 0
        opt_manager = mock.Mock(
            options={
                "youtubedl_path": ".",
                "workers_number": 1,
                "disable_update": True,
            }
        )
        manager = DownloadManager(mock.Mock(), dwl_list, opt_manager, daemon=True)
        manager.join(10)

        self.assertFalse(manager.is_alive())
        self.assertEqual(stages, ["Active"])
        self.assertEqual(dwl_list.get_items()[0].stage, "Error")

    def test_worker_missing_binary(self):
        """The item gets the error when the CLI Backend does not exist."""
        item = DownloadItem("url", [])
        worker = Worker(mock.Mock(), str(PATH / "missing" / "yt-dlp"), worker=1)
        reported = []

        with mock.patch.object(
            worker,
            "_talk_to_gui",
            side_effect=lambda _signal, data: reported.append(data),
        ):
            worker.download(item.url, item.options, item.object_id)
            while not worker.available():
                worker.join(0.05)
            worker.close()
            worker.join(10)

        for data in reported:
            item.update_stats(data)

        self.assertEqual(worker.successful, 0)
        self.assertEqual(item.stage, "Error")
        self.assertIn("Failed to start CLI Backend", item.error_message)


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
