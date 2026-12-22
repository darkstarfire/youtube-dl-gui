"""Check that the backend does not depend on the user interface."""

import subprocess
import sys
import unittest
from pathlib import Path

PATH = Path(__file__).parent

SCRIPT = """
import sys

class Blocker:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("wx", "pubsub"):
            raise ImportError(f"The backend imports {name}")

sys.meta_path.insert(0, Blocker())
sys.path.insert(0, sys.argv[1])

for module in sys.argv[2:]:
    __import__(f"youtube_dl_gui.{module}")
"""

BACKEND_MODULES = (
    "adapters",
    "binaries",
    "downloaders",
    "downloadmanager",
    "events",
    "ffmpegmanager",
    "formats",
    "logmanager",
    "models",
    "optionsmanager",
    "parsers",
    "presets",
    "updatemanager",
    "utils",
)


class TestBackendModules(unittest.TestCase):
    def test_import_without_wx(self):
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(PATH.parent), *BACKEND_MODULES],
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
