"""yt-dlg module for managing the download process.

This module does not depend on wx. The threads change the items of the
DownloadList and emit the events of the events module.

Note:
    It's not the actual module that downloads the urls
    thats the job of the 'downloaders' module.

"""
from __future__ import annotations

import time
from threading import Lock, Thread
from typing import TYPE_CHECKING

from .downloaders import YoutubeDLDownloader
from .events import EventSink, ItemChanged, QueueFinished, QueueStopping, ignore_event
from .ffmpegmanager import find_ffmpeg
from .jsruntime import add_js_runtime, get_js_runtime_options
from .models import (
    DownloadItem,
    DownloadList,
    DownloadResult,
    DownloadState,
    DownloadUpdate,
)
from .preview import get_info_options, is_worth_waiting
from .updatemanager import UpdateThread
from .utils import get_backend_path

if TYPE_CHECKING:
    from .logmanager import LogManager
    from .optionsmanager import OptionsManager


class DownloadManager(Thread):
    """Downloads the queued items until there are no more of them.

    Attributes:
        WAIT_TIME (float): Time in seconds to sleep.

        PREVIEW_TIMEOUT (float): Seconds that an item waits for its preview
            before looking for the video again.

    Args:
        download_list (DownloadList): List that contains items to download.

        opt_manager (optionsmanager.OptionsManager): Object responsible for
            managing the yt-dlg options.

        log_manager (logmanager.LogManager): Object responsible for writing
            errors to the log.

        emit (EventSink): Receiver of the events. It's called from
            several threads.

        daemon (bool): If Thread is daemonic

        install_ffmpeg (bool): If True download FFmpeg if it's missing

    """

    WAIT_TIME = 0.1
    PREVIEW_TIMEOUT = 30.0

    def __init__(
        self,
        download_list: DownloadList,
        opt_manager: OptionsManager,
        log_manager: LogManager | None = None,
        emit: EventSink = ignore_event,
        daemon: bool = False,
        install_ffmpeg: bool = False,
    ):
        super().__init__(name="DownloadManager", daemon=daemon)
        self.opt_manager = opt_manager
        self.download_list = download_list
        self._emit = emit

        self._running = True
        self._update_thread: UpdateThread | None = None
        self._install_ffmpeg: bool = install_ffmpeg
        # Item that waits for its preview
        self._waiting_id: int | None = None
        self._waiting_since = 0.0
        # Don't cancel an item while it's being assigned to a worker
        self._assign_lock = Lock()

        backend_path = str(get_backend_path(opt_manager.options))
        self._workers = [
            Worker(download_list, backend_path, log_manager, emit, worker)
            for worker in range(1, int(opt_manager.options["workers_number"]) + 1)
        ]

        self.start()

    def run(self) -> None:
        start_time = time.monotonic()

        try:
            start_time = self._download_items()
        finally:
            # Whatever happens, the workers must not keep yt-dlg running
            for worker in self._workers:
                worker.close()

            for worker in self._workers:
                worker.join()

        self._emit(
            QueueFinished(
                successful=sum(worker.successful for worker in self._workers),
                elapsed=time.monotonic() - start_time,
                stopped=not self._running,
            )
        )

    def _download_items(self) -> float:
        """Download all the items. Return when the first one was started."""
        if not self.opt_manager.options["disable_update"]:
            self._check_binaries()

        ffmpeg = find_ffmpeg(self.opt_manager.options.get("ffmpeg_path", ""))
        js_options = get_js_runtime_options(get_backend_path(self.opt_manager.options))
        start_time = time.monotonic()

        # TODO: Use threading.Condition
        while self._running:
            if not self._start_next(ffmpeg, js_options) and self._jobs_done():
                break

            time.sleep(self.WAIT_TIME)

        return start_time

    def _start_next(self, ffmpeg, js_options: list[str]) -> bool:
        """Download the next item if there is a free worker.

        Returns:
            True if there are queued items.

        """
        with self._assign_lock:
            item = self.download_list.fetch_next()

            if item is None:
                return False

            if self._must_wait(item):
                return True

            worker = next(
                (worker for worker in self._workers if worker.available()), None
            )

            if worker is not None and self._reserve(item):
                self._emit(ItemChanged(item.object_id))
                options = add_js_runtime(item.options, js_options)

                if ffmpeg is not None:
                    options = ffmpeg.add_to_options(options)

                worker.download(item, options, get_info_options(item))

        return True

    def _reserve(self, item: DownloadItem) -> bool:
        """Return False if the user has just paused or removed the item."""
        try:
            return self.download_list.change_state(
                item.object_id, DownloadState.PREPARING, DownloadState.QUEUED
            )
        except KeyError:
            return False

    def _must_wait(self, item: DownloadItem) -> bool:
        """Return True if the next item must wait for its preview.

        The rest of the items also wait, in order to respect the sequence.
        """
        if not is_worth_waiting(item):
            return False

        if self._waiting_id != item.object_id:
            self._waiting_id = item.object_id
            self._waiting_since = time.monotonic()

        return time.monotonic() - self._waiting_since < self.PREVIEW_TIMEOUT

    def cancel(self, object_id: int) -> None:
        """Stop the download of an active item."""
        with self._assign_lock:
            for worker in self._workers:
                worker.cancel(object_id)

    def stop_downloads(self) -> None:
        """Stop all the active downloads. The rest of them are still queued."""
        self._emit(QueueStopping())
        self._running = False

        if self._update_thread is not None:
            self._update_thread.cancel()

    def _check_binaries(self) -> None:
        """Download the CLI Backend and FFmpeg if they don't exist."""
        backend_missing = not get_backend_path(self.opt_manager.options).is_file()
        ffmpeg_missing = (
            self._install_ffmpeg
            and find_ffmpeg(self.opt_manager.options.get("ffmpeg_path", "")) is None
        )

        if backend_missing or ffmpeg_missing:
            self._update_thread = UpdateThread(
                self.opt_manager,
                self._emit,
                quiet=True,
                update_backend=backend_missing,
                install_ffmpeg=self._install_ffmpeg,
            )

            if not self._running:
                # stop_downloads() was called before creating the thread
                self._update_thread.cancel()

            self._update_thread.join()

    def _jobs_done(self) -> bool:
        """Returns True if the workers have finished their jobs else False."""
        return all(worker.available() for worker in self._workers)

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}({self.download_list})>"


