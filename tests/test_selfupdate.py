"""Contains test cases for the selfupdate.py module."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase

from youtube_dl_gui import binaries, ffmpegmanager, labels, relauncher, selfupdate
from youtube_dl_gui.events import (
    AppUpdateReady,
    Component,
    ReleaseFound,
    UpdateFailed,
    UpdateProgress,
    UpdateStarted,
)
from youtube_dl_gui.selfupdate import AppUpdateThread, InstallType, ReleaseChecker
from youtube_dl_gui.models import StagedUpdate
from youtube_dl_gui.utils import Message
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
        size_32, size_64 = 2**31 - 1, 2**63 - 1

        for system, machine, maxsize, expected in (
            ("Linux", "x86_64", size_64, "yt-dlg"),
            ("Windows", "AMD64", size_64, "yt-dlg.exe"),
            ("Linux", "i686", size_32, "yt-dlg_x86"),
            ("Windows", "x86", size_32, "yt-dlg_x86.exe"),
            # Executables of 32 bits in a system of 64 bits
            ("Linux", "x86_64", size_32, "yt-dlg_x86"),
            ("Windows", "AMD64", size_32, "yt-dlg_x86.exe"),
            ("Linux", "aarch64", size_64, None),
            ("Darwin", "arm64", size_64, None),
        ):
            with self.subTest(
                system=system, machine=machine, maxsize=maxsize
            ), mock.patch.object(
                ffmpegmanager.platform, "system", return_value=system
            ), mock.patch.object(
                ffmpegmanager.platform, "machine", return_value=machine
            ), mock.patch.object(
                sys, "maxsize", maxsize
            ):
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


class TestRestart(SelfUpdateTestCase):
    """The helper process: wait for yt-dlg, replace it and open the new one."""

    def setUp(self):
        super().setUp()
        self.digest = hashlib.sha256(self.NEW).hexdigest()
        self.staged.write_bytes(self.NEW)
        self.calls = []

        self.process = mock.Mock()
        self.process.wait.side_effect = subprocess.TimeoutExpired("yt-dlg", 1)
        for name, function in (
            ("wait_for_exit", self.wait_for_exit),
            ("start_process", self.start_process),
        ):
            patcher = mock.patch.object(selfupdate, name, function)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.is_closed = True

    def wait_for_exit(self, pid):
        self.calls.append(pid)
        self.assertEqual(self.executable.read_bytes(), b"old")
        return self.is_closed

    def start_process(self, command):
        self.calls.append(command)
        return self.process

    def finish(self) -> str:
        """Return the message for the user."""
        try:
            selfupdate.finish_update(7, NEW_VERSION, self.digest)
        except binaries.BinaryError as error:
            return str(error)
        return ""

    def test_helper_arguments(self):
        """The same ones that relauncher.main() reads."""
        update = StagedUpdate("2.2.0", self.staged, "abc", self.executable)
        selfupdate.start_update_helper(update, "pt_BR")
        self.assertEqual(
            self.calls,
            [
                [
                    str(self.executable),
                    selfupdate.FINISH_UPDATE_OPTION,
                    str(os.getpid()),
                    "2.2.0",
                    "abc",
                    "pt_BR",
                ]
            ],
        )
        with mock.patch.object(sys, "argv", self.calls[0]), mock.patch.object(
            relauncher, "finish_update"
        ) as finish:
            self.assertEqual(relauncher.main(), 0)
        finish.assert_called_once_with(os.getpid(), "2.2.0", "abc")

    def test_open_the_new_version(self):
        self.assertEqual(self.finish(), "")
        self.assertEqual(self.executable.read_bytes(), self.NEW)
        self.assertFalse(self.staged.exists())
        # Without arguments: the new version does not update itself again
        self.assertEqual(self.calls, [7, [str(self.executable)]])

    def test_windows(self):
        with mock.patch.object(selfupdate, "IS_WINDOWS", True):
            self.assertEqual(self.finish(), "")
        self.assertEqual(self.executable.read_bytes(), self.NEW)
        self.assertEqual(self.calls[-1], [str(self.executable)])

    def test_closed_by_the_user_after_opening(self):
        self.process.wait.side_effect = None
        self.process.wait.return_value = 0
        self.assertEqual(self.finish(), "")

    def test_new_version_cannot_be_opened(self):
        for error in (None, OSError("Exec format error")):
            with self.subTest(error=error):
                self.staged.write_bytes(self.NEW)
                self.executable.write_bytes(b"old")
                self.process.wait.side_effect = error
                self.process.wait.return_value = 1
                message = self.finish()
                self.assertIn("could not be opened", message)
                self.assertIn(str(self.executable), message)
                self.assertEqual(self.executable.read_bytes(), self.NEW)

    def check_not_installed(self, text: str):
        message = self.finish()
        self.assertIn("could not be installed", message)
        self.assertIn(text, message)
        self.assertEqual(self.executable.read_bytes(), b"old")
        # The old version would ask again, and again
        self.assertNotIn([str(self.executable)], self.calls)

    def test_previous_process_does_not_end(self):
        self.is_closed = False
        self.check_not_installed("still running")

    def test_wrong_sha256(self):
        self.staged.write_bytes(b"other")
        self.check_not_installed("SHA256")

    def test_missing_file(self):
        self.staged.unlink()
        self.check_not_installed(self.staged.name)

    def test_package_is_never_replaced(self):
        self.set_package()
        self.check_not_installed("package manager")
        self.assertEqual(self.calls, [])

    def test_file_locked_for_a_while(self):
        """An antivirus is scanning it."""
        install = selfupdate.install_update
        with mock.patch.object(selfupdate, "INSTALL_WAIT", 0):
            for failures, message in (
                (selfupdate.INSTALL_ATTEMPTS, "could not be installed"),
                (2, ""),
            ):
                errors = [PermissionError("locked")] * failures
                with self.subTest(failures=failures), mock.patch.object(
                    selfupdate,
                    "install_update",
                    side_effect=lambda update, errors=errors: (
                        self.fail_once(errors) or install(update)
                    ),
                ):
                    self.assertIn(message, self.finish())
        self.assertEqual(self.executable.read_bytes(), self.NEW)

    @staticmethod
    def fail_once(errors):
        if errors:
            raise errors.pop()


class TestRelauncher(unittest.TestCase):
    ARGUMENTS = [
        "yt-dlg",
        selfupdate.FINISH_UPDATE_OPTION,
        "7",
        "2.2.0",
        "abc",
        "de_DE",
    ]

    def run_main(self, arguments, error=None):
        with mock.patch.object(sys, "argv", arguments), mock.patch.object(
            relauncher, "finish_update", side_effect=error
        ), mock.patch.object(relauncher, "MessageApp") as app, mock.patch.object(
            relauncher.wx, "MessageBox"
        ) as message_box:
            return relauncher.main(), app, message_box

    def test_success(self):
        code, app, _message_box = self.run_main(self.ARGUMENTS)
        self.assertEqual(code, 0)
        app.assert_not_called()

    def test_every_error_is_shown(self):
        for error in (binaries.BinaryError("{0}", "bad"), RuntimeError("bad")):
            with self.subTest(error=error):
                code, app, message_box = self.run_main(self.ARGUMENTS, error)
                self.assertEqual(code, 1)
                app.assert_called_once_with("de_DE")
                self.assertEqual(message_box.call_args[0][0], "bad")

    def test_wrong_arguments(self):
        for arguments in (self.ARGUMENTS[:2], [*self.ARGUMENTS[:2], *"abcd"]):
            code, app, _message_box = self.run_main(arguments)
            self.assertEqual(code, 2)
            app.assert_not_called()

    def test_nested_message_is_translated(self):
        texts = {"{0} failed: {1}": "{0} falhou: {1}", "Offline": "Sem rede"}
        error = binaries.BinaryError("{0} failed: {1}", "x", Message("Offline"))
        with mock.patch.object(labels, "_", lambda text: texts.get(text, text)):
            self.assertEqual(labels.translate(error.message), "x falhou: Sem rede")


class TestProcesses(unittest.TestCase):
    def start(self, code: str) -> subprocess.Popen:
        process = selfupdate.start_process([sys.executable, "-c", code])
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process

    def test_wait_for_exit(self):
        process = self.start("import time; time.sleep(60)")
        self.assertFalse(selfupdate.wait_for_exit(process.pid, 0.2))
        process.kill()
        # Nobody has read its exit code, on Linux it's a zombie
        self.assertTrue(selfupdate.wait_for_exit(process.pid, 20))
        process.wait()
        self.assertTrue(selfupdate.wait_for_exit(process.pid, 20))

    def test_environment(self):
        """PyInstaller must not use the files of the process that is closing."""
        name = "PYINSTALLER_RESET_ENVIRONMENT"
        process = self.start(f"import os, sys; sys.exit(int(os.environ['{name}']) + 4)")
        self.assertEqual(process.wait(20), 5)
        self.assertNotIn(name, os.environ)

    @unittest.skipIf(os.name == "nt", "It uses the real functions")
    def test_windows_functions(self):
        for handle, result, expected in (
            (None, 0, True),
            (5, 0, True),
            (5, selfupdate.WAIT_TIMEOUT, False),
        ):
            with self.subTest(handle=handle, result=result), mock.patch.object(
                selfupdate, "IS_WINDOWS", True
            ), mock.patch.object(selfupdate.ctypes, "WinDLL", create=True) as dll:
                kernel32 = dll.return_value
                kernel32.OpenProcess.return_value = handle
                kernel32.WaitForSingleObject.return_value = result
                self.assertIs(selfupdate.wait_for_exit(7, 1.5), expected)
                self.assertEqual(kernel32.CloseHandle.called, handle is not None)
                if handle:
                    kernel32.WaitForSingleObject.assert_called_once_with(handle, 1500)


if __name__ == "__main__":
    unittest.main()
