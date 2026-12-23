"""Contains test cases for the selfupdate.py module."""

import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase

from youtube_dl_gui import binaries, selfupdate
from youtube_dl_gui.events import (
    AppUpdateReady,
    Component,
    ReleaseFound,
    UpdateFailed,
    UpdateProgress,
    UpdateStarted,
)
from youtube_dl_gui.selfupdate import AppUpdateThread, InstallType, ReleaseChecker
from youtube_dl_gui.version import __version__

API = "https://api.github.com/repos/darkstarfire/youtube-dl-gui/releases/latest"
NEW_VERSION = "99.0.0"


class TestVersion(unittest.TestCase):
    def test_is_newer(self):
        for version, current, expected in (
            ("v2.0.1", "2.0.0", True),
            ("2.1.0", "2.0.9", True),
            ("v2.0.10", "2.0.9", True),
            ("v3.0.0", "2.9.9", True),
            ("v2.0.0", "2.0.0", False),
            ("v1.8.6", "2.0.0", False),
            ("v2.1.0-beta", "2.0.0", False),
            ("v2.1", "2.0.0", False),
            ("nightly", "2.0.0", False),
            ("v2.1.0/../..", "2.0.0", False),
        ):
            with self.subTest(version=version, current=current):
                self.assertIs(selfupdate.is_newer(version, current), expected)

    def test_version_of_the_windows_executable(self):
        """The release is built with this file."""
        text = (PATH.parent / "file_version_info.txt").read_text(encoding="utf-8")
        self.assertIsNotNone(selfupdate.parse_version(__version__))
        self.assertEqual(
            re.findall(r"Version', '(.*?)'", text), [__version__, __version__]
        )
        numbers = ", ".join(__version__.split("."))
        self.assertEqual(text.count(f"vers=({numbers}, 0)"), 2)


