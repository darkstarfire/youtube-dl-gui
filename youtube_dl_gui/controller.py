"""yt-dlg module that connects the backend with the user interface.

This is the only place where the events of the threads move to the GUI thread.
Everything else in this module must be called from the GUI thread.

"""
from __future__ import annotations

from threading import Lock
from typing import TYPE_CHECKING, Any, Iterable

import wx

# noinspection PyPep8Naming
from pubsub import pub as Publisher

from .downloadmanager import DownloadManager
from .events import (
    Event,
    ItemChanged,
    PreviewLoaded,
    QueueFinished,
    RequirementsChecked,
    UpdateFinished,
    UpdateProgress,
    UpdateSucceeded,
)
from .models import DownloadItem, DownloadList, DownloadState
from .parsers import OptionsParser
from .preview import PreviewLoader
from .updatemanager import RequirementsThread, UpdateThread

if TYPE_CHECKING:
    from .logmanager import LogManager
    from .optionsmanager import OptionsManager

# Items added, removed or moved. No arguments.
LIST_TOPIC = "queue_list"
# Items with changes, argument: object_ids (set)
ITEMS_TOPIC = "queue_items"
# Rest of the events, argument: event (events.Event)
EVENT_TOPIC = "backend_event"


class QueueController:
    """Actions of the user interface over the download queue.

    Attributes:
        FLUSH_INTERVAL: Milliseconds between two updates of the user
            interface, no matter how many events the threads emit.

        requirements: Last result of check_requirements() or None.

    """

    FLUSH_INTERVAL = 150

    def __init__(
        self, opt_manager: OptionsManager, log_manager: LogManager | None = None
    ):
        self.opt_manager = opt_manager
        self.log_manager = log_manager
        self.downloads = DownloadList()
        self.requirements: RequirementsChecked | None = None

        self._options_parser = OptionsParser()
        self._manager: DownloadManager | None = None
        self._update_thread: UpdateThread | None = None
        self._preview_loader = PreviewLoader(self.emit)

        self._events: list[Event] = []
        self._events_lock = Lock()
        self._flush_scheduled = False
        self._closed = False

    # Events

    def emit(self, event: Event) -> None:
        """EventSink for the backend. It can be called from any thread."""
        with self._events_lock:
            if self._closed:
                return

            self._events.append(event)

            if self._flush_scheduled:
                return

            self._flush_scheduled = True

        wx.CallAfter(wx.CallLater, self.FLUSH_INTERVAL, self.flush)

    def flush(self) -> None:
        """Publish the pending events."""
        with self._events_lock:
            events, self._events = self._events, []
            self._flush_scheduled = False

            if self._closed:
                return

        object_ids = {
            event.object_id for event in events if isinstance(event, ItemChanged)
        }

        if object_ids:
            Publisher.sendMessage(ITEMS_TOPIC, object_ids=object_ids)

        for index, event in enumerate(events):
            if isinstance(event, ItemChanged) or (
                # Only the last progress is useful
                isinstance(event, UpdateProgress)
                and any(
                    isinstance(other, UpdateProgress) for other in events[index + 1 :]
                )
            ):
                continue

            self._handle_event(event)

    def _handle_event(self, event: Event) -> None:
        if isinstance(event, QueueFinished):
            if self._manager is not None:
                self._manager.join()
                self._manager = None

            # Items added when the manager was already finishing
            if not event.stopped and self.start():
                return
        elif isinstance(event, UpdateFinished):
            if self._update_thread is not None:
                self._update_thread.join()
                self._update_thread = None
        elif isinstance(event, RequirementsChecked):
            self.requirements = event
        elif isinstance(event, UpdateSucceeded):
            self.check_requirements()
        elif isinstance(event, PreviewLoaded):
            if not self._preview_loader.accept(event):
                return

        Publisher.sendMessage(EVENT_TOPIC, event=event)

    def _items_changed(self, object_ids: Iterable[int]) -> None:
        Publisher.sendMessage(ITEMS_TOPIC, object_ids=set(object_ids))

    # Queue

    @property
    def is_running(self) -> bool:
        return self._manager is not None

    @property
    def is_updating(self) -> bool:
        return self._update_thread is not None

    @property
    def can_download(self) -> bool:
        """False if there is no CLI Backend or if it's being replaced."""
        return not self.is_updating and (
            self.requirements is None or self.requirements.has_backend
        )

    def add(self, urls: Iterable[str]) -> int:
        """Add the urls with the current options.

        Returns:
            Number of new items, the ones that are already in the queue are ignored.

        """
        added = 0

        for url in urls:
            # Every item has its own list, see the clip option
            item = DownloadItem(
                url, self._options_parser.parse(self.opt_manager.options)
            )
            item.path = self.opt_manager.options["save_path"]

            if not self.downloads.has_item(item.object_id):
                self.downloads.insert(item)
                added += 1

        if added:
            Publisher.sendMessage(LIST_TOPIC)

        return added

    def start(self, install_ffmpeg: bool = False) -> bool:
        """Start the queued downloads.

        Returns:
            True if the queue is running.

        """
        if self.is_running:
            return True

        if not self.can_download or self.downloads.fetch_next() is None:
            return False

        self._manager = DownloadManager(
            self.downloads,
            self.opt_manager,
            self.log_manager,
            self.emit,
            install_ffmpeg=install_ffmpeg,
        )
        return True

    def stop(self) -> None:
        """Stop the active downloads and don't start the queued ones."""
        if self._manager is not None:
            self._manager.stop_downloads()

    def cancel(self, object_ids: Iterable[int]) -> None:
        """Cancel the active, queued and paused items."""
        for object_id in object_ids:
            if not self.downloads.change_state(
                object_id,
                DownloadState.CANCELLED,
                DownloadState.QUEUED,
                DownloadState.PAUSED,
            ):
                if self._manager is not None:
                    self._manager.cancel(object_id)

        self._items_changed(object_ids)

    def pause(self, object_ids: Iterable[int]) -> None:
        """Pause the queued items. The active ones can't be paused."""
        for object_id in object_ids:
            self.downloads.change_state(
                object_id, DownloadState.PAUSED, DownloadState.QUEUED
            )

        self._items_changed(object_ids)

    def resume(self, object_ids: Iterable[int]) -> None:
        for object_id in object_ids:
            self.downloads.change_state(
                object_id, DownloadState.QUEUED, DownloadState.PAUSED
            )

        self._items_changed(object_ids)
        self.start()

    def retry(self, object_ids: Iterable[int]) -> None:
        """Download the finished items again."""
        for object_id in object_ids:
            item = self.downloads.get_item(object_id)

            if item is not None and item.state.is_finished:
                item.reset()

        self._items_changed(object_ids)
        self.start()

    def remove(self, object_ids: Iterable[int]) -> None:
        """Remove the items that are not active."""
        for object_id in object_ids:
            self.downloads.remove(object_id)

        Publisher.sendMessage(LIST_TOPIC)

    def remove_completed(self) -> None:
        self.remove(
            item.object_id
            for item in self.downloads.get_items()
            if item.state is DownloadState.COMPLETED
        )

    def move(self, object_ids: Iterable[int], up: bool) -> None:
        """Move the items one position, keeping the order between them."""
        moving = set(object_ids)
        items = [item.object_id for item in self.downloads.get_items()]
        move = self.downloads.move_up if up else self.downloads.move_down
        blocked = True

        for object_id in items if up else reversed(items):
            if object_id not in moving:
                blocked = False
            elif not blocked:
                move(object_id)

        Publisher.sendMessage(LIST_TOPIC)

    # Preview of the links

    def request_preview(self, url: str) -> bool:
        """Load the preview of the url, the result is a PreviewLoaded event.

        The previous request is cancelled.

        Returns:
            False if it's not possible now.

        """
        self.cancel_preview()

        if (
            self.requirements is None
            or not self.requirements.has_backend
            or self.is_updating
        ):
            return False

        self._preview_loader.request(url, self.opt_manager.options)
        return True

    def cancel_preview(self) -> None:
        """There will be no event for the current request."""
        self._preview_loader.cancel()

    # Third party binaries

    def check_requirements(self) -> None:
        """Look for the binaries, the result is a RequirementsChecked event."""
        RequirementsThread(self.opt_manager.options, self.emit)

    def update_backend(self) -> bool:
        """Update the CLI Backend. Returns False if it's not possible now."""
        return self._update()

    def install_ffmpeg(self) -> bool:
        """Install or update FFmpeg. Returns False if it's not possible now."""
        return self._update(update_backend=False, reinstall_ffmpeg=True)

    def _update(self, **kwargs: Any) -> bool:
        if self.is_running or self.is_updating:
            return False

        # Windows can't replace the CLI Backend while it's running
        self._preview_loader.cancel(force=True)
        self._update_thread = UpdateThread(self.opt_manager, self.emit, **kwargs)
        return True

    def close(self) -> None:
        """Stop all the threads."""
        with self._events_lock:
            self._closed = True

        self._preview_loader.close()

        if self._manager is not None:
            self._manager.stop_downloads()
            self._manager.join()

        if self._update_thread is not None:
            self._update_thread.cancel()
            self._update_thread.join()

        for topic in (LIST_TOPIC, ITEMS_TOPIC, EVENT_TOPIC):
            Publisher.unsubAll(topic)
