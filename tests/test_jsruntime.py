"""Contains test cases for the jsruntime.py module."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from youtube_dl_gui import jsruntime

NEW_HELP = b"  --js-runtimes RUNTIME[:PATH]  Additional JavaScript runtime"


class TestFindRuntime(unittest.TestCase):
    def find(self, platform: str, *in_path: str, extra: tuple = ()) -> str:
        def which(name, path=None):
            if path is not None:
                return f"/opt/homebrew/bin/{name}" if name in extra else None
            return f"/bin/{name}" if name in in_path else None

        with mock.patch.object(jsruntime.shutil, "which", which), mock.patch.object(
            jsruntime.sys, "platform", platform
        ):
            return jsruntime.find_js_runtime()

    def test_priority(self):
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform=platform):
                self.assertEqual(self.find(platform), "")
                self.assertEqual(self.find(platform, "bun"), "bun:/bin/bun")
                self.assertEqual(self.find(platform, "bun", "qjs"), "quickjs:/bin/qjs")
                self.assertEqual(self.find(platform, "qjs", "node"), "node:/bin/node")
                # yt-dlp finds it by itself
                self.assertEqual(self.find(platform, "node", "deno"), "")

    def test_macos_extra_paths(self):
        self.assertEqual(
            self.find("darwin", extra=("deno",)), "deno:/opt/homebrew/bin/deno"
        )
        self.assertEqual(self.find("linux", extra=("deno",)), "")


class TestOptions(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.backend = Path(temp_dir.name, "yt-dlp")
        self.backend.touch()
        jsruntime._has_option.cache_clear()
        self.addCleanup(jsruntime._has_option.cache_clear)

        patcher = mock.patch.object(jsruntime.subprocess, "run")
        self.mock_run = patcher.start()
        self.addCleanup(patcher.stop)
        self.mock_run.return_value.stdout = NEW_HELP
        patcher = mock.patch.object(jsruntime, "find_js_runtime", return_value="node:n")
        self.mock_find = patcher.start()
        self.addCleanup(patcher.stop)

    def get(self) -> list:
        return jsruntime.get_js_runtime_options(self.backend)

    def test_supported(self):
        self.assertEqual(self.get(), ["--js-runtimes", "node:n"])

    def test_backend_without_the_option(self):
        """youtube-dl and the old yt-dlp fail with unknown options."""
        self.mock_run.return_value.stdout = b"  --ignore-config"
        self.assertEqual(self.get(), [])

    def test_backend_is_checked_again_after_an_update(self):
        self.mock_run.return_value.stdout = b"old"
        self.assertEqual((self.get(), self.get()), ([], []))
        self.mock_run.assert_called_once()

        self.mock_run.return_value.stdout = NEW_HELP
        os.utime(self.backend, (1, 1))
        self.assertEqual(self.get(), ["--js-runtimes", "node:n"])

    def test_problems(self):
        self.mock_run.side_effect = subprocess.TimeoutExpired("yt-dlp", 30)
        self.assertEqual(self.get(), [])
        self.backend.unlink()
        self.assertEqual(self.get(), [])

    def test_no_runtime(self):
        self.mock_find.return_value = ""
        self.assertEqual(self.get(), [])
        self.mock_run.assert_not_called()

    def test_user_options_have_priority(self):
        runtime = ["--js-runtimes", "node:n"]
        self.assertEqual(jsruntime.add_js_runtime(["-i"], runtime), ["-i", *runtime])
        self.assertEqual(jsruntime.add_js_runtime(["-i"], []), ["-i"])
        for options in (
            ["--js-runtimes", "bun"],
            ["--js-runtimes=bun"],
            ["--no-js-runtimes"],
        ):
            self.assertEqual(jsruntime.add_js_runtime(options, runtime), options)


if __name__ == "__main__":
    unittest.main()
