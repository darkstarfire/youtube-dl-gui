"""yt-dlg module to update youtube-dl binary and install FFmpeg.

Attributes:
    UPDATE_PUB_TOPIC (str): wxPublisher subscription topic of the
        UpdateThread thread.

"""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Event, Thread
from typing import TYPE_CHECKING, Any

import wx

# noinspection PyPep8Naming
from pubsub import pub as Publisher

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
from .ffmpegmanager import find_ffmpeg, install_ffmpeg
from .utils import YOUTUBEDL_BIN, YTDLP_BIN, check_path

UPDATE_PUB_TOPIC = "update"

if TYPE_CHECKING:
    from .optionsmanager import OptionsManager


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

        quiet (bool): If True UpdateThread won't send the finish signal
            back to the caller. Finish signal can be used to make sure that
            the UpdateThread has been completed in an asynchronous way.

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
        self.update_backend: bool = update_backend
        self.install_ffmpeg: bool = install_ffmpeg
        self.reinstall_ffmpeg: bool = reinstall_ffmpeg
        self._cancelled = Event()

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
            raise BinaryError(f"The latest release does not have {self.cli_backend}")

        asset = assets[self.cli_backend]
        digest: str = asset.get("digest") or ""

        if digest.startswith("sha256:"):
            sha256 = digest.split(":", 1)[1]
        elif self.CHECKSUMS_FILENAME in assets:
            checksums_url = assets[self.CHECKSUMS_FILENAME]["browser_download_url"]
            sha256 = find_checksum(fetch(checksums_url).decode(), self.cli_backend)
        else:
            raise ChecksumError(f"There is no SHA256 for {self.cli_backend}")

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
                self._talk_to_gui("ffmpeg_download", str(percent))

        self._talk_to_gui("ffmpeg_download", "0")
        install_ffmpeg(progress=progress, cancelled=self._cancelled.is_set)
        self._talk_to_gui("ffmpeg_correct")

    def _is_ffmpeg_missing(self) -> bool:
        return find_ffmpeg(self.opt_manager.options.get("ffmpeg_path", "")) is None

    def run(self) -> None:
        # Errors caused by unexpected data are ValueError or KeyError
        errors = (BinaryError, OSError, ValueError, KeyError)
        success = True

        if self.update_backend:
            self._talk_to_gui("download")

            try:
                self._update_backend()
                self._talk_to_gui("correct")
            except errors as error:
                success = False
                self._talk_to_gui("error", str(error))

        # A working FFmpeg is replaced only if the user asks for it
        if success and (
            self.reinstall_ffmpeg or (self.install_ffmpeg and self._is_ffmpeg_missing())
        ):
            try:
                self._install_ffmpeg()
            except errors as error:
                self._talk_to_gui("ffmpeg_error", str(error))

        if not self.quiet:
            self._talk_to_gui("finish")

    @staticmethod
    def _talk_to_gui(signal: str, data: str | None = None) -> None:
        """Communicate with the GUI using wxCallAfter and wxPublisher.

        Args:
            signal (str): Unique signal string that informs the GUI for the
                update process.

            data (str): Can be any string data to pass along with the
                given signal. Default is None.

        Note:
            UpdateThread supports 7 signals.
                1) download: The update process started
                2) correct: The update process completed successfully
                3) error: An error occured while downloading youtube-dl binary
                4) finish: The update thread is ready to join
                5) ffmpeg_download: Downloading FFmpeg, data is the percent
                6) ffmpeg_correct: FFmpeg was installed successfully
                7) ffmpeg_error: An error occured while installing FFmpeg

        """
        if wx.GetApp() is not None:
            wx.CallAfter(
                Publisher.sendMessage, UPDATE_PUB_TOPIC, signal=signal, data=data
            )
