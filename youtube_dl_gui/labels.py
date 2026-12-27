"""yt-dlg module that converts the state of the downloads to text for the user."""
from __future__ import annotations

from typing import Callable

import wx

from .models import DownloadItem, DownloadResult, DownloadState, Preview, PreviewState
from .presets import ANDROID, CUSTOM, DESKTOP_1080P
from .utils import THEME_DARK, THEME_LIGHT, THEME_SYSTEM, Message

_: Callable[[str], str] = wx.GetTranslation


def translate(message: str) -> str:
    """Translate the messages of the backend. The CLI Backend ones are in English."""
    if not isinstance(message, Message):
        return message

    text = _(message.text)
    # A value can be the message of other error
    values = [translate(value) for value in message.values]
    return text.format(*values) if values else text


def get_state_label(state: DownloadState) -> str:
    # The language can change so the text can't be a constant
    return {
        DownloadState.READY: _("Ready"),
        DownloadState.QUEUED: _("Queued"),
        DownloadState.PREPARING: _("Preparing"),
        DownloadState.DOWNLOADING: _("Downloading"),
        DownloadState.PROCESSING: _("Processing"),
        DownloadState.PAUSED: _("Paused"),
        DownloadState.COMPLETED: _("Completed"),
        DownloadState.FAILED: _("Error"),
        DownloadState.CANCELLED: _("Cancelled"),
    }[state]


def get_result_labels() -> dict[DownloadResult, str]:
    return {
        DownloadResult.WARNING: _("Completed with warnings"),
        DownloadResult.ALREADY_DOWNLOADED: _("Already downloaded"),
        DownloadResult.FILESIZE_ABORT: _("Filesize out of limits"),
    }


def get_status(item: DownloadItem) -> str:
    """Return the text for the status column."""
    result = get_result_labels().get(item.result)
    return result if result and item.state.is_finished else get_state_label(item.state)


def get_progress(item: DownloadItem) -> str:
    """Return the status with the values of the active downloads."""
    parts = [get_status(item)]

    if item.state is DownloadState.DOWNLOADING:
        parts.append(f"{int(item.progress)}%")
        parts.extend(filter(None, (get_speed(item), get_eta(item))))

    return "  \u00b7  ".join(parts)


def get_detail(item: DownloadItem) -> str:
    """Return the text below the title."""
    if item.playlist_index and item.preview is not None:
        # The title is the one of the playlist
        return get_file_title(item)

    if item.preview is not None:
        return get_preview_detail(item.preview) or item.url

    if item.preview_state is PreviewState.LOADING:
        return _("Loading preview...")

    if item.files:
        return item.url

    # The title is the url
    if item.preview_state is PreviewState.UNAVAILABLE:
        return _("Preview not available")

    return ""


def get_title(item: DownloadItem) -> str:
    """Return the title of the preview, it does not change with the download."""
    return item.preview.title if item.preview is not None else get_file_title(item)


def get_file_title(item: DownloadItem) -> str:
    if item.playlist_index:
        return f"({item.playlist_index}/{item.playlist_size}) {item.title}"

    return item.title


def get_speed(item: DownloadItem) -> str:
    if item.speed is None:
        return ""

    speed = item.speed / 1024
    for unit in ("KiB", "MiB"):
        if speed < 1024:
            return f"{speed:.1f} {unit}/s"
        speed /= 1024

    return f"{speed:.1f} GiB/s"


def get_eta(item: DownloadItem) -> str:
    return "" if item.eta is None else format_time(item.eta)


def format_time(total_seconds: int) -> str:
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)

    return (
        f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"
    )


def get_preview_detail(preview: Preview) -> str:
    """Return the known details of the link."""
    parts = []

    if preview.is_playlist:
        parts.append(_("Playlist"))
        if preview.playlist_count:
            parts[0] += f" ({preview.playlist_count})"

    if preview.duration:
        parts.append(format_time(preview.duration))

    if preview.uploader:
        parts.append(preview.uploader)

    return "  \u00b7  ".join(parts)


def get_theme_labels() -> dict[str, str]:
    return {
        THEME_SYSTEM: _("System"),
        THEME_LIGHT: _("Light"),
        THEME_DARK: _("Dark"),
    }


def get_summary(items: list[DownloadItem]) -> str:
    """Return the number of downloads in each state."""
    if not items:
        return _("The queue is empty")

    states = [item.state for item in items]
    active = sum(state.is_active for state in states)
    parts = [f"{_('Active')}: {active}"] if active else []

    parts.extend(
        f"{get_state_label(state)}: {states.count(state)}"
        for state in DownloadState
        if not state.is_active and state in states
    )

    return "  \u00b7  ".join(parts)


def get_preset_labels() -> dict[str, str]:
    return {
        ANDROID: _("Video for Android"),
        DESKTOP_1080P: _("Video for computer (1080p)"),
        "best": _("Best quality"),
        "1080p": _("Up to 1080p"),
        "720p": _("Up to 720p"),
        "mp3": _("MP3 audio"),
        "audio": _("Original audio"),
        CUSTOM: _("Custom"),
    }
