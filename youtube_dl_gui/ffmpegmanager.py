"""yt-dlg module to find and install FFmpeg.

This module does not depend on wx, see the binaries module.

FFmpeg is only downloaded when there is no working FFmpeg or when the user asks
for it. Unlike the CLI Backend it does not need to be updated regularly.

"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .binaries import (
    BinaryError,
    CancelHook,
    ProgressHook,
    download,
    extract_files,
    fetch,
    find_checksum,
    make_executable,
    temporary_directory,
    verify_sha256,
)
from .utils import IS_WINDOWS, _, get_data_path

FFMPEG_BIN = "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"
FFPROBE_BIN = "ffprobe.exe" if IS_WINDOWS else "ffprobe"

# https://github.com/yt-dlp/FFmpeg-Builds
YTDLP_BUILDS_URL = "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
YTDLP_BUILDS = {
    ("windows", "x86_64"): "ffmpeg-master-latest-win64-gpl.zip",
    ("windows", "x86"): "ffmpeg-master-latest-win32-gpl.zip",
    ("windows", "arm64"): "ffmpeg-master-latest-winarm64-gpl.zip",
    ("linux", "x86_64"): "ffmpeg-master-latest-linux64-gpl.tar.xz",
    ("linux", "arm64"): "ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
}

# https://ffmpeg.martin-riedl.de
# NOTE No more builds for Intel (amd64) starting January 2027
MACOS_BUILDS_URL = "https://ffmpeg.martin-riedl.de/redirect/latest/macos/{}/release/"
MACOS_BUILDS = {"x86_64": "amd64", "arm64": "arm64"}

# Approximate size in MB of the download and of the installed files
INSTALL_SIZES = {
    ("windows", "x86_64"): (196, 330),
    ("windows", "x86"): (152, 234),
    ("windows", "arm64"): (139, 192),
    ("linux", "x86_64"): (62, 345),
    ("linux", "arm64"): (52, 260),
    ("darwin", "x86_64"): (68, 180),
    ("darwin", "arm64"): (57, 126),
}

ARCHITECTURES = {
    "amd64": "x86_64",
    "x86_64": "x86_64",
    "x86": "x86",
    "i386": "x86",
    "i686": "x86",
    "arm64": "arm64",
    "aarch64": "arm64",
}

# The apps launched from Finder don't have the PATH of the user's shell
MACOS_EXTRA_PATHS = ("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")

# The first run can be slow, e.g. an antivirus that scans the binary
VERSION_TIMEOUT = 30


class UnsupportedPlatformError(BinaryError):
    """There are no builds of the program for this system."""


@dataclass(frozen=True)
class Archive:
    """Archive to download.

    Attributes:
        url: URL of the archive.

        filenames: Files to extract from the archive.

        checksum_url: URL of the SHA256. If it's empty the SHA256 is
            next to the archive, after following the redirections.

    """

    url: str
    filenames: tuple[str, ...]
    checksum_url: str = ""

    @property
    def name(self) -> str:
        return self.url.rsplit("/", 1)[1]


@dataclass(frozen=True)
class FFmpegLocation:
    """Working FFmpeg.

    Attributes:
        CONFIGURED, SYSTEM, MANAGED: Values for the source attribute.

        ffmpeg: Path of the ffmpeg binary.

        source: Who provides the binary.

        in_path: True if the CLI Backend is able to find it by itself.

    """

    CONFIGURED = "configured"
    SYSTEM = "system"
    MANAGED = "managed"

    ffmpeg: Path
    source: str
    in_path: bool = False

    def add_to_options(self, options: list[str]) -> list[str]:
        """Return the CLI Backend options needed to use this FFmpeg.

        The location set by the user in the command line options has priority.
        """
        if self.in_path or any(
            option.split("=", 1)[0] == "--ffmpeg-location" for option in options
        ):
            return options

        return [*options, "--ffmpeg-location", str(self.ffmpeg)]


def get_managed_dir() -> Path:
    """Return the directory of the FFmpeg installed by yt-dlg."""
    return Path(get_data_path()) / "ffmpeg"


def get_platform(system: str = "", machine: str = "") -> tuple[str, str]:
    """Return the names of the system and of the architecture, this one by default."""
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()

    return system, ARCHITECTURES.get(machine, machine)


def get_install_size(system: str = "", machine: str = "") -> tuple[int, int] | None:
    """Return the approximate size in MB of the download and of the installed files.

    Returns:
        None if there are no builds for the system.

    """
    return INSTALL_SIZES.get(get_platform(system, machine))


def get_archives(system: str = "", machine: str = "") -> tuple[Archive, ...]:
    """Return the archives needed to install FFmpeg on the given system.

    Raises:
        UnsupportedPlatformError: If there are no builds for the system.

    """
    system, architecture = get_platform(system, machine)

    if system == "darwin" and architecture in MACOS_BUILDS:
        url = MACOS_BUILDS_URL.format(MACOS_BUILDS[architecture])
        return tuple(
            Archive(f"{url}{name}.zip", (name,)) for name in ("ffmpeg", "ffprobe")
        )

    if (system, architecture) in YTDLP_BUILDS:
        extension = ".exe" if system == "windows" else ""
        return (
            Archive(
                YTDLP_BUILDS_URL + YTDLP_BUILDS[system, architecture],
                (f"ffmpeg{extension}", f"ffprobe{extension}"),
                f"{YTDLP_BUILDS_URL}checksums.sha256",
            ),
        )

    raise UnsupportedPlatformError(
        _("There are no FFmpeg builds for {0} {1}. Please install FFmpeg"),
        system,
        architecture,
    )


def is_working(binary: Path) -> bool:
    """Return True if the ffmpeg or ffprobe binary can be executed."""
    kwargs: dict[str, Any] = {}

    if IS_WINDOWS:
        # Hide subprocess window
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        process = subprocess.run(
            [str(binary), "-version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=VERSION_TIMEOUT,
            **kwargs,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False

    return process.returncode == 0 and b" version " in process.stdout.split(b"\n")[0]


def _find_in_directory(directory: Path, source: str) -> FFmpegLocation | None:
    ffmpeg = directory / FFMPEG_BIN

    if is_working(ffmpeg) and is_working(directory / FFPROBE_BIN):
        return FFmpegLocation(ffmpeg, source)

    return None


def _find_in_system() -> FFmpegLocation | None:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")

    if ffmpeg and ffprobe and is_working(Path(ffmpeg)) and is_working(Path(ffprobe)):
        return FFmpegLocation(Path(ffmpeg), FFmpegLocation.SYSTEM, in_path=True)

    if sys.platform == "darwin":
        for directory in MACOS_EXTRA_PATHS:
            location = _find_in_directory(Path(directory), FFmpegLocation.SYSTEM)

            if location is not None:
                return location

    return None


def find_ffmpeg(
    configured: str = "", managed_dir: Path | None = None
) -> FFmpegLocation | None:
    """Find a working ffmpeg which also has a working ffprobe.

    The order is: configured by the user, system and installed by yt-dlg.

    Args:
        configured: Path of the ffmpeg binary, or its directory,
            configured by the user. Empty string if there is none.

        managed_dir: Directory of the FFmpeg installed by yt-dlg.

    """
    if configured:
        # Unlike Path.expanduser(), it does not fail with an unknown user
        path = Path(os.path.expanduser(configured))
        directory = path if path.is_dir() else path.parent
        location = _find_in_directory(directory, FFmpegLocation.CONFIGURED)

        if location is not None:
            return location

    return _find_in_system() or _find_in_directory(
        managed_dir or get_managed_dir(), FFmpegLocation.MANAGED
    )


def _download_archive(
    archive: Archive,
    directory: Path,
    progress: ProgressHook | None,
    cancelled: CancelHook | None,
) -> Path:
    """Download the archive and verify its SHA256."""
    path = directory / archive.name
    final_url = download(archive.url, path, progress, cancelled)
    checksum_url = archive.checksum_url or f"{final_url}.sha256"

    # NOTE The check fails if the latest release is replaced between both downloads
    checksums = fetch(checksum_url).decode("utf-8", "replace")
    verify_sha256(path, find_checksum(checksums, archive.name))

    return path


def _replace_directory(new: Path, current: Path, backup: Path) -> None:
    """Replace the current directory. Restore it if there is a problem."""
    if current.exists():
        os.replace(current, backup)

    try:
        os.replace(new, current)
    except OSError:
        if backup.exists():
            os.replace(backup, current)
        raise


def install_ffmpeg(
    managed_dir: Path | None = None,
    progress: ProgressHook | None = None,
    cancelled: CancelHook | None = None,
) -> FFmpegLocation:
    """Download and install FFmpeg, replacing the one installed by yt-dlg.

    The installed FFmpeg is not touched until the new one has been
    downloaded, verified, extracted and executed.

    Raises:
        BinaryError: If there is any problem.

    """
    managed_dir = managed_dir or get_managed_dir()
    archives = get_archives()

    try:
        managed_dir.parent.mkdir(parents=True, exist_ok=True)

        # Use the same filesystem in order to be able to move the directory
        with temporary_directory(managed_dir.parent) as temp_dir:
            new_dir = temp_dir / "new"
            new_dir.mkdir()

            for archive in archives:
                path = _download_archive(archive, temp_dir, progress, cancelled)

                for binary in extract_files(path, archive.filenames, new_dir):
                    make_executable(binary)

                path.unlink()

            if _find_in_directory(new_dir, FFmpegLocation.MANAGED) is None:
                raise BinaryError(
                    _("The downloaded FFmpeg does not work on this system")
                )

            _replace_directory(new_dir, managed_dir, temp_dir / "old")
    except OSError as error:
        raise BinaryError(str(error)) from error

    return FFmpegLocation(managed_dir / FFMPEG_BIN, FFmpegLocation.MANAGED)
