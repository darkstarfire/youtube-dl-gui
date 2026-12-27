"""yt-dlg module with the helper process that finishes the update of yt-dlg.

The window only exists if there is an error, see selfupdate.start_update_helper().

"""
from __future__ import annotations

import sys

import wx

from . import wayland
from .darktheme import fix_gtk_icons
from .info import __appname__, __packagename__
from .labels import translate
from .selfupdate import finish_update
from .updatemanager import get_message
from .utils import get_locale_file


class MessageApp(wx.App):
    """Application without windows, only for the messages.

    Args:
        language (str): One of the supported language codes, e.g. "pt_BR".

    """

    def __init__(self, language: str):
        self._language = language
        super().__init__(redirect=False)

    # noinspection PyPep8Naming
    @staticmethod
    def IsDisplayAvailable() -> bool:
        """wxPython 4.2 only looks for an X server."""
        return wx.App.IsDisplayAvailable() or wayland.is_available()

    # noinspection PyPep8Naming
    def OnInit(self) -> bool:
        fix_gtk_icons()
        wayland.fix_decorations()
        wx.Locale.AddCatalogLookupPathPrefix(get_locale_file() or ".")
        translations = wx.Translations()
        translations.SetLanguage(self._language)
        translations.AddCatalog(__packagename__)
        wx.Translations.Set(translations)
        return True


def show_message(message: str) -> None:
    """Show a message of the backend. There must be a wx.App."""
    # The other styles show an icon of the system
    wx.MessageBox(translate(message), __appname__, wx.OK | wx.ICON_NONE)


def main() -> int:
    """Finish the update with the arguments of selfupdate.start_update_helper()."""
    try:
        pid, version, sha256, language = sys.argv[2:]
        process = int(pid)
    except ValueError:
        return 2

    try:
        finish_update(process, version, sha256)
    except Exception as error:  # pylint: disable=broad-except
        # Whatever happens, there is no other window to show it
        app = MessageApp(language)
        show_message(get_message(error))
        del app
        return 1

    return 0
