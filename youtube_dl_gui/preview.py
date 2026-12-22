"""yt-dlg module to load the title and the thumbnail of a link.

This module does not depend on wx. The result is a PreviewLoaded event. A
preview is optional, so the problems are not reported: there is no preview.

"""
from __future__ import annotations

import contextlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from threading import Event as Flag
from threading import Lock, Thread
from typing import Any
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from .downloaders import kill_process
from .events import EventSink, PreviewLoaded
from .jsruntime import add_js_runtime, get_js_runtime_options
from .models import Preview
from .utils import IS_WINDOWS, get_backend_path

INFO_TIMEOUT = 60
THUMBNAIL_TIMEOUT = 10
MAX_THUMBNAIL_BYTES = 4 * 1024**2
# A small file can need a lot of memory
MAX_THUMBNAIL_PIXELS = 4096 * 4096
# Width in pixels, enough for the HiDPI screens
THUMBNAIL_WIDTH = 320
THUMBNAIL_ATTEMPTS = 3
CHUNK_SIZE = 64 * 1024
USER_AGENT = "Mozilla/5.0"

# Extra arguments of the user needed to access the video, with their value
ACCESS_FLAGS = (
    "--cookies",
    "--cookies-from-browser",
    "--extractor-args",
    "--impersonate",
    "--js-runtimes",
)
ACCESS_OPTIONS = (
    ("proxy", "--proxy"),
    ("user_agent", "--user-agent"),
    ("referer", "--referer"),
    ("username", "-u"),
    ("password", "-p"),
    ("video_password", "--video-password"),
)


def is_url(text: str) -> bool:
    """Return True if it's possible to show a preview of the text."""
    if re.search(r"\s", text):
        return False

    try:
        parts = urlsplit(text)
        return parts.scheme.lower() in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def get_command(url: str, options: dict[str, Any]) -> list[str]:
    """Return the command which prints the information of the url as JSON."""
    backend = get_backend_path(options)
    # NOTE All of them are valid for youtube-dl and yt-dlp
    command = [
        "--dump-single-json",
        "--flat-playlist",
        "--playlist-items",
        "1",
        "--no-warnings",
    ]

    if options.get("ignore_config"):
        command.append("--ignore-config")

    for name, flag in ACCESS_OPTIONS:
        if options.get(name):
            command.extend((flag, options[name]))

    extra = options.get("cmd_args", "").split()

    for index, argument in enumerate(extra):
        if argument in ACCESS_FLAGS and index + 1 < len(extra):
            command.extend((argument, extra[index + 1].strip("\"'")))
        elif argument.split("=", 1)[0] in ACCESS_FLAGS and "=" in argument:
            command.append(argument)
        elif argument == "--no-js-runtimes":
            command.append(argument)

    command = add_js_runtime(command, get_js_runtime_options(backend))

    return [str(backend), *command, "--", url]


def get_thumbnail_urls(info: dict[str, Any]) -> list[str]:
    """Return the urls of the thumbnails, the most suitable ones first."""
    thumbnails = [
        (item["url"], item.get("width"))
        for item in info.get("thumbnails") or []
        if isinstance(item, dict) and isinstance(item.get("url"), str)
    ]

    if isinstance(info.get("thumbnail"), str):
        thumbnails.append((info["thumbnail"], None))

    def get_key(thumbnail: tuple[str, Any]) -> tuple:
        url, width = thumbnail
        # wxPython 4.2 does not support WebP
        is_webp = ".webp" in url.lower()

        if not isinstance(width, (int, float)) or width <= 0:
            return is_webp, 1, 0

        # The smallest one with enough quality, or else the biggest one
        return (is_webp, 0, width) if width >= THUMBNAIL_WIDTH else (is_webp, 2, -width)

    urls = [url for url, _width in sorted(thumbnails, key=get_key) if is_url(url)]

    return list(dict.fromkeys(urls))


