"""Contains test cases for the jsruntime.py module."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_binaries import FakeResponse, TempDirTestCase, create_zip
from youtube_dl_gui import binaries, ffmpegmanager, jsruntime

RUNTIME = jsruntime.JsRuntime("node", Path("n"), "22.1.0", in_path=True)
NEW_HELP = b"  --js-runtimes RUNTIME[:PATH]  Additional JavaScript runtime"


VERSIONS = {
    "deno": b"deno 2.9.10 (stable, release, x86_64)\nv8 14.0\n",
    "node": b"v22.1.0\n",
    "qjs": b"QuickJS version 2024-01-13\nusage: qjs\n",
    "bun": b"1.3.0\n",
}


class RuntimeTestCase(TempDirTestCase):
    """The runtimes are files, their content is the output with the version."""

    def setUp(self):
        super().setUp()
        self.managed = self.path / "data" / "deno"
        self.extra = self.path / "homebrew"
        self.in_path = {}
        jsruntime._get_version.cache_clear()

        def which(name, path=None):
            binary = self.extra / name
            if path is None:
                return self.in_path.get(name)
            return str(binary) if path == str(self.extra) and binary.exists() else None

        for target, name, value in (
            (jsruntime.shutil, "which", which),
            (jsruntime, "MACOS_EXTRA_PATHS", (str(self.extra),)),
            (jsruntime, "_run", lambda command: Path(command[0]).read_bytes()),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def create(self, directory: Path, name: str, content: bytes = b"") -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / name
        path.write_bytes(content or VERSIONS[name])
        return path

    def add(self, name: str, content: bytes = b"") -> Path:
        path = self.create(self.path / "bin", name, content)
        self.in_path[name] = str(path)
        return path

    def find(self, platform: str = "linux"):
        with mock.patch.object(jsruntime.sys, "platform", platform):
            return jsruntime.find_js_runtime(self.managed)


class TestFindRuntime(RuntimeTestCase):
    def test_priority(self):
        self.assertIsNone(self.find())

        for binary, name, version in (
            ("bun", "bun", "1.3.0"),
            ("qjs", "quickjs", "2024-01-13"),
            ("node", "node", "22.1.0"),
        ):
            path = self.add(binary)
            for platform in ("win32", "darwin", "linux"):
                with self.subTest(binary=binary, platform=platform):
                    runtime = self.find(platform)
                    self.assertEqual((runtime.name, runtime.version), (name, version))
                    self.assertEqual(
                        runtime.options, ["--js-runtimes", f"{name}:{path}"]
                    )

        self.add("deno")
        self.assertEqual(self.find().name, "deno")
        # yt-dlp finds it by itself
        self.assertEqual(self.find().options, [])

    def test_managed_deno(self):
        self.add("node")
        path = self.create(self.managed, jsruntime.DENO_BIN, VERSIONS["deno"])
        runtime = self.find()
        self.assertTrue(runtime.is_managed)
        self.assertEqual(runtime.options, ["--js-runtimes", f"deno:{path}"])

        self.add("deno")
        self.assertFalse(self.find().is_managed)

    def test_old_versions_are_skipped(self):
        self.add("deno", b"deno 1.46.3 (stable)\n")
        self.add("node", b"v18.20.4\n")
        self.add("qjs", b"QuickJS version 2021-03-27\n")
        self.add("bun", b"1.2.10\n")
        self.assertIsNone(self.find())
        # Both files can have the same modification time in Windows
        jsruntime._get_version.cache_clear()
        self.add("bun", b"1.2.11 \n")
        self.assertEqual(self.find().name, "bun")

    def test_quickjs_ng(self):
        """Its versions are not dates."""
        self.add("qjs", b"QuickJS-ng version 0.11.0\n")
        self.assertEqual(self.find().version, "0.11.0")

    def test_unknown_version(self):
        self.add("node", b"custom build\n")
        self.assertEqual((self.find().name, self.find().version), ("node", ""))

    def test_broken_runtime(self):
        self.add("node")
        self.add("bun")
        with mock.patch.object(jsruntime, "_run", return_value=None):
            self.assertIsNone(self.find())
        jsruntime._get_version.cache_clear()
        (self.path / "bin" / "node").unlink()
        self.assertEqual(self.find().name, "bun")

    def test_macos_extra_paths(self):
        path = self.create(self.extra, "deno")
        self.assertIsNone(self.find("linux"))
        self.assertEqual(self.find("darwin").options, ["--js-runtimes", f"deno:{path}"])


class TestInstallDeno(RuntimeTestCase):
    URL = "https://github.com/deno.zip"

    def setUp(self):
        super().setUp()
        self.responses = {}
        system = "Windows" if os.name == "nt" else "Linux"

        for target, name, value in (
            (binaries, "urlopen", self.urlopen),
            (ffmpegmanager.platform, "system", lambda: system),
            (ffmpegmanager.platform, "machine", lambda: "x86_64"),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def urlopen(self, request, timeout):
        return FakeResponse(self.responses[request.full_url], request.full_url)

    def publish(self, content: bytes = b"deno 2.9.10\n", digest: str = ""):
        data = create_zip(
            self.path / "published", {jsruntime.DENO_BIN: content}
        ).read_bytes()
        asset = {
            "name": jsruntime.DENO_BUILDS[ffmpegmanager.get_platform()],
            "digest": f"sha256:{digest or hashlib.sha256(data).hexdigest()}",
            "browser_download_url": self.URL,
        }
        api = "https://api.github.com/repos/denoland/deno/releases/latest"
        self.responses[api] = json.dumps({"assets": [asset]}).encode()
        self.responses[self.URL] = data

    def install(self, **kwargs):
        return jsruntime.install_deno(self.managed, **kwargs)

    def assert_not_replaced(self, error, **kwargs):
        path = self.create(self.managed, jsruntime.DENO_BIN, b"deno 2.3.0")
        with self.assertRaises(error):
            self.install(**kwargs)
        self.assertEqual(path.read_bytes(), b"deno 2.3.0")
        self.assertEqual(list(self.managed.iterdir()), [path])

    def test_install_and_update(self):
        for version in ("2.9.10", "2.10.0"):
            self.publish(f"deno {version}\n".encode())
            progress = mock.Mock()
            runtime = self.install(progress=progress)
            self.assertEqual(runtime.version, version)
            jsruntime._get_version.cache_clear()
            self.assertEqual(self.find(), runtime)
            self.assertEqual(list(self.managed.iterdir()), [runtime.path])
            progress.assert_called()

            if os.name != "nt":
                self.assertTrue(os.access(runtime.path, os.X_OK))

    def test_problems(self):
        self.publish(digest="0" * 64)
        self.assert_not_replaced(binaries.ChecksumError)
        self.publish(b"deno 1.0.0")
        self.assert_not_replaced(binaries.BinaryError)
        self.publish()
        self.assert_not_replaced(binaries.CancelledError, cancelled=lambda: True)

    def test_systems(self):
        for system in ("Windows", "Linux", "Darwin"):
            for machine in ("x86_64", "arm64"):
                self.assertTrue(jsruntime.can_install_deno(system, machine))
        self.assertFalse(jsruntime.can_install_deno("Windows", "x86"))

        with mock.patch.object(ffmpegmanager.platform, "machine", lambda: "armv7l"):
            with self.assertRaises(ffmpegmanager.UnsupportedPlatformError):
                self.install()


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
        patcher = mock.patch.object(jsruntime, "find_js_runtime", return_value=RUNTIME)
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
        self.mock_find.return_value = None
        self.assertEqual(self.get(), [])
        # yt-dlp finds it by itself
        self.mock_find.return_value = jsruntime.JsRuntime(
            "deno", Path("d"), in_path=True
        )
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
