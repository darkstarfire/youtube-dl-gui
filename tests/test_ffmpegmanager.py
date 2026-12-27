"""Contains test cases for the ffmpegmanager.py module."""

import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase, create_tar, create_zip
from youtube_dl_gui import binaries, ffmpegmanager
from youtube_dl_gui.ffmpegmanager import FFMPEG_BIN, FFPROBE_BIN, FFmpegLocation


def is_working(path: Path) -> bool:
    """The fake binaries can't be executed on every platform."""
    return path.is_file() and path.read_bytes().startswith(b"good")


class FFmpegTestCase(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.managed = self.path / "data" / "ffmpeg"
        self.which = {}

        for target, name, value in (
            (ffmpegmanager, "is_working", is_working),
            (ffmpegmanager, "MACOS_EXTRA_PATHS", ()),
            (ffmpegmanager.shutil, "which", self.which.get),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, directory: Path, content: bytes = b"good") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        for name in (FFMPEG_BIN, FFPROBE_BIN):
            (directory / name).write_bytes(content)
        return directory / FFMPEG_BIN

    def create_in_path(self, content: bytes = b"good") -> Path:
        ffmpeg = self.create(self.path / "system", content)
        self.which.update(
            ffmpeg=str(ffmpeg), ffprobe=str(ffmpeg.with_name(FFPROBE_BIN))
        )
        return ffmpeg


class TestFindFFmpeg(FFmpegTestCase):
    def find(self, configured: str = ""):
        return ffmpegmanager.find_ffmpeg(configured, self.managed)

    def test_priority(self):
        self.assertIsNone(self.find())

        managed = self.create(self.managed)
        self.assertEqual(self.find(), FFmpegLocation(managed, "managed"))

        system = self.create_in_path()
        self.assertEqual(self.find(), FFmpegLocation(system, "system", True))

        configured = self.create(self.path / "configured")
        expected = FFmpegLocation(configured, "configured")
        self.assertEqual(self.find(str(configured)), expected)
        self.assertEqual(self.find(str(configured.parent)), expected)

    def test_broken_binaries_are_skipped(self):
        managed = self.create(self.managed)
        self.create_in_path(b"broken")
        self.assertEqual(self.find(str(self.path / "missing")).ffmpeg, managed)

    def test_ffprobe_is_required(self):
        self.create(self.managed)
        (self.managed / FFPROBE_BIN).unlink()
        self.create_in_path()
        del self.which["ffprobe"]
        self.assertIsNone(self.find())

    def test_macos_extra_paths(self):
        ffmpeg = self.create(self.path / "homebrew")
        with mock.patch.object(
            ffmpegmanager, "MACOS_EXTRA_PATHS", (str(ffmpeg.parent),)
        ), mock.patch.object(ffmpegmanager.sys, "platform", "darwin"):
            self.assertEqual(self.find(), FFmpegLocation(ffmpeg, "system"))

    def test_add_to_options(self):
        ffmpeg = Path("dir") / "ffmpeg"
        location = FFmpegLocation(ffmpeg, "managed")
        options = ["-i"]
        self.assertEqual(
            location.add_to_options(options), ["-i", "--ffmpeg-location", str(ffmpeg)]
        )
        self.assertEqual(options, ["-i"])

        for options in (["--ffmpeg-location", "x"], ["--ffmpeg-location=x"]):
            self.assertEqual(location.add_to_options(options), options)

        in_path = FFmpegLocation(ffmpeg, "system", True)
        self.assertEqual(in_path.add_to_options(["-i"]), ["-i"])

    def test_unknown_user(self):
        for path in ("~unknown-user/ffmpeg", "~unknown-user"):
            self.assertIsNone(ffmpegmanager.find_ffmpeg(path, self.managed))


class TestIsWorking(TempDirTestCase):
    def run_with(self, **kwargs) -> bool:
        with mock.patch.object(ffmpegmanager.subprocess, "run", **kwargs) as mock_run:
            result = ffmpegmanager.is_working(Path("ffmpeg"))
        self.assertEqual(mock_run.call_args[0][0], ["ffmpeg", "-version"])
        return result

    def test_is_working(self):
        process = subprocess.CompletedProcess
        good = b"ffmpeg version 8.0 Copyright\nbuilt with gcc"
        self.assertTrue(self.run_with(return_value=process([], 0, good)))
        self.assertFalse(self.run_with(return_value=process([], 1, good)))
        self.assertFalse(self.run_with(return_value=process([], 0, b"")))
        self.assertFalse(self.run_with(side_effect=subprocess.TimeoutExpired("", 1)))

    def test_missing_binary(self):
        self.assertFalse(ffmpegmanager.is_working(self.path / "missing"))

    @unittest.skipIf(os.name == "nt", "Shell script")
    def test_run_binary(self):
        binary = self.path / "ffmpeg"
        binary.write_text("#!/bin/sh\necho ffmpeg version 1\n")
        self.assertFalse(ffmpegmanager.is_working(binary))
        binaries.make_executable(binary)
        self.assertTrue(ffmpegmanager.is_working(binary))


class TestGetArchives(unittest.TestCase):
    def test_supported_systems(self):
        for system, machine, name, files in (
            ("Windows", "AMD64", "win64-gpl.zip", ("ffmpeg.exe", "ffprobe.exe")),
            ("Windows", "x86", "win32-gpl.zip", ("ffmpeg.exe", "ffprobe.exe")),
            ("Windows", "ARM64", "winarm64-gpl.zip", ("ffmpeg.exe", "ffprobe.exe")),
            ("Linux", "x86_64", "linux64-gpl.tar.xz", ("ffmpeg", "ffprobe")),
            ("Linux", "aarch64", "linuxarm64-gpl.tar.xz", ("ffmpeg", "ffprobe")),
        ):
            with self.subTest(system=system, machine=machine):
                (archive,) = ffmpegmanager.get_archives(system, machine)
                self.assertEqual(archive.name, f"ffmpeg-master-latest-{name}")
                self.assertEqual(archive.filenames, files)
                self.assertTrue(archive.checksum_url.endswith("/checksums.sha256"))

    def test_macos(self):
        for machine, architecture in (("x86_64", "amd64"), ("arm64", "arm64")):
            archives = ffmpegmanager.get_archives("Darwin", machine)
            self.assertEqual(
                [a.filenames for a in archives], [("ffmpeg",), ("ffprobe",)]
            )
            for archive in archives:
                self.assertIn(f"/macos/{architecture}/release/", archive.url)

    def test_install_size(self):
        """Every supported system has a size for the confirmation dialog."""
        systems = [*ffmpegmanager.YTDLP_BUILDS]
        systems += [("darwin", machine) for machine in ffmpegmanager.MACOS_BUILDS]
        self.assertEqual(sorted(systems), sorted(ffmpegmanager.INSTALL_SIZES))
        self.assertEqual(ffmpegmanager.get_install_size("Windows", "AMD64"), (196, 330))
        self.assertIsNone(ffmpegmanager.get_install_size("Linux", "armv7l"))

    def test_unsupported_systems(self):
        for system, machine in (("Linux", "armv7l"), ("FreeBSD", "amd64")):
            with self.assertRaises(ffmpegmanager.UnsupportedPlatformError):
                ffmpegmanager.get_archives(system, machine)


class TestInstallFFmpeg(FFmpegTestCase):
    def setUp(self):
        super().setUp()
        self.responses = {}

        for target, name, value in (
            (binaries, "urlopen", self.urlopen),
            (ffmpegmanager.platform, "machine", lambda: "x86_64"),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.set_system("Windows" if os.name == "nt" else "Linux")

    def set_system(self, system: str):
        patcher = mock.patch.object(
            ffmpegmanager.platform, "system", return_value=system
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def urlopen(self, request, timeout):
        data, final_url = self.responses[request.full_url]
        return FakeResponse(data, final_url)

    def publish(self, content: bytes = b"good new", checksum: str = "", names=None):
        (archive,) = ffmpegmanager.get_archives()
        create = create_zip if archive.name.endswith(".zip") else create_tar
        names = names or [f"build/bin/{name}" for name in archive.filenames]
        data = create(
            self.path / "published", {name: content for name in names}
        ).read_bytes()
        checksum = checksum or hashlib.sha256(data).hexdigest()
        self.responses[archive.url] = (data, "https://cdn/random")
        self.responses[archive.checksum_url] = (
            f"{checksum}  {archive.name}\n".encode(),
            "https://cdn/random2",
        )

    def install(self, **kwargs) -> FFmpegLocation:
        return ffmpegmanager.install_ffmpeg(self.managed, **kwargs)

    def assert_not_replaced(self, error):
        ffmpeg = self.create(self.managed, b"good old")

        with self.assertRaises(error):
            self.install()

        self.assertEqual(ffmpeg.read_bytes(), b"good old")
        self.assert_clean()

    def assert_clean(self):
        """There are no temporary files."""
        self.assertEqual(list(self.managed.parent.iterdir()), [self.managed])

    def test_install(self):
        self.publish()
        progress = mock.Mock()
        location = self.install(progress=progress)

        self.assertEqual(location, ffmpegmanager.find_ffmpeg("", self.managed))
        self.assertEqual(location.ffmpeg.read_bytes(), b"good new")
        progress.assert_called()
        self.assert_clean()

        if os.name != "nt":
            self.assertTrue(os.access(location.ffmpeg, os.X_OK))

    def test_replace(self):
        self.create(self.managed, b"good old")
        self.publish()
        self.assertEqual(self.install().ffmpeg.read_bytes(), b"good new")
        self.assert_clean()

    @unittest.skipIf(os.name == "nt", "The binaries need the .exe extension")
    def test_install_macos(self):
        self.set_system("Darwin")
        for archive in ffmpegmanager.get_archives():
            data = create_zip(
                self.path / "published", {archive.filenames[0]: b"good"}
            ).read_bytes()
            final_url = f"https://site/download/9.1/{archive.name}"
            # The SHA256 only exists next to the final url
            self.responses[archive.url] = (data, final_url)
            self.responses[f"{final_url}.sha256"] = (
                f"{hashlib.sha256(data).hexdigest()}  {archive.name}\n".encode(),
                "https://site/",
            )
        self.assertTrue(self.install().ffmpeg.is_file())

    def test_wrong_checksum(self):
        self.publish(checksum="0" * 64)
        self.assert_not_replaced(binaries.ChecksumError)

    def test_unsafe_archive(self):
        self.publish(names=[f"../{FFMPEG_BIN}", FFPROBE_BIN])
        self.assert_not_replaced(binaries.UnsafeArchiveError)

    def test_new_binary_does_not_work(self):
        self.publish(b"broken")
        self.assert_not_replaced(binaries.BinaryError)

    def test_replace_fails(self):
        self.publish()
        replace = os.replace

        def fail_new(source, destination):
            if Path(source).name == "new":
                raise PermissionError("in use")
            replace(source, destination)

        with mock.patch.object(ffmpegmanager.os, "replace", fail_new):
            self.assert_not_replaced(binaries.BinaryError)

    def test_cancel(self):
        self.publish()
        self.create(self.managed, b"good old")
        with self.assertRaises(binaries.CancelledError):
            self.install(cancelled=lambda: True)
        self.assert_clean()


def main():
    unittest.main()


if __name__ == "__main__":
    main()
