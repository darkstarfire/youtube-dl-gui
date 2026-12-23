"""yt-dlg module with the state of the downloads.

This module does not depend on wx and does not have any text for the user.

"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Iterable

_SYNC_LOCK = RLock()


def synchronized(lock: RLock) -> Callable[..., Any]:
    """Decorator that adds thread synchronization to a function"""

    def _decorator(func: Callable) -> Callable[..., Any]:
        @wraps(func)
        def _wrapper(*args, **kwargs) -> Any:
            with lock:
                return func(*args, **kwargs)

        return _wrapper

    return _decorator


class DownloadState(Enum):
    """State of a download.

    The READY items are only in the list. The QUEUED ones will be downloaded.

    """

    READY = "ready"
    QUEUED = "queued"
    PREPARING = "preparing"
    DOWNLOADING = "downloading"
    PROCESSING = "processing"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_active(self) -> bool:
        """True if there is a process working on the download."""
        return self in _ACTIVE_STATES

    @property
    def is_finished(self) -> bool:
        """True if the download needs a reset in order to start again."""
        return self in _FINISHED_STATES


_ACTIVE_STATES = frozenset(
    (DownloadState.PREPARING, DownloadState.DOWNLOADING, DownloadState.PROCESSING)
)
_FINISHED_STATES = frozenset(
    (DownloadState.COMPLETED, DownloadState.FAILED, DownloadState.CANCELLED)
)


class DownloadResult(Enum):
    """Details about how the download finished."""

    NONE = "none"
    WARNING = "warning"
    ALREADY_DOWNLOADED = "already_downloaded"
    FILESIZE_ABORT = "filesize_abort"


class PreviewState(Enum):
    """State of the preview of a download, it does not depend on DownloadState."""

    PENDING = "pending"
    LOADING = "loading"
    LOADED = "loaded"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class VideoInfo:
    """Information of the CLI Backend that is useful to start the download.

    Attributes:
        path: Temporary JSON file.

        key: Options used to get the information, see preview.get_reuse_key().

        created: Value of time.monotonic(), the links of the files expire.

    """

    path: Path
    key: tuple[str, ...]
    created: float


@dataclass(frozen=True)
class Preview:
    """Information of a link before downloading it.

    Attributes:
        duration: Seconds or None.

        playlist_count: Number of videos or None.

        thumbnail: Path of a temporary image or None.

        info: None if it's not possible to use it for the download.

    """

    url: str
    title: str
    uploader: str = ""
    duration: int | None = None
    is_playlist: bool = False
    playlist_count: int | None = None
    thumbnail: Path | None = None
    info: VideoInfo | None = None

    def with_thumbnail(self, thumbnail: Path) -> Preview:
        return replace(self, thumbnail=thumbnail)

    def with_info(self, info: VideoInfo) -> Preview:
        return replace(self, info=info)

    @property
    def files(self) -> list[Path]:
        """Temporary files of the preview."""
        paths = (self.thumbnail, self.info.path if self.info else None)
        return [path for path in paths if path is not None]


@dataclass(frozen=True)
class StagedUpdate:
    """New executable of yt-dlg, ready to replace the current one.

    Attributes:
        version: Version of the new executable.

        path: The new executable, in the same directory as the current one.

        sha256: SHA256 of the new executable.

        executable: The current executable.

    """

    version: str
    path: Path
    sha256: str
    executable: Path


@dataclass(frozen=True)
class DownloadUpdate:
    """Changes in a download. The attributes set to None did not change.

    Attributes:
        progress: Percent from 0 to 100.

        filesize: Size in bytes.

        speed: Bytes per second.

        eta: Remaining seconds.

        path, filename, extension: The three of them are set together.

    """

    state: DownloadState | None = None
    result: DownloadResult | None = None
    progress: float | None = None
    filesize: int | None = None
    speed: float | None = None
    eta: int | None = None
    path: str | None = None
    filename: str | None = None
    extension: str | None = None
    playlist_index: int | None = None
    playlist_size: int | None = None
    error_message: str | None = None


class DownloadItem:
    """Object that represents a download.

    Args:
        url: URL that corresponds to the download item.

        options: Options list to use during the download phase.

        object_id: Identity of the item. By default it depends on the url
            and the options.

    Attributes:
        default_options: Options without the changes made only for this item.

        reuse_key: The information of the preview is only valid for the
            download if it was loaded with the same key.

        preview_key: Key used to load the preview.

    """

    def __init__(self, url: str, options: list[str], object_id: int | None = None):
        self.url: str = url
        self.options: list[str] = options
        self.object_id: int = (
            hash(url + str(options)) if object_id is None else object_id
        )
        self.default_options: list[str] = list(options)
        self.path: str = ""
        self.preview: Preview | None = None
        self.preview_state = PreviewState.PENDING
        self.reuse_key: tuple[str, ...] | None = None
        self.preview_key: tuple[str, ...] | None = None
        self.state: DownloadState = DownloadState.QUEUED
        self._clear()

    def _clear(self) -> None:
        self.state = DownloadState.QUEUED
        self.result = DownloadResult.NONE
        self.progress: float = 0.0
        self.filesize: int = 0
        self.speed: float | None = None
        self.eta: int | None = None
        self.playlist_index: int = 0
        self.playlist_size: int = 0
        self.error_message: str = ""
        self.files: list[Path] = []
        self._has_old_files = False

    @property
    def title(self) -> str:
        """Name of the last file, or the url if there are no files yet."""
        return self.files[-1].stem if self.files else self.url

    @property
    def folder(self) -> str:
        """Folder of the last file, or the destination if there are no files yet."""
        return str(self.files[-1].parent) if self.files else self.path

    def reset(self) -> None:
        """Put the item in the queue again. It keeps the preview."""
        if self.state.is_active:
            raise RuntimeError("Cannot reset an active item")

        self._clear()

    def apply(self, update: DownloadUpdate) -> None:
        """Apply the changes reported by the CLI Backend."""
        if update.playlist_index is not None:
            # Keep the files until the next one, there may not be more of them
            # (e.g. "Maximum number of downloads reached")
            self._has_old_files = True
            self.playlist_index = update.playlist_index
            self.playlist_size = update.playlist_size or 0
            self.progress = 0.0

        if update.filename is not None:
            if self._has_old_files:
                self.files = []
                self._has_old_files = False

            self.files.append(
                Path(
                    update.path or self.path, update.filename + (update.extension or "")
                )
            )

        if update.result is not None:
            self.result = update.result

        if update.progress is not None:
            self.progress = update.progress

        if update.filesize is not None:
            self.filesize = update.filesize

        if update.error_message is not None:
            self.error_message = update.error_message

        if update.state is not None:
            self.state = update.state

        if self.state is DownloadState.DOWNLOADING:
            # These values are only valid until the next update
            self.speed = update.speed
            self.eta = update.eta
        else:
            self.speed = self.eta = None

        if self.state is DownloadState.COMPLETED:
            self.progress = 100.0

    def __eq__(self, other: object) -> bool:
        return (
            self.object_id == other.object_id
            if isinstance(other, DownloadItem)
            else NotImplemented
        )

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}({self.url}, {self.state.name})>"


class DownloadList:
    """List like data structure that contains DownloadItems.

    Args:
        items (list): List that contains DownloadItems.

    """

    def __init__(self, items: list[DownloadItem] | None = None):
        assert isinstance(items, list) or items is None

        self._items_dict: dict[int, DownloadItem] = {}  # Speed up lookup
        self._items_list: list[int] = []  # Keep the sequence

        if items:
            self._items_list = [item.object_id for item in items]
            self._items_dict = {item.object_id: item for item in items}

    @synchronized(_SYNC_LOCK)
    def clear(self) -> None:
        """Removes all the items from the list even the active ones."""
        self._items_list = []
        self._items_dict = {}

    @synchronized(_SYNC_LOCK)
    def insert(self, item: DownloadItem) -> None:
        """Inserts the given item to the list. Does not check for duplicates."""
        self._items_list.append(item.object_id)
        self._items_dict[item.object_id] = item

    @synchronized(_SYNC_LOCK)
    def remove(self, object_id: int) -> bool:
        """Removes the item from the list if it's not active.

        Returns:
            True on success else False.

        """
        if self._items_dict[object_id].state.is_active:
            return False

        self._items_list.remove(object_id)
        del self._items_dict[object_id]
        return True

    @synchronized(_SYNC_LOCK)
    def fetch_next(self) -> DownloadItem | None:
        """Returns the next queued item or None if no other item exist."""
        for item in self.get_items():
            if item.state is DownloadState.QUEUED:
                return item

        return None

    @synchronized(_SYNC_LOCK)
    def move_up(self, object_id: int) -> bool:
        """Moves the item with the corresponding object_id up to the list."""
        index: int = self._items_list.index(object_id)

        if index > 0:
            self._swap(index, index - 1)
            return True

        return False

    @synchronized(_SYNC_LOCK)
    def move_down(self, object_id: int) -> bool:
        """Moves the item with the corresponding object_id down to the list."""
        index: int = self._items_list.index(object_id)

        if index < (len(self._items_list) - 1):
            self._swap(index, index + 1)
            return True

        return False

    @synchronized(_SYNC_LOCK)
    def move_before(self, object_ids: Iterable[int], target: int | None) -> bool:
        """Move the items, keeping the order between them.

        Args:
            target: The items will be before this one. None to move them to the end.

        Returns:
            True if the sequence has changed.

        """
        moving = set(object_ids)
        old = self._items_list

        # The target can be one of the items: use the next one that is not moving
        index = old.index(target) if target in self._items_dict else len(old)
        before = [item for item in old[:index] if item not in moving]
        after = [item for item in old[index:] if item not in moving]
        self._items_list = [*before, *(i for i in old if i in moving), *after]
        return self._items_list != old

    @synchronized(_SYNC_LOCK)
    def get_item(self, object_id: int) -> DownloadItem | None:
        """Returns the DownloadItem with the given object_id."""
        return self._items_dict.get(object_id)

    @synchronized(_SYNC_LOCK)
    def has_item(self, object_id: int) -> bool:
        """Returns True if the given object_id is in the list else False."""
        return object_id in self._items_dict

    @synchronized(_SYNC_LOCK)
    def get_items(self) -> list[DownloadItem]:
        """Returns a list with all the items."""
        return [self._items_dict[object_id] for object_id in self._items_list]

    @synchronized(_SYNC_LOCK)
    def change_state(
        self, object_id: int, state: DownloadState, *current: DownloadState
    ) -> bool:
        """Change the state of the item.

        Args:
            current: If it's not empty the item is changed only if
                its current state is one of these.

        Returns:
            True if the state was changed.

        """
        item = self._items_dict[object_id]

        if current and item.state not in current:
            return False

        item.state = state
        return True

    @synchronized(_SYNC_LOCK)
    def apply(self, object_id: int, update: DownloadUpdate) -> bool:
        """Apply the update to the item. Returns False if it does not exist."""
        item = self._items_dict.get(object_id)

        if item is None:
            return False

        item.apply(update)
        return True

    @synchronized(_SYNC_LOCK)
    def index(self, object_id: int) -> int:
        """Get the zero based index of the item with the given object_id."""
        if object_id in self._items_list:
            return self._items_list.index(object_id)
        return -1

    @synchronized(_SYNC_LOCK)
    def __len__(self) -> int:
        return len(self._items_list)

    @synchronized(_SYNC_LOCK)
    def __repr__(self) -> str:
        return str(self.get_items())

    def _swap(self, index1: int, index2: int) -> None:
        self._items_list[index1], self._items_list[index2] = (
            self._items_list[index2],
            self._items_list[index1],
        )
