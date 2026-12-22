"""yt-dlg module with the presets for the format of the downloads.

The filters are valid for both CLI Backends, youtube-dl and yt-dlp.

"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .formats import FORMATS

ANDROID = "android_video"
DESKTOP_1080P = "desktop_1080p"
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


def _prefer_h264(height: int, prefer_mp4: bool) -> str:
    """Return a filter which prefers MP4 files with H.264 and AAC.

    Only the fields and the operators of youtube-dl are used, yt-dlp has more.
    A field with an unknown value does not match, unless the operator has a "?".

    Args:
        height: Maximum height, or maximum width of the vertical videos.

        prefer_mp4: If there is no separate H.264 video use any MP4 file before
            other formats with more quality.

    """
    limits = (f"[width<={height}][height>{height}]", f"[height<={height}]")
    h264_aac = [f"bestvideo[vcodec^=avc1]{x}+bestaudio[acodec^=mp4a]" for x in limits]
    h264 = [f"bestvideo[vcodec^=avc1]{limit}+bestaudio" for limit in limits]
    # Video and audio in the same file, some sites use other name for the codec
    single_file = [
        f"best[ext=mp4][vcodec^={codec}]{limit}"
        for codec in ("avc1", "h264")
        for limit in limits
    ]
    single_file.append(f"best[ext=mp4][height<=?{height}]")
    any_codec = [
        f"bestvideo{limits[0]}+bestaudio",
        f"bestvideo[height<=?{height}]+bestaudio",
    ]
    rest = (
        [*single_file, *h264, *any_codec]
        if prefer_mp4
        else [*h264, *any_codec, *single_file]
    )

    return "/".join([*h264_aac, *rest, f"best[height<=?{height}]", "best"])


# The custom preset uses the options selected by the user
PRESETS: dict[str, Preset | None] = {
    # All the Android devices can play H.264 with 720p, most of them have more
    # resolution but it's not guaranteed
    ANDROID: Preset(video_format=_prefer_h264(720, True), needs_ffmpeg=True),
    DESKTOP_1080P: Preset(video_format=_prefer_h264(1080, False), needs_ffmpeg=True),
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
