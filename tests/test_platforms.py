"""Simulate Windows, macOS and Linux, no matter where the tests are running."""

import hashlib
import json
import os
import subprocess
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase, create_tar, create_zip
from youtube_dl_gui import binaries, ffmpegmanager, updatemanager, utils
from youtube_dl_gui.events import Component, UpdateFailed, UpdateSucceeded
from youtube_dl_gui.ffmpegmanager import FFmpegLocation
from youtube_dl_gui.utils import YTDLP_BIN

SYSTEMS = {"win32": "Windows", "darwin": "Darwin", "linux": "Linux"}
RELEASE_URL = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
GOOD = b"good"


class Platform(ExitStack):
    """Computer with an empty home directory and without any binary."""

    def __init__(self, name: str, root: Path):
        super().__init__()
        self.name = name
        self.extension = ".exe" if name == "win32" else ""
        self.home = root / name
        self.home.mkdir()
        self.which = {}
        self.executables = set()
        # Every requested url
        self.requests = []
        self.responses = {}

    def __enter__(self):
        super().__enter__()
        is_windows = self.name == "win32"
        environ = {
            "LOCALAPPDATA": str(self.home / "Local"),
            "XDG_DATA_HOME": str(self.home / "xdg"),
        }

        for patcher in (
            mock.patch.object(sys, "platform", self.name),
            mock.patch.object(ffmpegmanager.platform, "system", self._get_system),
            mock.patch.object(ffmpegmanager.platform, "machine", lambda: "x86_64"),
            mock.patch.object(ffmpegmanager.shutil, "which", self.which.get),
            mock.patch.object(ffmpegmanager, "is_working", self._is_working),
            mock.patch.object(
                ffmpegmanager, "MACOS_EXTRA_PATHS", (self.home / "brew",)
            ),
            mock.patch.object(ffmpegmanager, "FFMPEG_BIN", f"ffmpeg{self.extension}"),
            mock.patch.object(ffmpegmanager, "FFPROBE_BIN", f"ffprobe{self.extension}"),
            mock.patch.object(utils, "IS_WINDOWS", is_windows),
            mock.patch.object(binaries, "IS_WINDOWS", is_windows),
            mock.patch.object(ffmpegmanager, "IS_WINDOWS", is_windows),
            mock.patch.object(binaries, "urlopen", self._urlopen),
            mock.patch.object(Path, "home", return_value=self.home),
            mock.patch.object(Path, "chmod", autospec=True, side_effect=self._chmod),
            mock.patch.dict(os.environ, environ),
        ):
            self.enter_context(patcher)
        return self

    def _get_system(self) -> str:
        return SYSTEMS[self.name]

    def _is_working(self, path: Path) -> bool:
        return path.is_file() and path.read_bytes().startswith(GOOD)

    def _chmod(self, path: Path, mode: int, **_kwargs) -> None:
        self.executables.add((path.name, mode))

    def _urlopen(self, request, timeout):
        url = request.full_url
        self.requests.append(url)
        if url not in self.responses:
            raise OSError("offline")
        return FakeResponse(*self.responses[url])

    @property
    def managed(self) -> Path:
        return ffmpegmanager.get_managed_dir()

    def create(self, directory: Path, content: bytes = GOOD) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        for name in ("ffmpeg", "ffprobe"):
            (directory / f"{name}{self.extension}").write_bytes(content)
        return directory / f"ffmpeg{self.extension}"

    def create_in_path(self, content: bytes = GOOD) -> Path:
        ffmpeg = self.create(self.home / "bin", content)
        ffprobe = ffmpeg.with_name(f"ffprobe{self.extension}")
        self.which.update(ffmpeg=str(ffmpeg), ffprobe=str(ffprobe))
        return ffmpeg

    def publish_ffmpeg(self, prefix: str = "", checksum: str = "") -> None:
        for archive in ffmpegmanager.get_archives():
            create = create_zip if archive.name.endswith(".zip") else create_tar
            files = {f"{prefix}{name}": GOOD + b" new" for name in archive.filenames}
            data = create(self.home / "published", files).read_bytes()
            sha256 = checksum or hashlib.sha256(data).hexdigest()
            final_url = f"https://cdn/{archive.name}"
            self.responses[archive.url] = (data, final_url)
            self.responses[archive.checksum_url or f"{final_url}.sha256"] = (
                f"{sha256}  {archive.name}\n".encode(),
                "https://cdn/sums",
            )

    def publish_backend(self, checksum: str = "") -> None:
        sha256 = checksum or hashlib.sha256(b"new").hexdigest()
        asset = {
            "name": YTDLP_BIN,
            "digest": f"sha256:{sha256}",
            "browser_download_url": "https://cdn/backend",
        }
        release = json.dumps({"assets": [asset]}).encode()
        self.responses[RELEASE_URL] = (release, RELEASE_URL)
        self.responses["https://cdn/backend"] = (b"new", "https://cdn/backend")


class PlatformTestCase(TempDirTestCase):
    def platforms(self):
        for name in SYSTEMS:
            with self.subTest(platform=name), Platform(name, self.path) as platform:
                yield platform


