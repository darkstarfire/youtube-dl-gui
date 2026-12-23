"""yt-dlg module to download, verify and extract third party binaries.

This module does not depend on wx. The progress is reported using callbacks and
the problems using exceptions.

"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import IO, Any, Callable, Iterable, Iterator
from urllib.request import Request, urlopen

from .utils import IS_WINDOWS, Message, _

CHUNK_SIZE = 1024 * 256
DOWNLOAD_TIMEOUT = 30  # Seconds without receiving data
# Some servers reject the default user agent of Python
USER_AGENT = "binary-installer/1.0"

GITHUB_API = "https://api.github.com/"
# Asset of the GitHub releases with the SHA256 of the other assets
CHECKSUMS_FILENAME = "SHA2-256SUMS"

# Called with the downloaded bytes and the total bytes (0 if it's unknown)
ProgressHook = Callable[[int, int], None]
CancelHook = Callable[[], bool]


class BinaryError(Exception):
    """Base class for the errors of this module.

    Args:
        text, *values: Check the Message description.

    """

    def __init__(self, text: str, *values: Any):
        self.message = Message(text, *values)
        super().__init__(self.message)


class ChecksumError(BinaryError):
    """The SHA256 of the file is missing or it's not the expected one."""


class UnsafeArchiveError(BinaryError):
    """The archive has members that point outside of the archive."""


class CancelledError(BinaryError):
    """The user cancelled the process."""


@contextmanager
def temporary_directory(parent: str | Path) -> Iterator[Path]:
    """Create a temporary directory inside of the parent directory.

    The errors while deleting it are ignored, on Windows an antivirus can lock
    the files for a while.
    """
    path = Path(tempfile.mkdtemp(prefix="yt-dlg-", dir=parent))

    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _open_url(url: str) -> Any:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    response = urlopen(request, timeout=DOWNLOAD_TIMEOUT)

    # urlopen follows the redirections, even the ones that drop the encryption
    if not response.geturl().startswith("https://"):
        response.close()
        raise BinaryError(_("Insecure download URL: {0}"), response.geturl())

    return response


def fetch(url: str) -> bytes:
    """Return the content of the given url."""
    try:
        with _open_url(url) as response:
            return response.read()
    except (OSError, HTTPException) as error:
        raise BinaryError("{0}: {1}", url, error) from error


def download(
    url: str,
    destination: Path,
    progress: ProgressHook | None = None,
    cancelled: CancelHook | None = None,
) -> str:
    """Download the url to the destination file.

    Returns:
        The final url, after all the redirections.

    """
    try:
        with _open_url(url) as response, open(destination, "wb") as dest_file:
            total = int(response.headers.get("Content-Length") or 0)
            downloaded = 0

            for chunk in iter(lambda: response.read(CHUNK_SIZE), b""):
                if cancelled is not None and cancelled():
                    raise CancelledError(_("Download cancelled"))

                dest_file.write(chunk)
                downloaded += len(chunk)

                if progress is not None:
                    progress(downloaded, total)

            return response.geturl()
    except (OSError, HTTPException) as error:
        raise BinaryError("{0}: {1}", url, error) from error


def find_checksum(checksums: str, filename: str) -> str:
    """Return the SHA256 of the filename from the output of sha256sum.

    Raises:
        ChecksumError: If there is no SHA256 for the given filename.

    """
    for line in checksums.splitlines():
        match = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)

        if match and PurePosixPath(match[2]).name == filename:
            return match[1].lower()

    raise ChecksumError(_("There is no SHA256 for {0}"), filename)


def fetch_latest_release(repository: str) -> dict[str, Any]:
    """Return the latest release of the GitHub repository ("owner/name").

    GitHub ignores the drafts and the prereleases.

    Raises:
        BinaryError: If GitHub can't be reached.

        ValueError: If the answer is not the expected one.

    """
    release = json.loads(fetch(f"{GITHUB_API}repos/{repository}/releases/latest"))

    if not isinstance(release, dict):
        raise ValueError("The release is not a JSON object")

    return release