def get_image_size(data: bytes) -> tuple[int, int] | None:
    """Return the size of a PNG, GIF, JPEG or WebP image, None if it's not valid."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return width, height

    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        width, height = struct.unpack("<HH", data[6:10])
        return width, height

    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        if data[12:16] == b"VP8 ":
            width, height = struct.unpack("<HH", data[26:30])
            return width & 0x3FFF, height & 0x3FFF
        if data[12:16] == b"VP8L":
            bits = int.from_bytes(data[21:25], "little")
            return (bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1
        if data[12:16] == b"VP8X":
            width = int.from_bytes(data[24:27], "little") + 1
            return width, int.from_bytes(data[27:30], "little") + 1

    if data.startswith(b"\xff\xd8"):
        position = 2

        while position + 9 <= len(data) and data[position] == 0xFF:
            marker = data[position + 1]

            if marker == 0xFF:  # Padding
                position += 1
                continue

            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                height, width = struct.unpack(">HH", data[position + 5 : position + 9])
                return width, height

            position += 2 + int.from_bytes(data[position + 2 : position + 4], "big")

    return None


def parse_info(url: str, info: dict[str, Any]) -> Preview | None:
    """Return the preview, without the thumbnail, or None if there is no title."""

    def get_text(name: str) -> str:
        value = info.get(name)
        return " ".join(value.split()) if isinstance(value, str) else ""

    def get_number(name: str) -> int | None:
        value = info.get(name)
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        return int(value) if is_number and value > 0 else None  # type: ignore

    title = get_text("title")

    if not title:
        return None

    return Preview(
        url=url,
        title=title,
        uploader=get_text("uploader") or get_text("channel"),
        duration=get_number("duration"),
        is_playlist=info.get("_type") in ("playlist", "multi_video"),
        playlist_count=get_number("playlist_count"),
    )


class PreviewThread(Thread):
    """Load only one preview.

    Args:
        request_id, url: Values for the PreviewLoaded event.

        options: Options of yt-dlg. They are copied.

        directory: Where to save the thumbnail.

        emit: Receiver of the event. It's not called after cancel().

    """

    def __init__(
        self,
        request_id: int,
        url: str,
        options: dict[str, Any],
        directory: Path,
        emit: EventSink,
    ):
        super().__init__(name="Preview", daemon=True)
        self.request_id = request_id
        self.url = url
        self._options = dict(options)
        self._directory = directory
        self._emit = emit
        self._cancelled = Flag()
        self._lock = Lock()
        self._proc: subprocess.Popen | None = None
        self.start()

    def cancel(self, force: bool = False) -> None:
        """Ignore the result.

        On Windows the process is only killed if force is True: when the
        standalone yt-dlp is killed it does not delete its temporary files.
        """
        self._cancelled.set()

        with self._lock:
            if self._proc is not None and (force or not IS_WINDOWS):
                kill_process(self._proc)

    def run(self) -> None:
        preview = None

        try:
            preview = self._load()
        except Exception:  # pylint: disable=broad-except
            # The data comes from the network: whatever happens, no preview
            preview = None

        if not self._cancelled.is_set():
            self._emit(PreviewLoaded(self.request_id, self.url, preview))

    def _load(self) -> Preview | None:
        info = json.loads(self._run_backend(get_command(self.url, self._options)))
        preview = parse_info(self.url, info)

        if preview is None:
            return None

        for url in get_thumbnail_urls(info)[:THUMBNAIL_ATTEMPTS]:
            if self._cancelled.is_set():
                break

            with contextlib.suppress(Exception):
                data = self._download(url)
                size = get_image_size(data)

                if size and 0 < size[0] * size[1] <= MAX_THUMBNAIL_PIXELS:
                    path = self._directory / str(self.request_id)
                    path.write_bytes(data)
                    return preview.with_thumbnail(path)

        return preview

    def _run_backend(self, command: list[str]) -> bytes:
        kwargs: dict[str, Any] = {}

        if IS_WINDOWS:
            # Hide subprocess window
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["start_new_session"] = True

        with self._lock:
            if self._cancelled.is_set():
                return b""

            self._proc = proc = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )

        try:
            return proc.communicate(timeout=INFO_TIMEOUT)[0]
        except subprocess.TimeoutExpired:
            kill_process(proc)
            return proc.communicate()[0]
        finally:
            with self._lock:
                self._proc = None

    def _download(self, url: str) -> bytes:
        proxy = self._options.get("proxy", "")

        if proxy and not proxy.lower().startswith(("http://", "https://")):
            # urllib does not support SOCKS. Never bypass the proxy
            raise ValueError("Unsupported proxy")

        opener = build_opener(
            *([ProxyHandler({"http": proxy, "https": proxy})] if proxy else [])
        )
        headers = {"User-Agent": self._options.get("user_agent") or USER_AGENT}
        data = b""

        with opener.open(
            Request(url, headers=headers), timeout=THUMBNAIL_TIMEOUT
        ) as response:
            for chunk in iter(lambda: response.read(CHUNK_SIZE), b""):
                data += chunk

                if self._cancelled.is_set() or len(data) > MAX_THUMBNAIL_BYTES:
                    raise ValueError("Cancelled or too big")

        return data


class PreviewLoader:
    """Load the previews, only the last request is valid.

    The previews are remembered until close(). It must always be used from the
    same thread.

    """

    MAX_PREVIEWS = 20

    def __init__(self, emit: EventSink):
        self._emit = emit
        self._directory: Path | None = None
        self._previews: dict[str, Preview] = {}
        self._thread: PreviewThread | None = None
        self._request_id = 0

    def request(self, url: str, options: dict[str, Any]) -> None:
        """Cancel the previous request and load the preview of the url."""
        self.cancel()

        if url in self._previews:
            self._emit(PreviewLoaded(self._request_id, url, self._previews[url]))
            return

        if self._directory is None:
            self._directory = Path(tempfile.mkdtemp(prefix="yt-dlg-preview-"))

        self._thread = PreviewThread(
            self._request_id, url, options, self._directory, self._emit
        )

    def cancel(self, force: bool = False) -> None:
        """Forget the current request.

        Args:
            force: Wait until the CLI Backend is not running.

        """
        self._request_id += 1

        if self._thread is not None:
            self._thread.cancel(force)

            if force:
                self._thread.join(2)

            self._thread = None

    def accept(self, event: PreviewLoaded) -> bool:
        """Remember the preview. Returns False if the event is obsolete."""
        if event.request_id != self._request_id:
            return False

        self._thread = None

        if event.preview is not None:
            self._previews[event.url] = event.preview

            if len(self._previews) > self.MAX_PREVIEWS:
                oldest = self._previews.pop(next(iter(self._previews)))

                if oldest.thumbnail is not None:
                    with contextlib.suppress(OSError):
                        oldest.thumbnail.unlink()

        return True

    def close(self) -> None:
        """Cancel the request and delete the thumbnails."""
        self.cancel(force=True)
        self._previews.clear()

        if self._directory is not None:
            shutil.rmtree(self._directory, ignore_errors=True)
            self._directory = None
