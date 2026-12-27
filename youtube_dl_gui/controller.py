"""yt-dlg module that connects the backend with the user interface.

This is the only place where the events of the threads move to the GUI thread.
Everything else in this module must be called from the GUI thread.

"""
from __future__ import annotations

from itertools import count
from threading import Lock
from typing import TYPE_CHECKING, Any, Callable, Iterable

import wx

# noinspection PyPep8Naming
from pubsub import pub as Publisher

from .binaries import BinaryError
from .downloadmanager import DownloadManager
from .events import (
    AppUpdateReady,
    Component,
    Event,
    ItemChanged,
    PreviewLoaded,
    QueueFinished,
    RequirementsChecked,
    UpdateFailed,
    UpdateFinished,
    UpdateProgress,
    UpdateSucceeded,
)
from .links import is_url
from .models import (
    DownloadItem,
    DownloadList,
    DownloadState,
    PreviewState,
    StagedUpdate,
)
from .parsers import OptionsParser
from .preview import PreviewLoader, get_reuse_key
from .selfupdate import (
    AppUpdateThread,
    ReleaseChecker,
    get_install_error,
    get_open_error,
    install_update,
    remove_leftovers,
    start_update_helper,
)
from .updatemanager import RequirementsThread, UpdateThread
from .utils import remove_shortcuts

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
        self._release_checker: ReleaseChecker | None = None
        self._app_update_thread: AppUpdateThread | None = None
        # Installed when yt-dlg is closed
        self._app_update: StagedUpdate | None = None
        # Open the new version after installing it
        self._must_restart = False
        self._preview_loader = PreviewLoader(self.emit)
        self._object_ids = count(1)
        # Active items that will be removed when their process ends
        self._removing: set[int] = set()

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

        # The previews are part of the items
        for event in events:
            if isinstance(event, PreviewLoaded) and self._set_preview(event):
                object_ids.add(event.object_id)

        if object_ids:
            Publisher.sendMessage(ITEMS_TOPIC, object_ids=object_ids)

        self._remove_cancelled()

        for index, event in enumerate(events):
            if isinstance(event, (ItemChanged, PreviewLoaded)) or (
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

            # Items queued when the manager was already finishing
            if self._start_manager():
                return
        elif isinstance(event, UpdateFinished):
            if self._update_thread is not None:
                self._update_thread.join()
                self._update_thread = None

            self._request_previews()
        elif isinstance(event, RequirementsChecked):
            self.requirements = event
            self._request_previews()
        elif isinstance(event, UpdateSucceeded):
            self.check_requirements()
        elif isinstance(event, AppUpdateReady):
            self._app_update_thread = None
            self._app_update = event.update
        elif isinstance(event, UpdateFailed) and event.component is Component.APP:
            self._app_update_thread = None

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

    def add(self, urls: Iterable[str]) -> list[int]:
        """Add the urls to the list and load their previews.

        Returns:
            Identifiers of the new items. The urls that are already waiting, or
            that were downloaded with the same options, are ignored.

        """
        options = self.opt_manager.options
        added = []

        for url in urls:
            item = DownloadItem(
                url, self._options_parser.parse(options), next(self._object_ids)
            )

            if any(
                other.url == url
                and (
                    not other.state.is_finished
                    or other.default_options == item.default_options
                )
                for other in self.downloads.get_items()
            ):
                continue

            item.state = DownloadState.READY
            item.path = remove_shortcuts(options["save_path"])
            self.downloads.insert(item)
            added.append(item.object_id)

        if added:
            self._request_previews()
            Publisher.sendMessage(LIST_TOPIC)

        return added

    def update_options(self, item: DownloadItem) -> None:
        """Use the current options, the user can change them after adding the item.

        The options only for this item, e.g. to clip the video, are kept.

        """
        old, options = item.default_options, self.opt_manager.options

        if item.options[: len(old)] != old:
            # It's not possible to know what was changed
            return

        item.default_options = self._options_parser.parse(options)
        item.options = [*item.default_options, *item.options[len(old) :]]
        item.path = remove_shortcuts(options["save_path"])
        item.reuse_key = get_reuse_key(options)

    def start(
        self, object_ids: Iterable[int] | None = None, install_ffmpeg: bool = False
    ) -> bool:
        """Download the given items, or all the ready ones.

        The finished and paused items are only downloaded if they are given.

        Returns:
            True if the queue is running.

        """
        if not self.can_download:
            return False

        selection = None if object_ids is None else set(object_ids)
        changed = set()

        for item in self.downloads.get_items():
            if selection is not None and item.object_id not in selection:
                continue

            if item.state.is_finished and selection is not None:
                item.reset()
                self.update_options(item)
                # Whatever happened, load everything again
                item.reuse_key = None
                changed.add(item.object_id)
            elif item.state is DownloadState.READY or (
                item.state is DownloadState.PAUSED and selection is not None
            ):
                self.update_options(item)
                item.state = DownloadState.QUEUED
                changed.add(item.object_id)

        if changed:
            self._sort_previews()
            self._items_changed(changed)

        return self._start_manager(install_ffmpeg)

    def _start_manager(self, install_ffmpeg: bool = False) -> bool:
        """Start the queued downloads."""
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
        if self._manager is None:
            return

        self._manager.stop_downloads()
        waiting = [
            item.object_id
            for item in self.downloads.get_items()
            if self.downloads.change_state(
                item.object_id, DownloadState.READY, DownloadState.QUEUED
            )
        ]

        if waiting:
            self._items_changed(waiting)

    def cancel(self, object_ids: Iterable[int]) -> None:
        """Cancel the items that are not finished."""
        for object_id in object_ids:
            if not self.downloads.change_state(
                object_id,
                DownloadState.CANCELLED,
                DownloadState.READY,
                DownloadState.QUEUED,
                DownloadState.PAUSED,
            ):
                if self._manager is not None:
                    self._manager.cancel(object_id)

        self._items_changed(object_ids)

    def pause(self, object_ids: Iterable[int]) -> None:
        """Exclude the items from the queue. The active ones can't be paused."""
        for object_id in object_ids:
            self.downloads.change_state(
                object_id,
                DownloadState.PAUSED,
                DownloadState.READY,
                DownloadState.QUEUED,
            )

        self._items_changed(object_ids)

    def resume(self, object_ids: Iterable[int]) -> None:
        self._start_items(object_ids, lambda state: state is DownloadState.PAUSED)

    def retry(self, object_ids: Iterable[int]) -> None:
        """Download the finished items again."""
        self._start_items(object_ids, lambda state: state.is_finished)

    def _start_items(
        self, object_ids: Iterable[int], condition: Callable[[DownloadState], bool]
    ) -> None:
        items = map(self.downloads.get_item, object_ids)
        self.start([i.object_id for i in items if i is not None and condition(i.state)])

    def remove(self, object_ids: Iterable[int]) -> None:
        """Remove the items. The active ones are cancelled first."""
        for object_id in list(object_ids):
            item = self.downloads.get_item(object_id)

            if item is None:
                continue

            if self.downloads.remove(object_id):
                self._preview_loader.cancel(object_id)
                self._preview_loader.delete_files(item.preview)
                self._removing.discard(object_id)
            else:
                self._removing.add(object_id)

                if self._manager is not None:
                    self._manager.cancel(object_id)

        Publisher.sendMessage(LIST_TOPIC)

    def _remove_cancelled(self) -> None:
        """Remove the items that were active when the user removed them."""
        items = [self.downloads.get_item(object_id) for object_id in self._removing]
        finished = [
            item.object_id
            for item in items
            if item is not None and not item.state.is_active
        ]

        if finished:
            self.remove(finished)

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

        self._sort_previews()

        Publisher.sendMessage(LIST_TOPIC)

    def move_before(self, object_ids: Iterable[int], target: int | None) -> None:
        """Move the items before the target, or to the end if it's None."""
        if self.downloads.move_before(object_ids, target):
            self._sort_previews()
            Publisher.sendMessage(LIST_TOPIC)

    # Previews

    def _request_previews(self) -> None:
        """Load the missing previews, if there is a CLI Backend."""
        if (
            self.requirements is None
            or not self.requirements.has_backend
            or self.is_updating
        ):
            return

        for item in self.downloads.get_items():
            if item.preview_state is not PreviewState.PENDING:
                continue

            if is_url(item.url):
                item.preview_state = PreviewState.LOADING
                item.preview_key = get_reuse_key(self.opt_manager.options)
                self._preview_loader.request(
                    item.object_id, item.url, self.opt_manager.options
                )
            else:
                item.preview_state = PreviewState.UNAVAILABLE

    def _sort_previews(self) -> None:
        """Load first the previews of the next downloads."""
        items = self.downloads.get_items()
        items.sort(key=lambda item: item.state is not DownloadState.QUEUED)
        self._preview_loader.prioritize([item.object_id for item in items])

    def _set_preview(self, event: PreviewLoaded) -> bool:
        """Return True if the item has changed."""
        if not self._preview_loader.accept(event):
            return False

        item = self.downloads.get_item(event.object_id)

        if item is None:
            return False

        item.preview = event.preview
        item.preview_state = (
            PreviewState.UNAVAILABLE if event.preview is None else PreviewState.LOADED
        )
        return True

    # Third party binaries

    def check_requirements(self) -> None:
        """Look for the binaries, the result is a RequirementsChecked event."""
        RequirementsThread(self.opt_manager.options, self.emit)

    def update_backend(self, name: str = "") -> bool:
        """Update a CLI Backend, the selected one by default.

        Returns:
            False if it's not possible now.

        """
        return self._update(cli_backend=name)

    def install_ffmpeg(self) -> bool:
        """Install or update FFmpeg. Returns False if it's not possible now."""
        return self._update(update_backend=False, reinstall_ffmpeg=True)

    def install_deno(self) -> bool:
        """Install or update Deno. Returns False if it's not possible now."""
        return self._update(update_backend=False, install_deno=True)

    def _update(self, **kwargs: Any) -> bool:
        if self.is_running or self.is_updating:
            return False

        # Windows can't replace the CLI Backend while it's running
        self._preview_loader.cancel_all()

        for item in self.downloads.get_items():
            # They will be requested again after the update
            if item.preview_state is PreviewState.LOADING:
                item.preview_state = PreviewState.PENDING

        self._update_thread = UpdateThread(self.opt_manager, self.emit, **kwargs)
        return True

    # yt-dlg

    def check_releases(self) -> None:
        """Start or stop looking for new versions, it depends on the options.

        The result is a ReleaseFound event, only if there is a new version.

        """
        if self._release_checker is None and self.can_update_app:
            remove_leftovers()

        if not self.opt_manager.options["check_releases"]:
            if self._release_checker is not None:
                self._release_checker.cancel()
                self._release_checker = None
        elif self._release_checker is None:
            self._release_checker = ReleaseChecker(self.opt_manager.options, self.emit)

    @property
    def can_update_app(self) -> bool:
        """False if the new version is being downloaded or it's ready."""
        return self._app_update_thread is None and self._app_update is None

    def update_app(self) -> None:
        """Download the new version, the videos can be downloaded at the same time."""
        if self.can_update_app:
            self._app_update_thread = AppUpdateThread(self.emit)

    @property
    def is_app_update_ready(self) -> bool:
        """True if there is a new version to install when yt-dlg is closed."""
        return self._app_update is not None

    def request_restart(self) -> None:
        """Open the new version after closing yt-dlg, see finish_app_update()."""
        self._must_restart = self.is_app_update_ready

    def finish_app_update(self) -> str:
        """Install the new version if it's ready, and open it if the user wants.

        Call it after close(), when nothing else has to be imported.

        Returns:
            Message for the user if yt-dlg can't be opened again, or an empty string.

        """
        update, must_restart = self._app_update, self._must_restart
        self._must_restart = False

        if update is None or not must_restart:
            self.install_app_update()
            return ""

        try:
            start_update_helper(update, self.opt_manager.options["locale_name"])
        except OSError as error:
            self._log(f"Failed to restart yt-dlg: {error}")
        else:
            # It belongs to the other process
            self._app_update = None
            return ""

        install_error = self.install_app_update()

        if install_error is None:
            return get_open_error(update).message

        return get_install_error(update, install_error).message

    def install_app_update(self) -> Exception | None:
        """Replace yt-dlg if there is a new version ready. Return the error."""
        update, self._app_update = self._app_update, None

        if update is None:
            return None

        try:
            install_update(update)
        except (BinaryError, OSError) as error:
            # There is no window to show it, yt-dlg will notify the version again
            self._log(f"Failed to install yt-dlg: {error}")
            return error

        return None

    def _log(self, message: str) -> None:
        if self.log_manager is not None:
            self.log_manager.log(message)

    def close(self) -> None:
        """Stop all the threads."""
        with self._events_lock:
            self._closed = True

        if self._release_checker is not None:
            self._release_checker.cancel()

        if self._app_update_thread is not None:
            self._app_update_thread.cancel()
            # Only to delete the incomplete file, it's not important
            self._app_update_thread.join(1)

        self._preview_loader.cancel_all()

        if self._manager is not None:
            self._manager.stop_downloads()
            self._manager.join()

        # The downloads use the files of the previews
        self._preview_loader.close()

        if self._update_thread is not None:
            self._update_thread.cancel()
            self._update_thread.join()

        for topic in (LIST_TOPIC, ITEMS_TOPIC, EVENT_TOPIC):
            Publisher.unsubAll(topic)