def get_release_asset(release: dict[str, Any], filename: str) -> tuple[str, str]:
    """Return the URL and the SHA256 of a file from a GitHub release.

    Raises:
        ChecksumError: If there is no SHA256 for the file.

        BinaryError: If the release does not have the file.

    """
    assets: dict[str, dict[str, Any]] = {
        asset["name"]: asset for asset in release["assets"]
    }

    if filename not in assets:
        raise BinaryError(_("The latest release does not have {0}"), filename)

    asset = assets[filename]
    digest: str = asset.get("digest") or ""

    if digest.startswith("sha256:"):
        sha256 = digest.split(":", 1)[1]
    elif CHECKSUMS_FILENAME in assets:
        checksums_url = assets[CHECKSUMS_FILENAME]["browser_download_url"]
        sha256 = find_checksum(fetch(checksums_url).decode(), filename)
    else:
        raise ChecksumError(_("There is no SHA256 for {0}"), filename)

    return asset["browser_download_url"], sha256


def get_sha256(path: Path) -> str:
    """Return the SHA256 of the given file."""
    sha256 = hashlib.sha256()

    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(CHUNK_SIZE), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def verify_sha256(path: Path, expected: str) -> None:
    """Raise ChecksumError if the SHA256 of the file is not the expected one."""
    current = get_sha256(path)

    if current != expected.lower():
        raise ChecksumError(
            _("Wrong SHA256 for {0}: expected {1}, got {2}"),
            path.name,
            expected,
            current,
        )


def make_executable(path: Path) -> None:
    """Allow everyone to read and execute the file. Does nothing on Windows."""
    if not IS_WINDOWS:
        path.chmod(
            stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
        )


def _check_member_name(name: str) -> None:
    """Raise UnsafeArchiveError if the name can point outside of the archive."""
    # Check both flavours, Windows accepts "/" and "\\" as separators
    windows_path = PureWindowsPath(name)

    if (
        windows_path.drive
        or windows_path.root
        or PurePosixPath(name).is_absolute()
        or ".." in windows_path.parts
    ):
        raise UnsafeArchiveError(_("Unsafe path in archive: {0}"), name)


def extract_files(
    archive: Path, filenames: Iterable[str], destination: Path
) -> list[Path]:
    """Extract only the given files, wherever they are inside of the archive.

    The directories of the archive are ignored. Every file is written directly
    in the destination directory.

    Args:
        archive: Path of a .zip or .tar.* file.

        filenames: Names, without directories, of the files to extract.

        destination: Existing directory.

    Raises:
        UnsafeArchiveError: If any member of the archive, even one that won't
            be extracted, has an absolute path or a path with "..".

        BinaryError: If a file is missing or the archive is damaged.

    """
    pending = set(filenames)
    extracted: list[Path] = []

    def extract(name: str, is_file: bool, open_member: Callable[[], Any]) -> None:
        filename = PurePosixPath(name).name

        # Links and special files are never extracted
        if filename not in pending or not is_file:
            return

        source: IO[bytes]
        with open_member() as source, open(destination / filename, "wb") as dest_file:
            shutil.copyfileobj(source, dest_file, CHUNK_SIZE)

        pending.remove(filename)
        extracted.append(destination / filename)

    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as zip_file:
                zip_members = zip_file.infolist()

                for zip_info in zip_members:
                    _check_member_name(zip_info.filename)

                for zip_info in zip_members:
                    file_type = stat.S_IFMT(zip_info.external_attr >> 16)
                    extract(
                        zip_info.filename,
                        not zip_info.is_dir() and file_type in (0, stat.S_IFREG),
                        lambda info=zip_info: zip_file.open(info),  # type: ignore
                    )
        else:
            with tarfile.open(archive) as tar_file:
                tar_members = tar_file.getmembers()

                for tar_info in tar_members:
                    _check_member_name(tar_info.name)

                for tar_info in tar_members:
                    extract(
                        tar_info.name,
                        tar_info.isreg(),
                        lambda info=tar_info: tar_file.extractfile(info),  # type: ignore
                    )
    except (
        OSError,
        EOFError,
        RuntimeError,
        tarfile.TarError,
        zipfile.BadZipFile,
    ) as err:
        raise BinaryError(_("Failed to extract {0}: {1}"), archive.name, err) from err
    except Exception as err:
        # lzma and zlib have their own errors and they are optional modules
        if type(err).__module__ in ("_lzma", "lzma", "zlib"):
            raise BinaryError(
                _("Failed to extract {0}: {1}"), archive.name, err
            ) from err
        raise

    if pending:
        raise BinaryError(
            _("{0} does not have: {1}"), archive.name, ", ".join(sorted(pending))
        )

    return extracted
