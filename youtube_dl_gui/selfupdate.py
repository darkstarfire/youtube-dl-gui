"""yt-dlg module to find the new versions of yt-dlg and to install them.

Only a standalone executable, downloaded by the user from the GitHub releases, can
be replaced. Everything else (packages of the distributions, wheels, installers,
the source code) belongs to other program and the user is only notified.

The executable is not replaced while yt-dlg is running: PyInstaller reads the
modules from it when they are imported. The new one is downloaded next to it, and
install_update() must be called just before the end of the process.

If the user wants to restart, start_update_helper() runs the same executable without
windows, see the relauncher module. It calls finish_update(): wait for the end of the
previous process, replace the executable and open the new version.

This module does not depend on wx, the threads emit the events of the events module.

"""
from __future__ import annotations

import contextlib
import ctypes
import os
import re
import subprocess
import sys
import threading
import time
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
from .ffmpegmanager import get_platform
from .info import __appname__, __githubrepo__, __githuburl__
from .models import StagedUpdate
from .updatemanager import get_message, report_progress
from .utils import IS_WINDOWS, _
from .version import __version__

VERSION_RE = re.compile(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)")

# Files of the releases, see .github/workflows/release.yml
ASSETS = {
    ("linux", "x86_64"): "yt-dlg",
    ("linux", "x86"): "yt-dlg_x86",
    ("windows", "x86_64"): "yt-dlg.exe",
    ("windows", "x86"): "yt-dlg_x86.exe",
}

# Directories of the package managers. /usr/local belongs to the administrator
SYSTEM_DIRS = ("/usr", "/bin", "/sbin", "/opt", "/snap", "/app", "/nix", "/gnu")
LOCAL_DIR = Path("/usr/local")

# Errors caused by the network or by unexpected data
ERRORS = (BinaryError, OSError, ValueError, KeyError, TypeError, AttributeError)

# First argument of the helper process, see start_update_helper()
FINISH_UPDATE_OPTION = "--finish-update"
# Seconds to wait for the end of the previous process
EXIT_TIMEOUT = 60.0
# If the new version ends with an error before these seconds, it could not be opened
OPEN_TIMEOUT = 5.0
# An antivirus can lock the new executable for a while
INSTALL_ATTEMPTS = 10
INSTALL_WAIT = 0.5

# Values of the Windows API
SYNCHRONIZE = 0x00100000
WAIT_TIMEOUT = 0x00000102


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
    """Return the file of the releases like this executable, if there is one."""
    system, architecture = get_platform()

    # The architecture is the one of the system, and it can also open the executables of
    # 32 bits. They are only replaced with other ones of 32 bits
    if architecture == "x86_64" and sys.maxsize <= 2**32:
        architecture = "x86"

    return ASSETS.get((system, architecture))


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


def get_open_error(update: StagedUpdate) -> BinaryError:
    """Return the error for a new version that is installed, but not open."""
    return BinaryError(
        _("{0} was installed, but it could not be opened.\nOpen it manually: {1}"),
        f"{__appname__} {update.version}",
        update.executable,
    )


def get_install_error(update: StagedUpdate, error: Exception) -> BinaryError:
    """Return the error for a new version that could not be installed."""
    return BinaryError(
        _(
            "{0} could not be installed: {1}\n"
            "Open yt-dlg manually, it is still the previous version."
        ),
        f"{__appname__} {update.version}",
        get_message(error),
    )


def start_process(command: list[str]) -> subprocess.Popen:
    """Start a yt-dlg that does not depend on this process."""
    kwargs: dict[str, Any] = {}

    if IS_WINDOWS:
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    else:
        kwargs["start_new_session"] = True

    return subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        # PyInstaller 6 would use the temporary directory of this process, and it's
        # deleted when this process ends
        env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"},
        **kwargs,
    )


def start_update_helper(update: StagedUpdate, language: str) -> None:
    """Start the process that will call finish_update().

    It's the current version, so it always understands these arguments. Call it just
    before the end of this process.

    Args:
        language: Language of the error messages, e.g. "pt_BR".

    Raises:
        OSError: If it's not possible to start it.

    """
    start_process(
        [
            str(update.executable),
            FINISH_UPDATE_OPTION,
            str(os.getpid()),
            update.version,
            update.sha256,
            language,
        ]
    )


def _wait_for_exit_windows(pid: int, timeout: float) -> bool:
    kernel32 = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)

    if not handle:
        return True  # It has already finished

    try:
        result = kernel32.WaitForSingleObject(handle, int(timeout * 1000))
    finally:
        kernel32.CloseHandle(handle)

    return result != WAIT_TIMEOUT


def _is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        # Without permission it's a process of other user: the identifier was reused
        return False

    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as file:
            # The name of the process is between parentheses, and then its state
            return file.read().rpartition(")")[2].split()[0] not in ("Z", "X")
    except (OSError, IndexError):
        return True


def wait_for_exit(pid: int, timeout: float = EXIT_TIMEOUT) -> bool:
    """Wait for the end of a process. Return False if it's still running."""
    if IS_WINDOWS:
        return _wait_for_exit_windows(pid, timeout)

    end = time.monotonic() + timeout

    while _is_running(pid):
        if time.monotonic() >= end:
            return False

        time.sleep(0.1)

    return True


def _install_after_exit(update: StagedUpdate, pid: int) -> None:
    # The arguments can come from anywhere, never replace the file of a package
    if get_install_type(update.executable) is not InstallType.STANDALONE:
        raise BinaryError(_("Update it with your package manager"))

    if not wait_for_exit(pid):
        raise BinaryError(_("The previous yt-dlg is still running"))

    for attempt in range(1, INSTALL_ATTEMPTS + 1):
        try:
            install_update(update)
            return
        except PermissionError:
            if attempt == INSTALL_ATTEMPTS:
                raise

        time.sleep(INSTALL_WAIT)


def finish_update(pid: int, version: str, sha256: str) -> None:
    """Install the new version when the previous process ends, and open it.

    It's only opened if it was installed, and without arguments: a failed update is
    never repeated until the user asks for it.

    Args:
        pid: The process that has called start_update_helper().

    Raises:
        BinaryError: With the message for the user, who has to open yt-dlg.

    """
    executable = get_executable()
    update = StagedUpdate(version, get_staged_path(executable), sha256, executable)

    try:
        _install_after_exit(update, pid)
    except (BinaryError, OSError) as error:
        raise get_install_error(update, error) from error

    # Nothing else can be imported from here, this process has other executable
    try:
        exit_code = start_process([str(executable)]).wait(OPEN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return  # It's running
    except OSError:
        exit_code = 1

    if exit_code:
        raise get_open_error(update)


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