class Worker(Thread):
    """Simple worker which downloads the given item using a downloader
    from the downloaders.py module.

    Attributes:
        WAIT_TIME (float): Time in seconds to sleep.

    Args:
        download_list (DownloadList): Check DownloadManager description.

        backend_path (str): Absolute path to the CLI Backend binary.

        log_manager (logmanager.LogManager): Check DownloadManager
            description.

        emit (EventSink): Check DownloadManager description.

        worker (int): Worker thread number

    """

    WAIT_TIME = 0.1

    def __init__(
        self,
        download_list: DownloadList,
        backend_path: str,
        log_manager: LogManager | None = None,
        emit: EventSink = ignore_event,
        worker: int = 1,
    ):
        super().__init__(name=f"Worker_{worker}")
        self.download_list = download_list
        self.log_manager = log_manager
        self._emit = emit

        self._downloader = YoutubeDLDownloader(
            backend_path, self._data_hook, self._log_data
        )
        self._successful = 0
        self._running = True

        # Protects the job, in order to never stop the next one
        self._lock = Lock()
        self._job: tuple[DownloadItem, list[str], list[str]] | None = None
        # The user has cancelled the current job
        self._cancelled = False
        # There is other way to download the item if this one fails
        self._has_fallback = False

        self.start()

    def run(self) -> None:
        # TODO: Use threading.Condition
        while self._running or self._job is not None:
            if self._job is None:
                time.sleep(self.WAIT_TIME)
                continue

            try:
                ret_code = self._run_job(*self._job)
            except Exception as error:  # The item must not be active forever
                self._log_data(repr(error))
                self._data_hook(
                    DownloadUpdate(
                        state=DownloadState.FAILED, error_message=repr(error)
                    )
                )
            else:
                if ret_code in (
                    YoutubeDLDownloader.OK,
                    YoutubeDLDownloader.ALREADY,
                    YoutubeDLDownloader.WARNING,
                ):
                    self._successful += 1

            with self._lock:
                self._job = None
                self._cancelled = False
                self._downloader.reset_stop()

        self._downloader.close()

    def _run_job(
        self, item: DownloadItem, options: list[str], info_options: list[str]
    ) -> int:
        """Download the item, first with the information of the preview."""
        if info_options:
            self._has_fallback = True

            try:
                ret_code = self._downloader.download("", [*options, *info_options])
            finally:
                self._has_fallback = False

            if ret_code != YoutubeDLDownloader.ERROR:
                return ret_code

            with self._lock:
                if self._cancelled:
                    # The process failed before the user could stop it
                    self._downloader.stop()

            self._log_data(f"The preview is not valid any more, loading {item.url}")

        return self._downloader.download(item.url, options)

    def download(
        self,
        item: DownloadItem,
        options: list[str],
        info_options: list[str] | None = None,
    ) -> None:
        """Download the item. The worker must be available.

        Args:
            info_options: Options that replace the url. If the download
                fails it starts again with the url.

        """
        with self._lock:
            self._job = (item, options, info_options or [])

    def cancel(self, object_id: int) -> None:
        """Stop the download if the worker is working on the given item."""
        with self._lock:
            if self._job is not None and self._job[0].object_id == object_id:
                self._cancelled = True
                self._downloader.stop()

    def close(self) -> None:
        """Kill the worker after stopping the download process."""
        self._running = False

        with self._lock:
            if self._job is not None:
                self._cancelled = True
                self._downloader.stop()

    def available(self) -> bool:
        """Return True if the worker has no job else False."""
        return self._job is None

    @property
    def successful(self) -> int:
        """Return the number of successful downloads for current worker."""
        return self._successful

    def _log_data(self, data: str) -> None:
        """Write the output of the CLI Backend to the log file."""
        if self.log_manager is not None:
            self.log_manager.log(data)

    def _data_hook(self, update: DownloadUpdate) -> None:
        """Update the current item with the data of the downloader."""
        if self._has_fallback and update.state is DownloadState.FAILED:
            if update.result is DownloadResult.NONE:
                return

        if self._job is not None and update != DownloadUpdate():
            object_id = self._job[0].object_id

            if self.download_list.apply(object_id, update):
                self._emit(ItemChanged(object_id))

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}({self.name})>"
