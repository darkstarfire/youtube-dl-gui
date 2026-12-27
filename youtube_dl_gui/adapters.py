"""yt-dlg module that knows the differences between the CLI Backends."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .models import DownloadResult, DownloadState, DownloadUpdate
from .utils import to_bytes

STATES = {
    "Pre Processing": DownloadState.PREPARING,
    "Downloading": DownloadState.DOWNLOADING,
    "Post Processing": DownloadState.PROCESSING,
    # The process is still running, it may have more files
    "Already Downloaded": DownloadState.DOWNLOADING,
    "Filesize Abort": DownloadState.DOWNLOADING,
}
RESULTS = {
    "Already Downloaded": DownloadResult.ALREADY_DOWNLOADED,
    "Filesize Abort": DownloadResult.FILESIZE_ABORT,
}

SIZE_RE = re.compile(r"^~?(\d+(?:\.\d+)?(?:[KMGTPEZY]i)?B)(?:/s)?$")
ETA_RE = re.compile(r"^(?:(?:(\d+):)?(\d+):)?(\d+)$")


def parse_percent(text: str) -> float | None:
    try:
        return min(float(text.rstrip("%")), 100.0)
    except ValueError:
        return None


def parse_size(text: str) -> float | None:
    """Convert "~1.00MiB" or "1.00MiB/s" to bytes."""
    match = SIZE_RE.match(text)
    return to_bytes(match[1]) if match else None


def parse_eta(text: str) -> int | None:
    """Convert "01:02:03" to seconds."""
    match = ETA_RE.match(text)

    if match is None:
        return None

    hours, minutes, seconds = (int(group or 0) for group in match.groups())
    return hours * 3600 + minutes * 60 + seconds


class BackendAdapter:
    """Adapter for youtube-dl. The progress is extracted from its messages."""

    def get_options(self) -> list[str]:
        """Return the options needed to be able to parse the output."""
        return []

    def parse(self, line: str) -> DownloadUpdate:
        """Convert a line of the stdout."""
        # Avoid circular import
        from .downloaders import extract_data

        data = extract_data(line)
        filesize = parse_size(data.get("filesize", ""))
        index = data.get("playlist_index")

        return DownloadUpdate(
            state=STATES.get(data.get("status", "")),
            result=RESULTS.get(data.get("status", "")),
            progress=parse_percent(data.get("percent", "")),
            filesize=None if filesize is None else int(filesize),
            speed=parse_size(data.get("speed", "")),
            eta=parse_eta(data.get("eta", "")),
            path=data.get("path"),
            filename=data.get("filename"),
            extension=data.get("extension"),
            playlist_index=int(index) if index else None,
            playlist_size=int(data["playlist_size"]) if index else None,
        )


class YtdlpAdapter(BackendAdapter):
    """Adapter for yt-dlp. The progress is reported as JSON."""

    TAG = "[yt-dlg] "
    TEMPLATE = (
        f"download:{TAG}%(progress.{{status,downloaded_bytes,"
        "total_bytes,total_bytes_estimate,speed,eta})j"
    )

    def get_options(self) -> list[str]:
        return ["--progress-template", self.TEMPLATE]

    def parse(self, line: str) -> DownloadUpdate:
        if not line.startswith(self.TAG):
            return super().parse(line)

        try:
            progress: dict[str, Any] = json.loads(line[len(self.TAG) :])
        except ValueError:
            return DownloadUpdate()

        filesize = progress.get("total_bytes") or progress.get("total_bytes_estimate")
        percent: float | None = None

        if progress.get("status") == "finished":
            percent = 100.0
        elif filesize:
            downloaded = progress.get("downloaded_bytes") or 0
            percent = min(downloaded * 100 / filesize, 100.0)

        eta = progress.get("eta")

        return DownloadUpdate(
            state=DownloadState.DOWNLOADING,
            progress=percent,
            filesize=int(filesize) if filesize else None,
            speed=progress.get("speed"),
            eta=None if eta is None else int(eta),
        )


def get_adapter(backend_path: str) -> BackendAdapter:
    """Return the adapter for the given CLI Backend."""
    return YtdlpAdapter() if "yt-dlp" in Path(backend_path).name else BackendAdapter()