class TestFindFFmpeg(PlatformTestCase):
    def test_data_directory(self):
        directories = {
            "win32": Path("Local"),
            "darwin": Path("Library", "Application Support"),
            "linux": Path("xdg"),
        }
        for platform in self.platforms():
            self.assertEqual(
                platform.managed,
                platform.home / directories[platform.name] / "yt-dlg" / "ffmpeg",
            )

    def test_priority(self):
        for platform in self.platforms():
            find = ffmpegmanager.find_ffmpeg
            self.assertIsNone(find())

            managed = platform.create(platform.managed)
            self.assertEqual(find(), FFmpegLocation(managed, "managed"))

            if platform.name == "darwin":
                brew = platform.create(platform.home / "brew")
                self.assertEqual(find(), FFmpegLocation(brew, "system"))

            system = platform.create_in_path()
            self.assertEqual(find(), FFmpegLocation(system, "system", True))

            configured = platform.create(platform.home / "my ffmpeg")
            expected = FFmpegLocation(configured, "configured")
            self.assertEqual(find(str(configured)), expected)
            self.assertEqual(find(str(configured.parent)), expected)

            # Finding a binary never needs the network
            self.assertEqual(platform.requests, [])

    def test_broken_binaries_are_skipped(self):
        for platform in self.platforms():
            configured = platform.create(platform.home / "configured", b"broken")
            platform.create_in_path(b"broken")
            managed = platform.create(platform.managed)
            self.assertEqual(
                ffmpegmanager.find_ffmpeg(str(configured)),
                FFmpegLocation(managed, "managed"),
            )


class TestProvisioning(PlatformTestCase):
    def update(self, platform: Platform, configured: str = "", **kwargs) -> list:
        self.backend = platform.home / YTDLP_BIN
        options = {
            "youtubedl_path": str(platform.home),
            "cli_backend": YTDLP_BIN,
            "ffmpeg_path": configured,
        }
        events = []
        thread = updatemanager.UpdateThread(
            mock.Mock(options=options), events.append, **kwargs
        )
        thread.join(20)
        self.assertFalse(thread.is_alive())
        return events

    def test_backend_update_does_not_download_a_valid_ffmpeg(self):
        for source in ("configured", "system", "managed"):
            for name in SYSTEMS:
                root = self.path / source
                root.mkdir(exist_ok=True)
                with self.subTest(platform=name, source=source), Platform(
                    name, root
                ) as platform:
                    platform.publish_backend()
                    platform.publish_ffmpeg()
                    configured = ""

                    if source == "configured":
                        configured = str(platform.create(platform.home / "own"))
                    elif source == "system":
                        platform.create_in_path()
                    else:
                        platform.create(platform.managed)

                    events = self.update(platform, configured, install_ffmpeg=True)
                    self.assertIn(UpdateSucceeded(Component.BACKEND, YTDLP_BIN), events)
                    self.assertEqual(self.backend.read_bytes(), b"new")
                    self.assertEqual(
                        platform.requests, [RELEASE_URL, "https://cdn/backend"]
                    )

    def test_missing_ffmpeg_is_installed(self):
        for platform in self.platforms():
            platform.publish_ffmpeg()
            events = self.update(platform, update_backend=False, install_ffmpeg=True)
            self.assertIn(UpdateSucceeded(Component.FFMPEG), events)

            location = ffmpegmanager.find_ffmpeg()
            self.assertEqual(location.source, "managed")
            self.assertEqual(location.ffmpeg.parent, platform.managed)
            self.assertEqual(location.ffmpeg.read_bytes(), GOOD + b" new")

            # Windows does not have the permission to execute
            names = set() if platform.extension else {"ffmpeg", "ffprobe"}
            self.assertEqual(platform.executables, {(name, 0o755) for name in names})

    def test_invalid_downloads_keep_the_current_binaries(self):
        for platform in self.platforms():
            current = platform.create(platform.managed, GOOD + b" old")
            backend = platform.home / YTDLP_BIN
            backend.write_bytes(b"old")

            for kwargs in ({"checksum": "0" * 64}, {"prefix": "../"}):
                platform.publish_ffmpeg(**kwargs)
                events = self.update(
                    platform, update_backend=False, reinstall_ffmpeg=True
                )
                self.assertTrue(any(isinstance(e, UpdateFailed) for e in events))
                self.assertEqual(current.read_bytes(), GOOD + b" old")
                # Nothing was extracted out of the temporary directory
                self.assertEqual(
                    list(platform.managed.parent.iterdir()), [platform.managed]
                )

            platform.publish_backend("0" * 64)
            events = self.update(platform)
            self.assertTrue(any(isinstance(e, UpdateFailed) for e in events))
            self.assertEqual(backend.read_bytes(), b"old")


class TestDisplayBackend(unittest.TestCase):
    """The package selects the GTK backend before importing wx."""

    SCRIPT = (
        "import os, sys; sys.platform = sys.argv[1]; sys.path.insert(0, sys.argv[2]);"
        "import youtube_dl_gui; print(os.environ.get('GDK_BACKEND'))"
    )

    def get_backend(self, platform: str, **variables) -> str:
        environ = {
            name: value
            for name, value in os.environ.items()
            if name not in ("GDK_BACKEND", "WAYLAND_DISPLAY")
        }
        environ.update(variables)
        result = subprocess.run(
            [sys.executable, "-c", self.SCRIPT, platform, str(PATH.parent)],
            stdout=subprocess.PIPE,
            env=environ,
            text=True,
            check=True,
        )
        return result.stdout.strip()

    def test_backend(self):
        wayland = {"WAYLAND_DISPLAY": "wayland-0"}
        self.assertEqual(self.get_backend("linux", **wayland), "x11,wayland")
        self.assertEqual(self.get_backend("linux"), "None")
        self.assertEqual(self.get_backend("win32", **wayland), "None")
        self.assertEqual(self.get_backend("darwin", **wayland), "None")

    def test_user_can_select_wayland(self):
        self.assertEqual(
            self.get_backend("linux", WAYLAND_DISPLAY="w", GDK_BACKEND="wayland"),
            "wayland",
        )


if __name__ == "__main__":
    unittest.main()