class SelfUpdateTestCase(TempDirTestCase):
    NEW = b"new executable"

    def setUp(self):
        super().setUp()
        self.executable = self.path.resolve() / "yt-dlg"
        self.executable.write_bytes(b"old")
        self.staged = selfupdate.get_staged_path(self.executable)
        self.events = []
        self.responses = {}
        self.requests = []

        for target, name, value in (
            (sys, "frozen", True),
            (sys, "executable", str(self.executable)),
            (binaries, "urlopen", self.urlopen),
            (selfupdate, "get_asset_name", lambda: "yt-dlg"),
        ):
            patcher = mock.patch.object(target, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

    def urlopen(self, request, timeout):
        url = request.full_url
        self.requests.append(url)
        if url not in self.responses:
            raise OSError("offline")
        return FakeResponse(self.responses[url], url)

    def publish(self, tag=f"v{NEW_VERSION}", digest="", name="yt-dlg"):
        digest = digest or hashlib.sha256(self.NEW).hexdigest()
        self.responses = {
            API: json.dumps(
                {
                    "tag_name": tag,
                    "assets": [
                        {"name": name, "browser_download_url": "https://site/new"},
                        {
                            "name": "SHA2-256SUMS",
                            "browser_download_url": "https://site/sums",
                        },
                    ],
                }
            ).encode(),
            "https://site/new": self.NEW,
            "https://site/sums": f"{digest}  {name}\n".encode(),
        }

    def set_package(self):
        """The executable belongs to a package manager."""
        patcher = mock.patch.object(
            selfupdate, "get_managed_dirs", return_value=[self.path.resolve()]
        )
        patcher.start()
        self.addCleanup(patcher.stop)


class TestInstallType(SelfUpdateTestCase):
    def test_standalone(self):
        self.assertIs(selfupdate.get_install_type(), InstallType.STANDALONE)

    def test_wheel_or_source_code(self):
        with mock.patch.object(sys, "frozen", False):
            self.assertIs(selfupdate.get_install_type(), InstallType.MANAGED)

    def test_directory_of_a_package_manager(self):
        self.set_package()
        self.assertIs(selfupdate.get_install_type(), InstallType.MANAGED)

    @unittest.skipIf(os.name == "nt", "Paths of Linux")
    def test_linux_directories(self):
        """Even with permission to write, e.g. if the user is root."""
        with mock.patch.object(selfupdate.os, "access", return_value=True):
            for path, expected in (
                ("/usr/bin/yt-dlg", InstallType.MANAGED),
                ("/opt/yt-dlg/yt-dlg", InstallType.MANAGED),
                ("/snap/yt-dlg/1/bin/yt-dlg", InstallType.MANAGED),
                ("/usr/local/bin/yt-dlg", InstallType.STANDALONE),
                ("/home/user/bin/yt-dlg", InstallType.STANDALONE),
            ):
                with self.subTest(path=path):
                    self.assertIs(selfupdate.get_install_type(Path(path)), expected)

    def test_windows_directories(self):
        environment = {"ProgramFiles": "programs", "LOCALAPPDATA": "local"}
        with mock.patch.object(selfupdate, "IS_WINDOWS", True), mock.patch.dict(
            os.environ, environment, clear=True
        ):
            self.assertEqual(
                selfupdate.get_managed_dirs(),
                [Path("programs"), Path("local", "Microsoft", "WinGet")],
            )

    def test_without_permission(self):
        for denied in (self.executable, self.executable.parent):
            with self.subTest(denied=denied), mock.patch.object(
                selfupdate.os, "access", lambda path, _mode: path != denied
            ):
                self.assertIs(selfupdate.get_install_type(), InstallType.MANAGED)

    @unittest.skipIf(os.name == "nt", "Windows needs permissions for the links")
    def test_link_to_a_package(self):
        self.set_package()
        with tempfile.TemporaryDirectory() as directory:
            link = Path(directory, "yt-dlg")
            link.symlink_to(self.executable)
            with mock.patch.object(sys, "executable", str(link)):
                self.assertIs(selfupdate.get_install_type(), InstallType.MANAGED)


class TestAssetName(unittest.TestCase):
    def test_asset_name(self):
        for system, machine, expected in (
            ("linux", "x86_64", "yt-dlg"),
            ("win32", "AMD64", "yt-dlg.exe"),
            ("linux", "aarch64", None),
            ("darwin", "arm64", None),
        ):
            with self.subTest(system=system, machine=machine), mock.patch.object(
                sys, "platform", system
            ), mock.patch.object(selfupdate.platform, "machine", return_value=machine):
                self.assertEqual(selfupdate.get_asset_name(), expected)


class TestReleaseChecker(SelfUpdateTestCase):
    def create(self, **options) -> ReleaseChecker:
        with mock.patch.object(ReleaseChecker, "start"):
            return ReleaseChecker(options, self.events.append)

    def get_event(self, **options) -> ReleaseFound:
        self.events.clear()
        self.create(**options).check()
        (event,) = self.events
        return event

    def test_standalone(self):
        self.publish()
        event = self.get_event()
        self.assertEqual(event.version, NEW_VERSION)
        self.assertEqual(
            event.url,
            "https://github.com/darkstarfire/youtube-dl-gui/releases/tag/v99.0.0",
        )
        self.assertTrue(event.can_install)
        # Nothing is downloaded without asking the user
        self.assertEqual(self.requests, [API])

    def test_package_is_only_notified(self):
        self.publish()
        self.set_package()
        self.assertFalse(self.get_event().can_install)

    def test_updates_disabled_by_the_package(self):
        self.publish()
        self.assertFalse(self.get_event(disable_update=True).can_install)

    def test_release_without_the_executable(self):
        """The files are uploaded some minutes after creating the release."""
        self.publish(name="other")
        self.assertEqual(self.run_checker(1), [0, ReleaseChecker.RETRY_INTERVAL])
        self.assertEqual(self.events, [])

        # The packages don't need it
        self.set_package()
        self.assertFalse(self.get_event().can_install)

    def test_computer_without_executables(self):
        self.publish()
        with mock.patch.object(selfupdate, "get_asset_name", return_value=None):
            self.assertFalse(self.get_event().can_install)

    def test_same_version(self):
        self.publish(tag=f"v{__version__}")
        self.create().check()
        self.assertEqual(self.events, [])

    def test_only_one_notice_for_each_version(self):
        checker = self.create()
        self.publish()
        checker.check()
        checker.check()
        self.assertEqual(len(self.events), 1)
        self.publish(tag="v99.0.1")
        checker.check()
        self.assertEqual(len(self.events), 2)

    def run_checker(self, count: int) -> list:
        """Return the seconds before every check."""
        checker = self.create()
        checker._cancelled = mock.Mock()
        checker._cancelled.is_set.return_value = False
        checker._cancelled.wait.side_effect = [False] * count + [True]
        checker.run()
        return [call[0][0] for call in checker._cancelled.wait.call_args_list]

    def test_interval(self):
        self.publish()
        day = ReleaseChecker.INTERVAL
        self.assertEqual(self.run_checker(2), [0, day, day])
        self.assertEqual(self.requests, [API, API])

    def test_errors_are_silent(self):
        for answer in (None, b"", b"[]", b"{}", b"<html>", b"\xff", b'{"tag_name": 1}'):
            with self.subTest(answer=answer):
                self.responses = {} if answer is None else {API: answer}
                self.assertEqual(
                    self.run_checker(1), [0, ReleaseChecker.RETRY_INTERVAL]
                )
        self.assertEqual(self.events, [])

    def test_cancel(self):
        thread = ReleaseChecker({}, self.events.append)
        thread.cancel()
        thread.join(20)
        self.assertFalse(thread.is_alive())


class TestAppUpdate(SelfUpdateTestCase):
    def update(self):
        self.events.clear()
        thread = AppUpdateThread(self.events.append)
        thread.join(20)
        self.assertFalse(thread.is_alive())
        return self.events[-1]

    def test_standalone(self):
        self.publish()
        event = self.update()
        self.assertEqual(
            self.events[:-1],
            [UpdateStarted(Component.APP), UpdateProgress(Component.APP, 100)],
        )
        self.assertIsInstance(event, AppUpdateReady)
        self.assertEqual(event.update.version, NEW_VERSION)
        # yt-dlg is still running
        self.assertEqual(self.executable.read_bytes(), b"old")

        selfupdate.install_update(event.update)
        self.assertEqual(self.executable.read_bytes(), self.NEW)
        self.assertTrue(os.access(self.executable, os.X_OK))
        self.assertFalse(self.staged.exists())

    def test_package_is_never_replaced(self):
        self.publish()
        self.set_package()
        self.assertIsInstance(self.update(), UpdateFailed)
        self.assertEqual(self.requests, [])
        self.assertEqual(self.executable.read_bytes(), b"old")

    def test_wrong_sha256(self):
        self.publish(digest="0" * 64)
        event = self.update()
        self.assertIsInstance(event, UpdateFailed)
        self.assertIs(event.component, Component.APP)
        self.assertFalse(self.staged.exists())

    def test_offline(self):
        self.assertIsInstance(self.update(), UpdateFailed)
        self.assertEqual(self.executable.read_bytes(), b"old")

    def test_file_changed_before_the_installation(self):
        self.publish()
        update = self.update().update
        update.path.write_bytes(b"other")
        with self.assertRaises(binaries.ChecksumError):
            selfupdate.install_update(update)
        self.assertEqual(self.executable.read_bytes(), b"old")

    def test_windows(self):
        """The running executable is renamed, and deleted the next time."""
        self.publish()
        update = self.update().update
        old_path = selfupdate.get_old_path(self.executable)

        with mock.patch.object(selfupdate, "IS_WINDOWS", True):
            selfupdate.install_update(update)

        self.assertEqual(self.executable.read_bytes(), self.NEW)
        self.assertEqual(old_path.read_bytes(), b"old")
        selfupdate.remove_leftovers()
        self.assertFalse(old_path.exists())

    def test_windows_error(self):
        self.publish()
        update = self.update().update
        replace = os.replace

        def fail(source, target):
            if source == update.path:
                raise PermissionError("antivirus")
            replace(source, target)

        with mock.patch.object(selfupdate, "IS_WINDOWS", True), mock.patch.object(
            selfupdate.os, "replace", fail
        ), self.assertRaises(PermissionError):
            selfupdate.install_update(update)
        self.assertEqual(self.executable.read_bytes(), b"old")

    def test_leftovers_of_a_package_are_not_deleted(self):
        self.staged.write_bytes(b"file")
        self.set_package()
        selfupdate.remove_leftovers()
        self.assertTrue(self.staged.exists())


if __name__ == "__main__":
    unittest.main()
