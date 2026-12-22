"""yt-dlg module with the presets for the format of the downloads.

The filters are valid for both CLI Backends, youtube-dl and yt-dlp.

"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .formats import FORMATS

BEST = "best"
CUSTOM = "custom"


@dataclass(frozen=True)
class Preset:
    """Values for the options used by the OptionsParser.

    Attributes:
        needs_ffmpeg: True if the preset does not work without FFmpeg. The
            rest of them have less quality.

    """

    video_format: str = "0"
    audio_format: str = ""
    to_audio: bool = False
    needs_ffmpeg: bool = False


def _limit_height(height: int) -> str:
    return (
        f"bestvideo[height<={height}]+bestaudio/best[height<={height}]"
        # Sites that don't report the height
        "/best"
    )


# The custom preset uses the options selected by the user
PRESETS: dict[str, Preset | None] = {
    BEST: Preset(),
    "1080p": Preset(video_format=_limit_height(1080)),
    "720p": Preset(video_format=_limit_height(720)),
    "mp3": Preset("bestaudio/best", "mp3", needs_ffmpeg=True),
    "audio": Preset("bestaudio/best", to_audio=True, needs_ffmpeg=True),
    CUSTOM: None,
}


def apply_preset(options: dict[str, Any]) -> None:
    """Replace the format options with the values of the selected preset."""
    preset = PRESETS.get(options.get("preset", CUSTOM))

    if preset is not None:
        options["video_format"] = preset.video_format
        options["second_video_format"] = "0"
        options["audio_format"] = preset.audio_format
        options["to_audio"] = preset.to_audio


def needs_ffmpeg(options: dict[str, Any]) -> bool:
    """Return True if the downloads will fail without FFmpeg."""
    preset = PRESETS.get(options.get("preset", CUSTOM))

    if preset is None:
        return bool(options.get("audio_format") or options.get("to_audio"))

    return preset.needs_ffmpeg


def migrate_format(options: dict[str, Any]) -> str:
    """Return the preset for the options saved before the presets existed."""
    selected_format = options.get("selected_format", "0")

    if options.get("to_audio") is True:
        return CUSTOM

    if selected_format == "mp3":
        return "mp3"

    return CUSTOM if selected_format != "0" and selected_format in FORMATS else BEST
