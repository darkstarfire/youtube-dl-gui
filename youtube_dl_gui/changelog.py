"""yt-dlg module with the changes of the installed version.

They are read from the ChangeLog of the project. The executables, the AppImages and the
packages have a copy of it, created by "setup.py build_trans".

"""
from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

FILE_NAME = "ChangeLog"
PACKAGE_PATH = Path(__file__).parent

# The one of the source code is newer than its copy
PATHS = (
    PACKAGE_PATH.parent / FILE_NAME,
    PACKAGE_PATH / "data" / FILE_NAME,
)

UNRELEASED = "Unreleased"

TITLE_PATTERN = re.compile(r"## \[(?P<name>[^]]+)](?: - (?P<date>\S+))?")


class Release(NamedTuple):
    """Changes of a version, grouped by their kind (Added, Changed, Fixed...)."""

    name: str
    date: str
    changes: dict[str, list[str]]


def parse(text: str) -> list[Release]:
    """Return the versions that have changes, in the order of the file."""
    releases: list[Release] = []
    changes: list[str] | None = None

    for full_line in text.splitlines():
        line = full_line.strip()
        title = TITLE_PATTERN.match(line)

        if title:
            releases.append(Release(title["name"], title["date"] or "", {}))
            changes = None
        elif line.startswith("## "):
            changes = None
        elif line.startswith("### ") and releases:
            changes = releases[-1].changes.setdefault(line[4:].strip(), [])
        elif line.startswith("- ") and changes is not None:
            changes.append(line[2:].replace("`", "").strip())
        elif changes and line and full_line.startswith(" "):
            # The change continues in other line
            changes[-1] += f" {line}"

    return [release for release in releases if any(release.changes.values())]


def get_changes(version: str) -> list[Release]:
    """Return the changes of the version, and the ones that have not been released yet.

    The list is empty if they are not available.

    """
    for path in PATHS:
        try:
            releases = parse(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue

        # It can be the file of other project if yt-dlg is installed as a package
        if any(release.name == version for release in releases):
            return [item for item in releases if item.name in (UNRELEASED, version)]

    return []
