"""Check that the backend does not depend on the user interface."""

import ast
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
    "changelog",
    "downloaders",
    "downloadmanager",
    "events",
    "ffmpegmanager",
    "formats",
    "jsruntime",
    "links",
    "logmanager",
    "models",
    "optionsmanager",
    "parsers",
    "presets",
    "preview",
    "selfupdate",
    "updatemanager",
    "utils",
)

# controller.py is the boundary: it receives the events of the backend
UI_MODULES = (
    "aboutdialog",
    "app",
    "contrast",
    "controller",
    "darktheme",
    "flagart",
    "icons",
    "labels",
    "mainframe",
    "optionsframe",
    "panels",
    "queuepanel",
    "relauncher",
    "wayland",
    "widgets",
)

# They only have constants, or start the application
OTHER_MODULES = ("__init__", "__main__", "info", "version")


def get_tree(module: str) -> ast.AST:
    path = PATH.parent / "youtube_dl_gui" / f"{module}.py"
    return ast.parse(path.read_text(encoding="utf-8"))


def get_imports(module: str) -> set:
    """Return the imported modules, even the ones imported inside a function."""
    names = set()
    for node in ast.walk(get_tree(module)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                names.add(node.module.split(".")[0])
            else:
                names.update(alias.name for alias in node.names)
    return names


class TestBackendModules(unittest.TestCase):
    def test_import_without_wx(self):
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, str(PATH.parent), *BACKEND_MODULES],
            stderr=subprocess.PIPE,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_every_module_is_classified(self):
        """A new module must be added to one of the lists."""
        modules = {path.stem for path in (PATH.parent / "youtube_dl_gui").glob("*.py")}
        self.assertEqual(modules, {*BACKEND_MODULES, *UI_MODULES, *OTHER_MODULES})

    def test_backend_does_not_import_the_user_interface(self):
        for module in BACKEND_MODULES:
            with self.subTest(module=module):
                self.assertFalse(get_imports(module) & {"wx", "pubsub", *UI_MODULES})

    def test_only_the_controller_changes_of_thread(self):
        users = {
            module
            for module in (*BACKEND_MODULES, *UI_MODULES)
            for node in ast.walk(get_tree(module))
            if isinstance(node, ast.Attribute)
            and node.attr in ("CallAfter", "PostEvent")
        }
        self.assertEqual(users, {"controller"})


if __name__ == "__main__":
    unittest.main()
