"""yt-dlg module with the window that describes yt-dlg and its history."""
from __future__ import annotations

from typing import Callable

import wx
import wx.adv

from .changelog import Release, get_changes
from .contrast import ensure_contrast
from .darktheme import Button, dark_mode, get_list_colours
from .icons import ABOUT_ICON_SIZE, get_app_icon
from .info import (
    __appname__,
    __author__,
    __githubrepo__,
    __githuburl__,
    __licensefull__,
    __maintainer__,
    __originalmaintainer__,
    __originalrepo__,
    __originalurl__,
    __originalversion__,
)
from .panels import EXTRA, LARGE, MEDIUM
from .version import __version__

_: Callable[[str], str] = wx.GetTranslation


class AboutPage(wx.Panel):
    """Page with paragraphs and rows of information."""

    # In DIP
    TEXT_WIDTH = 400

    def __init__(self, parent: wx.Window):
        super().__init__(parent)
        self._sizer = wx.BoxSizer(wx.VERTICAL)
        self._grid: wx.FlexGridSizer | None = None
        border = wx.BoxSizer(wx.VERTICAL)
        border.Add(self._sizer, 1, wx.EXPAND | wx.ALL, self.FromDIP(EXTRA))
        self.SetSizer(border)

    def add_text(self, text: str) -> None:
        control = wx.StaticText(self, label=text)
        control.Wrap(self.FromDIP(self.TEXT_WIDTH))
        self._sizer.Add(control, 0, wx.BOTTOM, self.FromDIP(LARGE))
        self._grid = None

    def add_row(self, label: str, value: str, url: str = "") -> None:
        """Add a value, it's a link if there is an url."""
        if self._grid is None:
            gap = self.FromDIP(wx.Size(LARGE, MEDIUM))
            self._grid = wx.FlexGridSizer(2, gap)
            self._sizer.Add(self._grid, 0, wx.BOTTOM, self.FromDIP(LARGE))

        control: wx.Window
        if url:
            control = wx.adv.HyperlinkCtrl(self, label=value, url=url)
        else:
            control = wx.StaticText(self, label=value)

        center = wx.ALIGN_CENTER_VERTICAL
        self._grid.Add(wx.StaticText(self, label=label), 0, center)
        self._grid.Add(control, 0, center)


class ChangesPage(wx.Panel):
    """Page with the changes of the installed version."""

    def __init__(self, parent: wx.Window):
        super().__init__(parent)
        self.releases = get_changes(__version__)
        # Without wx.TE_RICH2 there is only one font on Windows
        self.text = wx.TextCtrl(
            self, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2
        )
        medium = self.FromDIP(MEDIUM)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.text, 1, wx.EXPAND | wx.ALL, medium)
        sizer.Add(
            wx.adv.HyperlinkCtrl(
                self, label=f"{__githubrepo__}/releases", url=f"{__githuburl__}releases"
            ),
            0,
            wx.LEFT | wx.RIGHT | wx.BOTTOM,
            medium,
        )
        self.SetSizer(sizer)

    def show_changes(self, dark: bool) -> None:
        """Write the changes. Call it after changing the colours of the widgets."""
        background, foreground, _highlight = get_list_colours(dark)
        foreground = ensure_contrast(foreground, background)
        self.text.SetBackgroundColour(background)
        self.text.SetForegroundColour(foreground)
        self.text.Clear()

        font = self.text.GetFont()
        self._styles = {
            is_title: wx.TextAttr(
                foreground, background, font.Bold() if is_title else font
            )
            for is_title in (False, True)
        }

        if self.releases:
            for index, release in enumerate(self.releases):
                self._write("\n\n" if index else "")
                self._write_release(release)
        else:
            self._write(
                _(
                    "The list of changes is not available here. "
                    "You can read it on the page of the project."
                )
            )

        self.text.SetInsertionPoint(0)
        self.text.ShowPosition(0)

    def _write_release(self, release: Release) -> None:
        self._write(" - ".join(filter(None, release[:2])), is_title=True)

        for kind, changes in release.changes.items():
            self._write(f"\n\n{kind}", is_title=True)

            for change in changes:
                self._write(f"\n\u2022 {change}")

    def _write(self, text: str, is_title: bool = False) -> None:
        self.text.SetDefaultStyle(self._styles[is_title])
        self.text.AppendText(text)


class AboutDialog(wx.Dialog):
    """Version, maintainer, original project and license of yt-dlg."""

    def __init__(
        self,
        parent: wx.Window | None,
        dark: bool = False,
    ):
        super().__init__(parent, title=_("About"))

        header = wx.BoxSizer(wx.HORIZONTAL)
        header.Add(
            wx.StaticBitmap(self, bitmap=get_app_icon(ABOUT_ICON_SIZE)),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            self.FromDIP(LARGE),
        )
        name = wx.StaticText(self, label=f"{__appname__} {__version__}")
        name.SetFont(name.GetFont().Bold().Scaled(1.5))
        header.Add(name, 0, wx.ALIGN_CENTER_VERTICAL)

        self.book = wx.Notebook(self)
        self.book.AddPage(self._create_about_page(), _("About"))
        self.changes = ChangesPage(self.book)
        self.book.AddPage(self.changes, _("What's new"))
        self.book.AddPage(self._create_history_page(), _("History"))
        self.book.AddPage(self._create_license_page(), _("License"))

        # Don't use the stock labels, they follow the language of the system
        close_button = Button(self, wx.ID_CANCEL, _("Close"))
        close_button.SetDefault()

        large = self.FromDIP(LARGE)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(header, 0, wx.ALL, large)
        sizer.Add(self.book, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, large)
        sizer.Add(close_button, 0, wx.ALIGN_RIGHT | wx.ALL, large)
        self.SetSizerAndFit(sizer)
        dark_mode(self, dark)
        self.changes.show_changes(dark)
        self.CentreOnParent()

    def _create_about_page(self) -> AboutPage:
        page = AboutPage(self.book)
        page.add_text(
            _(
                "A cross platform front-end GUI for yt-dlp, also compatible with "
                "youtube-dl, written in wxPython Phoenix"
            )
        )
        page.add_row(_("Maintainer"), __maintainer__)
        page.add_row(_("Project"), __githubrepo__, __githuburl__)
        page.add_row(_("Forked from"), __originalrepo__, __originalurl__)
        return page

    def _create_history_page(self) -> AboutPage:
        """The project before the fork."""
        page = AboutPage(self.book)
        page.add_text(
            _(
                "This version continues the work of the original project "
                "and its developers."
            )
        )
        page.add_row(_("Original project"), __originalrepo__, __originalurl__)
        page.add_row(_("Last version"), __originalversion__)
        page.add_row(_("Author"), __author__)
        page.add_row(_("Maintainer"), __originalmaintainer__)
        page.add_text(_("see AUTHORS file for the complete list."))
        return page

    def _create_license_page(self) -> wx.Panel:
        page = wx.Panel(self.book)
        text = wx.TextCtrl(
            page,
            value=__licensefull__.strip(),
            style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(text, 1, wx.EXPAND | wx.ALL, self.FromDIP(MEDIUM))
        page.SetSizer(sizer)
        return page
