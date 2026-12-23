"""yt-dlg module with the events emitted by the threads of the backend.

The backend does not know who receives the events. It calls an EventSink, from
any thread, and the receiver is responsible for moving the event to its thread.

"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from .ffmpegmanager import FFmpegLocation
from .models import Preview


class Component(Enum):
    """Third party binaries managed by yt-dlg."""

    BACKEND = "backend"
    FFMPEG = "ffmpeg"


class Event:
    """Base class of all the events."""


@dataclass(frozen=True)
class ItemChanged(Event):
    """The state or the progress of a download changed."""

    object_id: int


@dataclass(frozen=True)
class QueueStopping(Event):
    """The user asked to stop all the downloads."""


@dataclass(frozen=True)
class QueueFinished(Event):
    """There are no active downloads and no more downloads will start.

    Attributes:
        successful: Number of successful downloads.

        elapsed: Time in seconds since the first download.

        stopped: True if the user stopped the downloads.

    """

    successful: int
    elapsed: float
    stopped: bool


@dataclass(frozen=True)
class UpdateStarted(Event):
    component: Component


@dataclass(frozen=True)
class UpdateProgress(Event):
    component: Component
    percent: int


@dataclass(frozen=True)
class UpdateSucceeded(Event):
    component: Component


@dataclass(frozen=True)
class UpdateFailed(Event):
    component: Component
    message: str


@dataclass(frozen=True)
class UpdateFinished(Event):
    """The update thread is ready to join."""


@dataclass(frozen=True)
class RequirementsChecked(Event):
    """Result of looking for the third party binaries.

    Attributes:
        has_backend: True if the selected CLI Backend exists.

        ffmpeg: The FFmpeg that will be used or None if it's missing.

    """

    has_backend: bool
    ffmpeg: FFmpegLocation | None


@dataclass(frozen=True)
class PreviewLoaded(Event):
    """Result of loading the preview of a link.

    Attributes:
        request_id: Used to ignore the obsolete events.

        object_id: Download that owns the preview.

        preview: None if the link has no preview.

    """

    request_id: int
    object_id: int
    preview: Preview | None


EventSink = Callable[[Event], None]


def ignore_event(event: Event) -> None:
    """EventSink for the callers that don't need the events."""
