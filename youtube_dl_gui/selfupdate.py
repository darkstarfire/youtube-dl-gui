"""yt-dlg module to find the new versions of yt-dlg and to install them.

Only a standalone executable, downloaded by the user from the GitHub releases, can
be replaced. Everything else (packages of the distributions, wheels, installers,
the source code) belongs to other program and the user is only notified.

The executable is not replaced while yt-dlg is running: PyInstaller reads the
modules from it when they are imported. The new one is downloaded next to it, and
install_update() must be called just before the end of the process.

This module does not depend on wx, the threads emit the events of the events module.

"""
from __future__ import annotations

import contextlib
import os
import platform
import re
import sys
import threading
from enum import Enum
from pathlib import Path
from threading import Thread
from typing import Any, Iterable

from .binaries import (
    BinaryError,
    download,
    fetch_latest_release,
    get_release_asset,
    make_executable,
    verify_sha256,
)
from .events import (
    AppUpdateReady,
    Component,
    EventSink,
    ReleaseFound,
    UpdateFailed,
    UpdateStarted,
)
from .info import __githubrepo__, __githuburl__
from .models import StagedUpdate
from .updatemanager import get_message, report_progress
from .utils import IS_WINDOWS, _
from .version import __version__

VERSION_RE = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")

# Files of the releases, see .github/workflows/release.yml
ASSETS = {
    ("linux", "x86_64"): "yt-dlg",
    ("win32", "amd64"): "yt-dlg.exe",
}

# Directories of the package managers. /usr/local belongs to the administrator
SYSTEM_DIRS = ("/usr", "/bin", "/sbin", "/opt", "/snap", "/app", "/nix", "/gnu")
LOCAL_DIR = Path("/usr/local")

# Errors caused by the network or by unexpected data
ERRORS = (BinaryError, OSError, ValueError, KeyError, TypeError, AttributeError)


class InstallType(Enum):
    """Who is responsible for updating yt-dlg."""

    STANDALONE = "standalone"
    MANAGED = "managed"


def parse_version(text: str) -> tuple[int, ...] | None:
    """Convert "v2.0.1" to (2, 0, 1). Return None if it's not a stable version."""
    match = VERSION_RE.fullmatch(text)
    return tuple(map(int, match.groups())) if match else None


def is_newer(version: str, current: str = __version__) -> bool:
    """Return True if the version is valid and newer than the current one."""
    new, old = parse_version(version), parse_version(current)
    return new is not None and old is not None and new > old


def get_executable() -> Path:
    return Path(sys.executable).resolve()


def get_managed_dirs() -> list[Path]:
    """Return the directories where only the installers should write."""
    if not IS_WINDOWS:
        return [Path(path) for path in SYSTEM_DIRS]

    # The .msi file, the Microsoft Store and winget
    names = ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432")
    paths = [Path(os.environ[name]) for name in names if os.environ.get(name)]

    if os.environ.get("LOCALAPPDATA"):
        paths.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "WinGet")

    return paths


def get_install_type(
    executable: Path | None = None, managed_dirs: Iterable[Path] | None = None
) -> InstallType:
    """Find out if yt-dlg can replace its own executable."""
    if not getattr(sys, "frozen", False):
        # A wheel, a package of the distribution or the source code
        return InstallType.MANAGED

    path = get_executable() if executable is None else executable
    directories = get_managed_dirs() if managed_dirs is None else managed_dirs
    is_managed = LOCAL_DIR not in path.parents and any(
        directory in path.parents for directory in directories
    )

    if is_managed or not (os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)):
        return InstallType.MANAGED

    return InstallType.STANDALONE


def get_asset_name() -> str | None:
    """Return the file of the releases for this computer, if there is one."""
    return ASSETS.get((sys.platform, platform.machine().lower()))


def can_install(release: dict[str, Any], options: dict[str, Any]) -> bool:
    """Return True if yt-dlg can replace itself with the given release.

    Raises:
        BinaryError: If the executable is not in the release yet, it's uploaded some
            minutes after creating the release.

    """
    name = get_asset_name()

    # The packages of the distributions are built with the updates disabled
    if (
        name is None
        or options.get("disable_update", False)
        or get_install_type() is not InstallType.STANDALONE
    ):
        return False

    if name not in [asset["name"] for asset in release["assets"]]:
        raise BinaryError(_("The latest release does not have {0}"), name)

    return True


