"""yt-dlg module to update youtube-dl binary and install FFmpeg and Deno.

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
    GITHUB_API,
    BinaryError,
    ProgressHook,
    download,
    fetch,
    get_release_asset,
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
from .ffmpegmanager import find_ffmpeg, get_platform, install_ffmpeg
from .jsruntime import find_js_runtime, install_deno
from .utils import YOUTUBEDL_BIN, YTDLP_BIN, check_path, get_backend_path

# yt-dlp.exe can't be opened in the Windows of 32 bits
YTDLP_WINDOWS_X86 = "yt-dlp_x86.exe"

if TYPE_CHECKING:
    from .optionsmanager import OptionsManager


def get_message(error: Exception) -> str:
    """Return the message of the error, keeping the ones that can be translated."""
    return error.message if isinstance(error, BinaryError) else str(error)


def report_progress(emit: EventSink, component: Component) -> ProgressHook:
    """Return a hook that emits an event only when the percent changes."""
    last_percent = -1

    def progress(downloaded: int, total: int) -> None:
        nonlocal last_percent
        percent = downloaded * 100 // total if total else 0

        if percent != last_percent:
            last_percent = percent
            emit(UpdateProgress(component, percent))

    return progress


class UpdateThread(Thread):
    """Python Thread that downloads youtube-dl binary and FFmpeg.

    FFmpeg is never downloaded without install_ffmpeg or reinstall_ffmpeg.

    Attributes:
        GITHUB_API (str): URL GitHub API v3

        LATEST_YOUTUBE_DL_API (str): URL of the latest release of youtube-dl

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

        install_deno (bool): If True download the latest Deno.

        cli_backend (str): CLI Backend to update, the selected one by default.

    """

    GITHUB_API: str = GITHUB_API
    # The last stable release of youtube-dl is from 2021, the fixes are only here
    LATEST_YOUTUBE_DL_API: str = (
        GITHUB_API + "repos/ytdl-org/ytdl-nightly/releases/latest"
    )

    def __init__(
        self,
        opt_manager: OptionsManager,
        emit: EventSink = ignore_event,
        quiet: bool = False,
        daemon: bool = False,
        update_backend: bool = True,
        install_ffmpeg: bool = False,
        reinstall_ffmpeg: bool = False,
        install_deno: bool = False,
        cli_backend: str = "",
    ):
        super().__init__()
        self.opt_manager = opt_manager
        self.download_path: str = opt_manager.options.get("youtubedl_path", ".")
        self.cli_backend: str = cli_backend or opt_manager.options.get(
            "cli_backend", YOUTUBEDL_BIN
        )
        self.quiet: bool = quiet
        self._emit: EventSink = emit
        self.update_backend: bool = update_backend
        self.install_ffmpeg: bool = install_ffmpeg
        self.reinstall_ffmpeg: bool = reinstall_ffmpeg
        self.install_deno: bool = install_deno
        self._cancelled = threading.Event()

        if self.cli_backend == YTDLP_BIN:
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
        name = self.cli_backend

        if name == YTDLP_BIN and get_platform() == ("windows", "x86"):
            name = YTDLP_WINDOWS_X86

        return get_release_asset(json.loads(fetch(self.LATEST_YOUTUBE_DL_API)), name)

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
        self._emit(UpdateStarted(Component.FFMPEG))
        install_ffmpeg(
            progress=report_progress(self._emit, Component.FFMPEG),
            cancelled=self._cancelled.is_set,
        )
        self._emit(UpdateSucceeded(Component.FFMPEG))

    def _install_deno(self) -> None:
        self._emit(UpdateStarted(Component.DENO))
        install_deno(
            progress=report_progress(self._emit, Component.DENO),
            cancelled=self._cancelled.is_set,
        )
        self._emit(UpdateSucceeded(Component.DENO))

    def _is_ffmpeg_missing(self) -> bool:
        return find_ffmpeg(self.opt_manager.options.get("ffmpeg_path", "")) is None

    def run(self) -> None:
        # The last ones are caused by unexpected data. Without the UpdateFinished event
        # it's not possible to download anything else
        errors = (
            BinaryError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        )
        success = True

        if self.update_backend:
            self._emit(UpdateStarted(Component.BACKEND, self.cli_backend))

            try:
                self._update_backend()
                self._emit(UpdateSucceeded(Component.BACKEND, self.cli_backend))
            except errors as error:
                success = False
                self._emit(
                    UpdateFailed(
                        Component.BACKEND, get_message(error), self.cli_backend
                    )
                )

        # A working FFmpeg is replaced only if the user asks for it
        if success and (
            self.reinstall_ffmpeg or (self.install_ffmpeg and self._is_ffmpeg_missing())
        ):
            try:
                self._install_ffmpeg()
            except errors as error:
                self._emit(UpdateFailed(Component.FFMPEG, get_message(error)))

        if self.install_deno:
            try:
                self._install_deno()
            except errors as error:
                self._emit(UpdateFailed(Component.DENO, get_message(error)))

        if not self.quiet:
            self._emit(UpdateFinished())


def check_requirements(options: dict[str, Any]) -> RequirementsChecked:
    """Look for the third party binaries. It can take some seconds."""
    return RequirementsChecked(
        has_backend=get_backend_path(options).is_file(),
        ffmpeg=find_ffmpeg(options.get("ffmpeg_path", "")),
        js_runtime=find_js_runtime(),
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
