"""Contains test cases for the binaries.py module."""

import hashlib
import io
import os
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui import binaries

UNSAFE_NAMES = (
    "../ffmpeg",
    "build/../../ffmpeg",
    "/tmp/ffmpeg",
    "..\\ffmpeg",
    "build\\..\\..\\ffmpeg",
    "C:\\ffmpeg",
    "C:ffmpeg",
    "\\\\server\\share\\ffmpeg",
)


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes, url: str):
        super().__init__(data)
        self.url = url
        self.headers = {"Content-Length": str(len(data))}

    def geturl(self) -> str:
        return self.url


def create_zip(path: Path, files: dict) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo("placeholder")
            # ZipInfo changes the separators of the name on Windows
            info.filename = name
            archive.writestr(info, data)
    return path


def create_tar(path: Path, files: dict) -> Path:
    with tarfile.open(path, "w:xz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.path = Path(temp_dir.name)
        self.destination = self.path / "parent" / "destination"
        self.destination.mkdir(parents=True)


class TestExtractFiles(TempDirTestCase):
    ARCHIVES = ((create_zip, "a.zip"), (create_tar, "a.tar.xz"))

    def files(self):
        return sorted(
            str(path.relative_to(self.path))
            for path in self.path.rglob("*")
            if path.is_file() and not path.name.startswith("a.")
        )

    def test_extract_only_the_given_files(self):
        for create, name in self.ARCHIVES:
            with self.subTest(name=name):
                archive = create(
                    self.path / name,
                    {"b/bin/ffmpeg": b"1", "b/bin/ffprobe": b"2", "b/README": b"3"},
                )
                extracted = binaries.extract_files(
                    archive, ("ffmpeg", "ffprobe"), self.destination
                )
                self.assertEqual(
                    sorted(extracted),
                    [self.destination / "ffmpeg", self.destination / "ffprobe"],
                )
                self.assertEqual((self.destination / "ffmpeg").read_bytes(), b"1")
                self.assertEqual(len(self.files()), 2)

    def test_unsafe_paths(self):
        for create, name in self.ARCHIVES:
            for unsafe_name in UNSAFE_NAMES:
                with self.subTest(name=name, unsafe_name=unsafe_name):
                    # The good file comes first but it must not be extracted
                    archive = create(
                        self.path / name, {"bin/ffmpeg": b"good", unsafe_name: b"bad"}
                    )
                    with self.assertRaises(binaries.UnsafeArchiveError):
                        binaries.extract_files(archive, ("ffmpeg",), self.destination)
                    self.assertEqual(self.files(), [])

    def test_links_are_not_extracted(self):
        tar_path = self.path / "a.tar.xz"
        with tarfile.open(tar_path, "w:xz") as archive:
            info = tarfile.TarInfo("bin/ffmpeg")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            archive.addfile(info)

        zip_path = self.path / "a.zip"
        with zipfile.ZipFile(zip_path, "w") as archive:
            zip_info = zipfile.ZipInfo("bin/ffmpeg")
            zip_info.create_system = 3
            zip_info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(zip_info, "/etc/passwd")

        for path in (tar_path, zip_path):
            with self.subTest(path=path.name):
                with self.assertRaisesRegex(binaries.BinaryError, "does not have"):
                    binaries.extract_files(path, ("ffmpeg",), self.destination)
                self.assertEqual(self.files(), [])

    def test_damaged_archives(self):
        data = os.urandom(20000)
        for create, name in self.ARCHIVES:
            with self.subTest(name=name):
                archive = create(self.path / name, {"ffmpeg": data})
                content = bytearray(archive.read_bytes())
                content[5000:5100] = bytes(100)
                archive.write_bytes(content)
                with self.assertRaises(binaries.BinaryError):
                    binaries.extract_files(archive, ("ffmpeg",), self.destination)

        archive.write_bytes(b"<html>")
        with self.assertRaises(binaries.BinaryError):
            binaries.extract_files(archive, ("ffmpeg",), self.destination)


class TestChecksum(TempDirTestCase):
    def test_find_checksum(self):
        digest = "A1" * 32
        checksums = f"{'0' * 64}  other-a.zip\n{digest} *a.zip\n"
        self.assertEqual(binaries.find_checksum(checksums, "a.zip"), digest.lower())

        for text in ("", "<html>404</html>", f"{'0' * 64}  other-a.zip", "123  a.zip"):
            with self.subTest(text=text), self.assertRaises(binaries.ChecksumError):
                binaries.find_checksum(text, "a.zip")

    def test_verify_sha256(self):
        file = self.path / "file"
        file.write_bytes(b"data")
        binaries.verify_sha256(file, hashlib.sha256(b"data").hexdigest().upper())

        with self.assertRaises(binaries.ChecksumError):
            binaries.verify_sha256(file, hashlib.sha256(b"other").hexdigest())


class TestDownload(TempDirTestCase):
    def download(self, final_url: str = "https://cdn/a", **kwargs) -> str:
        response = FakeResponse(b"data", final_url)
        with mock.patch.object(
            binaries, "urlopen", return_value=response
        ) as mock_urlopen:
            final_url = binaries.download("https://site/a", self.path / "a", **kwargs)

        request = mock_urlopen.call_args[0][0]
        self.assertEqual(request.full_url, "https://site/a")
        # ffmpeg.martin-riedl.de answers 403 to the default one
        self.assertEqual(request.get_header("User-agent"), binaries.USER_AGENT)
        return final_url

    def test_download(self):
        progress = mock.Mock()
        self.assertEqual(self.download(progress=progress), "https://cdn/a")
        self.assertEqual((self.path / "a").read_bytes(), b"data")
        progress.assert_called_once_with(4, 4)

    def test_insecure_redirection(self):
        with self.assertRaisesRegex(binaries.BinaryError, "Insecure"):
            self.download("http://cdn/a")

    def test_cancel(self):
        with self.assertRaises(binaries.CancelledError):
            self.download(cancelled=lambda: True)

    def test_network_error(self):
        with mock.patch.object(binaries, "urlopen", side_effect=OSError("offline")):
            with self.assertRaisesRegex(binaries.BinaryError, "offline"):
                binaries.fetch("https://site/a")

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_make_executable(self):
        file = self.path / "file"
        file.touch(0o600)
        binaries.make_executable(file)
        self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o755)


def main():
    unittest.main()


if __name__ == "__main__":
    main()
