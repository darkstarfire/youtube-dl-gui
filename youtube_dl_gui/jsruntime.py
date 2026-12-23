"""yt-dlg module to find the JavaScript runtime used by yt-dlp.

This module does not depend on wx.

yt-dlp needs a runtime to get all the formats of YouTube, but it only looks
for Deno. The other ones must be enabled in the command line options.
See: https://github.com/yt-dlp/yt-dlp/wiki/EJS

"""
from __future__ import annotations

import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from .ffmpegmanager import MACOS_EXTRA_PATHS
from .utils import IS_WINDOWS

OPTION = "--js-runtimes"
DISABLE_OPTION = "--no-js-runtimes"

# Name for yt-dlp and name of the binary, in the order of priority of yt-dlp
RUNTIMES = (("deno", "deno"), ("node", "node"), ("quickjs", "qjs"), ("bun", "bun"))

# The first run can be slow, e.g. an antivirus that scans the binary
HELP_TIMEOUT = 30
_HELP_LOCK = Lock()


def find_js_runtime() -> str:
    """Return the value for the --js-runtimes option.

    Returns:
        Empty string if there is no runtime or if yt-dlp can find it by itself.

    """
    for name, binary in RUNTIMES:
        path = shutil.which(binary)

        if path:
            return "" if name == "deno" else f"{name}:{path}"

        if sys.platform == "darwin":
            # The apps launched from Finder don't have the PATH of the user's shell
            path = shutil.which(binary, path=":".join(MACOS_EXTRA_PATHS))

            if path:
                return f"{name}:{path}"

    return ""


@lru_cache(maxsize=8)
def _has_option(backend: str, _modified: int) -> bool:
    kwargs: dict[str, Any] = {}

    if IS_WINDOWS:
        # Hide subprocess window
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        process = subprocess.run(
            [backend, "--ignore-config", "--help"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=HELP_TIMEOUT,
            **kwargs,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False

    return OPTION.encode() in process.stdout


def supports_js_runtimes(backend: Path) -> bool:
    """Return True if the CLI Backend has the option.

    youtube-dl and the old versions of yt-dlp fail with unknown options. The
    result is remembered until the CLI Backend is updated.
    """
    try:
        # Several previews can start at the same time, only one runs the process
        with _HELP_LOCK:
            return _has_option(str(backend), backend.stat().st_mtime_ns)
    except OSError:
        return False


def get_js_runtime_options(backend: Path) -> list[str]:
    """Return the options that the CLI Backend needs to use the runtime."""
    runtime = find_js_runtime()

    return [OPTION, runtime] if runtime and supports_js_runtimes(backend) else []


def add_js_runtime(options: list[str], runtime_options: list[str]) -> list[str]:
    """Return the options with the runtime. The ones set by the user have priority."""
    if any(option.split("=", 1)[0] in (OPTION, DISABLE_OPTION) for option in options):
        return options

    return [*options, *runtime_options]
