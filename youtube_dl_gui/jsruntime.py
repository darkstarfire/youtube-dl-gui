"""yt-dlg module to find the JavaScript runtime used by yt-dlp, and to install Deno.

This module does not depend on wx.

yt-dlp needs a runtime to get all the formats of YouTube, but it only looks
for Deno. The other ones must be enabled in the command line options.
See: https://github.com/yt-dlp/yt-dlp/wiki/EJS

"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from .binaries import (
    BinaryError,
    CancelHook,
    ProgressHook,
    download,
    extract_files,
    fetch_latest_release,
    get_release_asset,
    make_executable,
    temporary_directory,
    verify_sha256,
)
from .ffmpegmanager import MACOS_EXTRA_PATHS, UnsupportedPlatformError, get_platform
from .utils import IS_WINDOWS, _, get_data_path

OPTION = "--js-runtimes"
DISABLE_OPTION = "--no-js-runtimes"

DENO = "deno"
DENO_BIN = "deno.exe" if IS_WINDOWS else "deno"
DENO_REPOSITORY = "denoland/deno"
DENO_BUILDS = {
    ("windows", "x86_64"): "deno-x86_64-pc-windows-msvc.zip",
    ("windows", "arm64"): "deno-aarch64-pc-windows-msvc.zip",
    ("linux", "x86_64"): "deno-x86_64-unknown-linux-gnu.zip",
    ("linux", "arm64"): "deno-aarch64-unknown-linux-gnu.zip",
    ("darwin", "x86_64"): "deno-x86_64-apple-darwin.zip",
    ("darwin", "arm64"): "deno-aarch64-apple-darwin.zip",
}

# The first run can be slow, e.g. an antivirus that scans the binary
RUN_TIMEOUT = 30
_RUN_LOCK = Lock()


@dataclass(frozen=True)
class Runtime:
    """Runtime supported by yt-dlp.

    Attributes:
        name: Name for yt-dlp.

        binary: Name of the binary.

        minimum: Oldest version that yt-dlp accepts.

        version_option: Argument to print the version.

    """

    name: str
    binary: str
    minimum: tuple[int, ...]
    version_option: str = "--version"


# In the order of priority of yt-dlp, see yt_dlp/utils/_jsruntime.py
RUNTIMES = (
    Runtime(DENO, "deno", (2, 3, 0)),
    Runtime("node", "node", (22, 0, 0)),
    Runtime("quickjs", "qjs", (2023, 12, 9), "--help"),
    Runtime("bun", "bun", (1, 2, 11)),
)


@dataclass(frozen=True)
class JsRuntime:
    """Working runtime.

    Attributes:
        name: Name for yt-dlp.

        path: Path of the binary.

        version: Empty string if it's unknown.

        in_path: True if it was found in the PATH.

        is_managed: True if it was installed by yt-dlg.

    """

    name: str
    path: Path
    version: str = ""
    in_path: bool = False
    is_managed: bool = False

    @property
    def options(self) -> list[str]:
        """Options for yt-dlp. It's able to find by itself the Deno of the PATH."""
        if self.name == DENO and self.in_path:
            return []

        return [OPTION, f"{self.name}:{self.path}"]


def _run(command: list[str]) -> bytes | None:
    """Return the output of the command, None if it can't be executed."""
    kwargs: dict[str, Any] = {}

    if IS_WINDOWS:
        # Hide subprocess window
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=RUN_TIMEOUT,
            **kwargs,
        ).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=16)
def _get_version(runtime: Runtime, path: str, _modified: int) -> str | None:
    output = _run([path, runtime.version_option])

    if not output:
        return None

    text = output.decode("utf-8", "replace")
    match = re.search(r"\d+(?:[.-]\d+)+", text.split("\n", 1)[0])

    if match is None:
        # yt-dlp will decide it
        return ""

    version = tuple(int(number) for number in re.split("[.-]", match[0]))

    # The versions of QuickJS are dates, but the ones of QuickJS-ng are not
    if version < runtime.minimum and "QuickJS-ng" not in text:
        return None

    return match[0]


def _check(runtime: Runtime, path: str | None, **kwargs: bool) -> JsRuntime | None:
    """Return the runtime if it works and yt-dlp supports its version."""
    if not path:
        return None

    try:
        # Several previews can start at the same time, only one runs the process
        with _RUN_LOCK:
            version = _get_version(runtime, path, os.stat(path).st_mtime_ns)
    except OSError:
        return None

    if version is None:
        return None

    return JsRuntime(runtime.name, Path(path), version, **kwargs)


