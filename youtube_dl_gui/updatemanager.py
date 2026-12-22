"""yt-dlg module to update youtube-dl binary and install FFmpeg.

This module does not depend on wx, the threads emit the events of the events module.

"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Any

from .binaries import (
    BinaryError,
    ChecksumError,
    download,
    fetch,
    find_checksum,
    make_executable,
    temporary_directory,
    verify_sha256,
)
from .events import (
    Component,
    EventSink,
    RequirementsChecked,
    UpdateFailed,
    UpdateFinished,
    UpdateProgress,
    UpdateStarted,
    UpdateSucceeded,
    ignore_event,
)
from .ffmpegmanager import find_ffmpeg, install_ffmpeg
from .utils import YOUTUBEDL_BIN, YTDLP_BIN, _, check_path, get_backend_path

if TYPE_CHECKING:
    from .optionsmanager import OptionsManager


def get_message(error: Exception) -> str:
    """Return the message of the error, keeping the ones that can be translated."""
    return error.message if isinstance(error, BinaryError) else str(error)


class UpdateThread(Thread):
    """Python Thread that downloads youtube-dl binary and FFmpeg.

    FFmpeg is never downloaded without install_ffmpeg or reinstall_ffmpeg.

    Attributes:
        LATEST_YOUTUBE_DL (str): URL with the latest youtube-dl binary.

        GITHUB_API (str): URL GitHub API v3

        LATEST_YOUTUBE_DL_API (str): See `LATEST_YOUTUBE_DL` attribute

        CHECKSUMS_FILENAME (str): Asset with the SHA256 of the other assets.

    Args:
        opt_manager (optionsmanager.OptionsManager): Options manager

        emit (EventSink): Receiver of the events.

        quiet (bool): If True the UpdateFinished event won't be emitted. The
            event can be used to know when to join the thread.

        daemon (bool): If Thread is daemonic

        update_backend (bool): If False the CLI Backend won't be updated.

        install_ffmpeg (bool): If True download FFmpeg if it's missing. The
            user must be asked before because it's a big download.

        reinstall_ffmpeg (bool): If True download FFmpeg even if there
            is a working one.

    """

    LATEST_YOUTUBE_DL: str = "https://yt-dl.org/latest/"
    GITHUB_API: str = "https://api.github.com/"
    LATEST_YOUTUBE_DL_API: str = (
        GITHUB_API + "repos/ytdl-org/youtube-dl/releases/latest"
    )
    CHECKSUMS_FILENAME: str = "SHA2-256SUMS"

    def __init__(
        self,
        opt_manager: OptionsManager,
        emit: EventSink = ignore_event,
        quiet: bool = False,
        daemon: bool = False,
        update_backend: bool = True,
        install_ffmpeg: bool = False,
        reinstall_ffmpeg: bool = False,
    ):
        super().__init__()
        self.opt_manager = opt_manager
        self.download_path: str = opt_manager.options.get("youtubedl_path", ".")
        self.cli_backend: str = opt_manager.options.get("cli_backend", YOUTUBEDL_BIN)
        self.quiet: bool = quiet
        self._emit: EventSink = emit
        self.update_backend: bool = update_backend
        self.install_ffmpeg: bool = install_ffmpeg
        self.reinstall_ffmpeg: bool = reinstall_ffmpeg
        self._cancelled = threading.Event()

        if self.cli_backend == YTDLP_BIN:
            self.LATEST_YOUTUBE_DL = "https://github.com/yt-dlp/yt-dlp/releases/"
            self.LATEST_YOUTUBE_DL_API = (
                f"{self.GITHUB_API}repos/yt-dlp/yt-dlp/releases/latest"
            )

        self.name = "UpdateManager"
        self.daemon = daemon
        self.start()

    def cancel(self) -> None:
        """Ask the thread to stop as soon as possible."""
        self._cancelled.set()

    def get_latest_asset(self) -> tuple[str, str]:
        """Get the URL and the SHA256 of the CLI Backend from the latest release"""
        latest_json: dict[str, Any] = json.loads(fetch(self.LATEST_YOUTUBE_DL_API))
        assets: dict[str, dict[str, Any]] = {
            asset["name"]: asset for asset in latest_json["assets"]
        }

        if self.cli_backend not in assets:
            raise BinaryError(
                _("The latest release does not have {0}"), self.cli_backend
            )

        asset = assets[self.cli_backend]
        digest: str = asset.get("digest") or ""

        if digest.startswith("sha256:"):
            sha256 = digest.split(":", 1)[1]
        elif self.CHECKSUMS_FILENAME in assets:
            checksums_url = assets[self.CHECKSUMS_FILENAME]["browser_download_url"]
            sha256 = find_checksum(fetch(checksums_url).decode(), self.cli_backend)
        else:
            raise ChecksumError(_("There is no SHA256 for {0}"), self.cli_backend)

        return asset["browser_download_url"], sha256

    def _update_backend(self) -> None:
        """Replace the CLI Backend only if the new one is valid."""
        check_path(self.download_path)
        url, sha256 = self.get_latest_asset()

        with temporary_directory(self.download_path) as temp_dir:
            new_file = temp_dir / self.cli_backend
            download(url, new_file, cancelled=self._cancelled.is_set)
            verify_sha256(new_file, sha256)
            make_executable(new_file)
            os.replace(new_file, Path(self.download_path) / self.cli_backend)

    def _install_ffmpeg(self) -> None:
        last_percent = -1

        def progress(downloaded: int, total: int) -> None:
            nonlocal last_percent
            percent = downloaded * 100 // total if total else 0

            if percent != last_percent:
                last_percent = percent
                self._emit(UpdateProgress(Component.FFMPEG, percent))

        self._emit(UpdateStarted(Component.FFMPEG))
        install_ffmpeg(progress=progress, cancelled=self._cancelled.is_set)
        self._emit(UpdateSucceeded(Component.FFMPEG))

    def _is_ffmpeg_missing(self) -> bool:
        return find_ffmpeg(self.opt_manager.options.get("ffmpeg_path", "")) is None

    def run(self) -> None:
        # Errors caused by unexpected data are ValueError or KeyError
        errors = (BinaryError, OSError, ValueError, KeyError)
        success = True

        if self.update_backend:
            self._emit(UpdateStarted(Component.BACKEND))

            try:
                self._update_backend()
                self._emit(UpdateSucceeded(Component.BACKEND))
            except errors as error:
                success = False
                self._emit(UpdateFailed(Component.BACKEND, get_message(error)))

        # A working FFmpeg is replaced only if the user asks for it
        if success and (
            self.reinstall_ffmpeg or (self.install_ffmpeg and self._is_ffmpeg_missing())
        ):
            try:
                self._install_ffmpeg()
            except errors as error:
                self._emit(UpdateFailed(Component.FFMPEG, get_message(error)))

        if not self.quiet:
            self._emit(UpdateFinished())


def check_requirements(options: dict[str, Any]) -> RequirementsChecked:
    """Look for the third party binaries. It can take some seconds."""
    return RequirementsChecked(
        has_backend=get_backend_path(options).is_file(),
        ffmpeg=find_ffmpeg(options.get("ffmpeg_path", "")),
    )


class RequirementsThread(Thread):
    """Check the requirements without blocking the caller."""

    def __init__(self, options: dict[str, Any], emit: EventSink):
        super().__init__(name="Requirements", daemon=True)
        self._options = dict(options)
        self._emit = emit
        self.start()

    def run(self) -> None:
        self._emit(check_requirements(self._options))