def get_staged_path(executable: Path) -> Path:
    return executable.with_name(f".{executable.name}.new")


def get_old_path(executable: Path) -> Path:
    return executable.with_name(f".{executable.name}.old")


def remove_leftovers() -> None:
    """Delete the files of the previous updates."""
    if get_install_type() is not InstallType.STANDALONE:
        return

    executable = get_executable()

    for path in (get_staged_path(executable), get_old_path(executable)):
        with contextlib.suppress(OSError):
            path.unlink()


def install_update(update: StagedUpdate) -> None:
    """Replace the executable, the current one is kept if there is an error.

    Raises:
        BinaryError or OSError: If it's not possible to replace the executable.

    """
    verify_sha256(update.path, update.sha256)

    if not IS_WINDOWS:
        os.replace(update.path, update.executable)
        return

    # Windows can rename a running executable, but it can't replace it
    old_path = get_old_path(update.executable)
    os.replace(update.executable, old_path)

    try:
        os.replace(update.path, update.executable)
    except OSError:
        os.replace(old_path, update.executable)
        raise


class ReleaseChecker(Thread):
    """Look for a new version when yt-dlg starts, and then periodically.

    The errors are ignored, it will try again later. Every version is notified
    only once, with a ReleaseFound event.

    Attributes:
        INTERVAL: Seconds between two checks.

        RETRY_INTERVAL: Seconds until the next check after an error.

    """

    INTERVAL = 24 * 60 * 60
    RETRY_INTERVAL = 60 * 60

    def __init__(self, options: dict[str, Any], emit: EventSink):
        super().__init__(name="ReleaseChecker", daemon=True)
        self._options = dict(options)
        self._emit = emit
        self._cancelled = threading.Event()
        self._notified = ""
        self.start()

    def cancel(self) -> None:
        """Stop the checks. The thread is a daemon, there is no need to join it."""
        self._cancelled.set()

    def check(self) -> None:
        release = fetch_latest_release(__githubrepo__)
        tag: str = release["tag_name"]

        if is_newer(tag) and tag != self._notified and not self._cancelled.is_set():
            event = ReleaseFound(
                tag.lstrip("v"),
                f"{__githuburl__}releases/tag/{tag}",
                can_install(release, self._options),
            )
            self._notified = tag
            self._emit(event)

    def run(self) -> None:
        interval = 0

        while not self._cancelled.wait(interval):
            try:
                self.check()
                interval = self.INTERVAL
            except ERRORS:
                interval = self.RETRY_INTERVAL


class AppUpdateThread(Thread):
    """Download and verify the latest yt-dlg, without installing it.

    The result is an AppUpdateReady or an UpdateFailed event.

    """

    def __init__(self, emit: EventSink):
        super().__init__(name="AppUpdate", daemon=True)
        self._emit = emit
        self._cancelled = threading.Event()
        self.start()

    def cancel(self) -> None:
        """Ask the thread to stop as soon as possible."""
        self._cancelled.set()

    def _download(self, executable: Path) -> StagedUpdate:
        # Never replace the file of a package, whoever has asked for it
        if get_install_type(executable) is not InstallType.STANDALONE:
            raise BinaryError(_("Update it with your package manager"))

        release = fetch_latest_release(__githubrepo__)
        tag: str = release["tag_name"]
        name = get_asset_name() or executable.name

        if not is_newer(tag):
            raise BinaryError(_("The latest release does not have {0}"), name)

        url, sha256 = get_release_asset(release, name)
        path = get_staged_path(executable)
        download(
            url,
            path,
            report_progress(self._emit, Component.APP),
            self._cancelled.is_set,
        )
        verify_sha256(path, sha256)
        make_executable(path)
        return StagedUpdate(tag.lstrip("v"), path, sha256, executable)

    def run(self) -> None:
        self._emit(UpdateStarted(Component.APP))
        executable = get_executable()

        try:
            update = self._download(executable)
        except ERRORS as error:
            with contextlib.suppress(OSError):
                get_staged_path(executable).unlink()

            self._emit(UpdateFailed(Component.APP, get_message(error)))
        else:
            self._emit(AppUpdateReady(update))