def get_managed_dir() -> Path:
    """Return the directory of the Deno installed by yt-dlg."""
    return Path(get_data_path()) / "deno"


def find_js_runtime(managed_dir: Path | None = None) -> JsRuntime | None:
    """Find a working runtime, in the order of priority of yt-dlp.

    The Deno of the system has priority over the one installed by yt-dlg.
    """
    for runtime in RUNTIMES:
        found = _check(runtime, shutil.which(runtime.binary), in_path=True)

        if found is None and sys.platform == "darwin":
            # The apps launched from Finder don't have the PATH of the user's shell
            path = shutil.which(runtime.binary, path=":".join(MACOS_EXTRA_PATHS))
            found = _check(runtime, path)

        if found is None and runtime.name == DENO:
            path = str((managed_dir or get_managed_dir()) / DENO_BIN)
            found = _check(runtime, path, is_managed=True)

        if found is not None:
            return found

    return None


@lru_cache(maxsize=8)
def _has_option(backend: str, _modified: int) -> bool:
    return OPTION.encode() in (_run([backend, "--ignore-config", "--help"]) or b"")


def supports_js_runtimes(backend: Path) -> bool:
    """Return True if the CLI Backend has the option.

    youtube-dl and the old versions of yt-dlp fail with unknown options. The
    result is remembered until the CLI Backend is updated.
    """
    try:
        with _RUN_LOCK:
            return _has_option(str(backend), backend.stat().st_mtime_ns)
    except OSError:
        return False


def get_js_runtime_options(backend: Path) -> list[str]:
    """Return the options that the CLI Backend needs to use the runtime."""
    runtime = find_js_runtime()
    options = runtime.options if runtime is not None else []

    return options if options and supports_js_runtimes(backend) else []


def has_js_runtime_option(options: list[str]) -> bool:
    """Return True if the user has selected the runtime in the options."""
    return any(
        option.split("=", 1)[0] in (OPTION, DISABLE_OPTION) for option in options
    )


def add_js_runtime(options: list[str], runtime_options: list[str]) -> list[str]:
    """Return the options with the runtime. The ones set by the user have priority."""
    if has_js_runtime_option(options):
        return options

    return [*options, *runtime_options]


def can_install_deno(system: str = "", machine: str = "") -> bool:
    """Return True if there are Deno builds for the system."""
    return get_platform(system, machine) in DENO_BUILDS


def is_deno_useful(runtime: JsRuntime | None) -> bool:
    """Return True if yt-dlp would use the Deno installed by yt-dlg.

    Args:
        runtime: The current one. The Deno of the system has priority.

    """
    return can_install_deno() and (
        runtime is None or runtime.name != DENO or runtime.is_managed
    )


def install_deno(
    managed_dir: Path | None = None,
    progress: ProgressHook | None = None,
    cancelled: CancelHook | None = None,
) -> JsRuntime:
    """Download and install the latest Deno, replacing the one installed by yt-dlg.

    The installed Deno is not touched until the new one has been downloaded,
    verified, extracted and executed.

    Raises:
        BinaryError: If there is any problem.

        ValueError, KeyError: If the answer of GitHub is not the expected one.

    """
    managed_dir = managed_dir or get_managed_dir()
    target = get_platform()

    if target not in DENO_BUILDS:
        raise UnsupportedPlatformError(
            _("There are no Deno builds for {0} {1}"), *target
        )

    filename = DENO_BUILDS[target]
    url, sha256 = get_release_asset(fetch_latest_release(DENO_REPOSITORY), filename)

    try:
        managed_dir.mkdir(parents=True, exist_ok=True)

        # Use the same filesystem in order to be able to move the file
        with temporary_directory(managed_dir) as temp_dir:
            archive = temp_dir / filename
            download(url, archive, progress, cancelled)
            verify_sha256(archive, sha256)
            (binary,) = extract_files(archive, (DENO_BIN,), temp_dir)
            make_executable(binary)
            runtime = _check(RUNTIMES[0], str(binary))

            if runtime is None:
                raise BinaryError(_("The downloaded Deno does not work on this system"))

            path = managed_dir / DENO_BIN
            os.replace(binary, path)
    except OSError as error:
        raise BinaryError(str(error)) from error

    return JsRuntime(DENO, path, runtime.version, is_managed=True)
