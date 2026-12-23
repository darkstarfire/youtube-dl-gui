"""yt-dlg module with the panels of the main window.

The panels don't know each other. They receive the user actions as callbacks and
the main window decides what to do.

"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

import wx
import wx.dataview as dv

from .icons import MOON, STATUS_ICON_SIZE, SUN, get_icon, get_status_icon_name
from .labels import (
    get_eta,
    get_preset_labels,
    get_preview_detail,
    get_result_labels,
    get_speed,
    get_state_label,
    get_status,
    get_title,
    translate,
)
from .models import DownloadItem, DownloadList, DownloadState, Preview
from .preview import is_url
from .widgets import ExtComboBox

_: Callable[[str], str] = wx.GetTranslation

# Spacing in DIP, always use it with FromDIP()
SMALL, MEDIUM, LARGE, EXTRA = 4, 8, 12, 16


def show_menu_below(button: wx.Window, menu: wx.Menu) -> None:
    """Show the menu below the button and destroy it."""
    # On Wayland the position is relative to the parent, not to the button
    rect = button.GetRect()
    button.GetParent().PopupMenu(menu, wx.Point(rect.x, rect.y + rect.height))
    menu.Destroy()


class IconPanel(wx.Panel):
    """Panel with buttons whose icons depend on the theme."""

    # Minimum width in DIP of the buttons without text
    ICON_BUTTON_WIDTH = 36

    def __init__(self, parent: wx.Window, dark: bool = False):
        super().__init__(parent)
        self._dark = dark
        self._icons: dict[wx.Button, str] = {}

    def create_icon_button(self, name: str, tooltip: str) -> wx.Button:
        """Create a button without text, the tooltip explains what it does."""
        button = wx.Button(self, style=wx.BU_EXACTFIT)
        self.set_icon(button, name)
        button.SetToolTip(tooltip)
        # Some versions of wxPython make them too narrow
        width = self.FromDIP(wx.Size(self.ICON_BUTTON_WIDTH, -1)).width
        button.SetMinSize(wx.Size(max(width, button.GetBestSize().width), -1))
        return button

    def set_icon(self, button: wx.Button, name: str) -> None:
        self._icons[button] = name
        button.SetBitmap(get_icon(name, self._dark))

    def set_dark(self, dark: bool) -> None:
        """Load the icons of the theme."""
        self._dark = dark

        for button, name in self._icons.items():
            button.SetBitmap(get_icon(name, dark))


class UrlDropTarget(wx.TextDropTarget):
    """Add the dropped links in their own line."""

    def __init__(self, add_text: Callable[[str], None]):
        super().__init__()
        self._add_text = add_text

    def OnDropText(self, x: int, y: int, data: str) -> bool:
        self._add_text(data)
        return True


def load_thumbnail(path: Path, size: tuple[int, int]) -> wx.BitmapBundle | None:
    """Return the image centered in the given size, keeping its aspect ratio."""
    # Don't show a dialog if wx does not support the image
    no_log = wx.LogNull()
    image = wx.Image(str(path))
    del no_log

    if not image.IsOk():
        return None

    if not image.HasAlpha():
        image.InitAlpha()  # Transparent borders

    bitmaps = []

    # The second one is for the HiDPI screens
    for scale in (1, 2):
        box = wx.Size(size[0] * scale, size[1] * scale)
        ratio = min(box.width / image.GetWidth(), box.height / image.GetHeight())
        width = max(round(image.GetWidth() * ratio), 1)
        height = max(round(image.GetHeight() * ratio), 1)
        scaled = image.Scale(width, height, wx.IMAGE_QUALITY_HIGH)
        scaled.Resize(
            box, wx.Point((box.width - width) // 2, (box.height - height) // 2)
        )
        bitmaps.append(wx.Bitmap(scaled))

    return wx.BitmapBundle.FromBitmaps(*bitmaps)


class PreviewCard(IconPanel):
    """Thumbnail, title and details of a link."""

    # In DIP
    THUMBNAIL_SIZE = (96, 54)

    def __init__(self, parent: wx.Window, dark: bool = False):
        super().__init__(parent, dark)

        thumbnail_size = self.FromDIP(wx.Size(*self.THUMBNAIL_SIZE))
        self.thumbnail = wx.StaticBitmap(self, size=thumbnail_size)
        self.thumbnail.SetMinSize(thumbnail_size)
        # The height must not change when the thumbnail is loaded
        self.SetMinSize(wx.Size(-1, thumbnail_size.height))
        style = wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE
        self.title = wx.StaticText(self, style=style)
        self.title.SetFont(self.title.GetFont().Bold())
        self.detail = wx.StaticText(self, style=style)
        self.open_button = self.create_icon_button("open", _("Open in the browser"))
        self.remove_button = self.create_icon_button("cancel", _("Remove this link"))

        # A long title must not make the window wider
        for text in (self.title, self.detail):
            text.SetMinSize(wx.Size(1, -1))

        texts = wx.BoxSizer(wx.VERTICAL)
        texts.Add(self.title, 0, wx.EXPAND | wx.BOTTOM, self.FromDIP(SMALL))
        texts.Add(self.detail, 0, wx.EXPAND)

        center = wx.ALIGN_CENTER_VERTICAL
        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(self.thumbnail, 0, center | wx.RIGHT, self.FromDIP(MEDIUM))
        sizer.Add(texts, 1, center | wx.RIGHT, self.FromDIP(MEDIUM))
        sizer.Add(self.open_button, 0, center | wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.remove_button, 0, center)
        self.SetSizer(sizer)

    def set_content(
        self, title: str, detail: str, thumbnail: Path | None = None
    ) -> None:
        self.title.SetLabelText(title)
        self.title.SetToolTip(title)
        self.detail.SetLabelText(detail)
        bundle = (
            load_thumbnail(thumbnail, self.THUMBNAIL_SIZE)
            if thumbnail is not None
            else None
        )

        if bundle is not None:
            self.thumbnail.SetBitmap(bundle)

        self.GetSizer().Show(self.thumbnail, bundle is not None)
        self.Layout()


class AddPanel(IconPanel):
    """Links, format and destination of the new downloads.

    Args:
        load_preview: Called with a link when the user stops writing, or with
            an empty string when the preview is obsolete. It returns False
            if there will be no preview.

    """

    MAX_RECENT_PATHS = 5
    # Height in DIP of the list of links
    URLS_HEIGHT = 72
    # Width in DIP
    DOWNLOAD_BUTTON_WIDTH = 64
    # Milliseconds without changes before loading the preview
    PREVIEW_DELAY = 500

    def __init__(
        self,
        parent: wx.Window,
        load_preview: Callable[[str], bool],
        dark: bool = False,
    ):
        super().__init__(parent, dark)

        self._load_preview = load_preview
        self._preview_url = ""
        self._has_preview = False
        self._preview_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_preview_timer, self._preview_timer)

        # The hints don't work with multiline controls
        url_label = wx.StaticText(
            self, label=_("Paste or drop one or more links, one per line")
        )
        self.urls = wx.TextCtrl(
            self,
            size=self.FromDIP(wx.Size(-1, self.URLS_HEIGHT)),
            style=wx.TE_MULTILINE | wx.TE_DONTWRAP,
        )
        self.urls.SetDropTarget(UrlDropTarget(self.add_text))
        self.urls.Bind(wx.EVT_TEXT_PASTE, self._on_paste)
        self.urls.Bind(wx.EVT_TEXT, self._on_urls)

        self.preview = PreviewCard(self, dark)
        self.preview.open_button.Bind(
            wx.EVT_BUTTON, lambda _event: wx.LaunchDefaultBrowser(self._preview_url)
        )
        self.preview.remove_button.Bind(
            wx.EVT_BUTTON, lambda _event: self._remove_previewed_url()
        )

        self.download_button = self.create_icon_button(
            "download",
            f"{_('Download')} (Ctrl+Enter)\n{_('Add to the queue and start')}",
        )
        # The main action of the window
        self.download_button.SetMinSize(
            self.FromDIP(wx.Size(self.DOWNLOAD_BUTTON_WIDTH, -1))
        )
        self.download_menu_button = wx.Button(self, style=wx.BU_EXACTFIT)
        self.set_icon(self.download_menu_button, "dropdown")
        self.download_menu_button.SetToolTip(_("More options"))

        preset_label = wx.StaticText(self, label=_("Format"))
        labels = get_preset_labels()
        self._presets = list(labels)
        self.preset = wx.Choice(self, choices=list(labels.values()))

        path_label = wx.StaticText(self, label=_("Save to"))
        self.path = ExtComboBox(self, self.MAX_RECENT_PATHS, style=wx.CB_READONLY)
        # The width depends on the longest path, let the sizer decide
        self.path.SetMinSize(self.FromDIP(wx.Size(120, -1)))
        self.browse_button = wx.Button(self, label="...", style=wx.BU_EXACTFIT)
        self.browse_button.SetToolTip(_("Choose Directory"))
        self.open_button = self.create_icon_button("folder", _("Open destination"))

        small, medium = self.FromDIP(SMALL), self.FromDIP(MEDIUM)
        center = wx.ALIGN_CENTER_VERTICAL

        # Half of the height of the links, a larger font can need more
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.SetMinSize(self.FromDIP(wx.Size(-1, self.URLS_HEIGHT // 2)))
        buttons.Add(self.download_button, 1, wx.EXPAND)
        buttons.Add(self.download_menu_button, 0, wx.EXPAND)

        url_row = wx.BoxSizer(wx.HORIZONTAL)
        url_row.Add(self.urls, 1, wx.EXPAND | wx.RIGHT, medium)
        url_row.Add(buttons, 0, center)

        options_row = wx.BoxSizer(wx.HORIZONTAL)
        options_row.Add(preset_label, 0, center | wx.RIGHT, small)
        options_row.Add(self.preset, 0, center | wx.RIGHT, self.FromDIP(EXTRA))
        options_row.Add(path_label, 0, center | wx.RIGHT, small)
        options_row.Add(self.path, 1, center | wx.RIGHT, small)
        options_row.Add(self.browse_button, 0, center | wx.RIGHT, small)
        options_row.Add(self.open_button, 0, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(url_label, 0, wx.BOTTOM, small)
        sizer.Add(url_row, 0, wx.EXPAND | wx.BOTTOM, medium)
        sizer.Add(self.preview, 0, wx.EXPAND | wx.BOTTOM, medium)
        sizer.Add(options_row, 0, wx.EXPAND)
        sizer.Hide(self.preview)
        self.SetSizer(sizer)

    def set_dark(self, dark: bool) -> None:
        super().set_dark(dark)
        self.preview.set_dark(dark)

    def get_urls(self) -> list[str]:
        lines = (line.strip() for line in self.urls.GetValue().splitlines())
        return [line for line in lines if line]

    def add_text(self, text: str) -> None:
        """Insert the text at the end, in a new line."""
        value = self.urls.GetValue()
        separator = "\n" if value and not value.endswith("\n") else ""
        self.urls.AppendText(f"{separator}{text.strip()}\n")

    # Preview

    def _on_urls(self, event: wx.CommandEvent) -> None:
        event.Skip()
        # The last link is the one that the user has just added
        lines = self.get_urls()
        url = lines[-1] if lines and is_url(lines[-1]) else ""

        if url != self._preview_url:
            self._preview_url = url
            self._load_preview("")
            self.show_preview(None)
            self.schedule_preview()

    def schedule_preview(self) -> None:
        """Load the preview, if there is a link without preview."""
        if self._preview_url and not self._has_preview:
            self._preview_timer.StartOnce(self.PREVIEW_DELAY)
        else:
            self._preview_timer.Stop()

    def _on_preview_timer(self, _event: wx.TimerEvent) -> None:
        if self._preview_url and self._load_preview(self._preview_url):
            self.preview.set_content(_("Loading preview..."), self._preview_url)
            self._show_card(True)

    def show_preview(self, preview: Preview | None) -> None:
        """Show the preview of the last requested link. None if it has no preview."""
        self._has_preview = preview is not None

        if preview is not None:
            self.preview.set_content(
                preview.title, get_preview_detail(preview), preview.thumbnail
            )

        self._show_card(preview is not None)

    def on_update_started(self) -> None:
        """The preview that was loading has been cancelled."""
        if not self._has_preview:
            self._show_card(False)

    def _show_card(self, show: bool) -> None:
        if show != self.preview.IsShown():
            self.GetSizer().Show(self.preview, show)
            # The rest of the window changes its size
            self.GetParent().Layout()

    def _remove_previewed_url(self) -> None:
        lines = [line for line in self.get_urls() if line != self._preview_url]
        self.urls.SetValue("".join(f"{line}\n" for line in lines))
        self.urls.SetInsertionPointEnd()
        self.urls.SetFocus()

    def stop(self) -> None:
        """Don't load more previews, the window is closing."""
        self._preview_timer.Stop()
        self._preview_url = ""

    # Options

    def get_preset(self) -> str:
        return self._presets[self.preset.GetSelection()]

    def set_preset(self, preset: str) -> None:
        self.preset.SetSelection(self._presets.index(preset))

    def _on_paste(self, event: wx.CommandEvent) -> None:
        """Add a new line after the pasted links."""
        data = wx.TextDataObject()
        has_text = False

        if wx.TheClipboard.Open():
            has_text = wx.TheClipboard.GetData(data)
            wx.TheClipboard.Close()

        if has_text and data.GetText().strip():
            self.urls.WriteText(data.GetText().strip() + "\n")
        else:
            event.Skip()


class QueueModel(dv.DataViewIndexListModel):
    """Model with a snapshot of the sequence of a DownloadList."""

    TITLE, PROGRESS, SPEED, ETA, STATUS = range(5)
    GETTERS: tuple[Callable[[DownloadItem], str | int], ...] = (
        get_title,
        lambda item: int(item.progress),
        get_speed,
        get_eta,
        get_status,
    )

    def __init__(self, downloads: DownloadList, dark: bool = False):
        super().__init__(0)
        self._dark = dark
        self._icons: dict[str, wx.BitmapBundle] = {}
        self._downloads = downloads
        self.items: list[DownloadItem] = []

    def GetColumnType(self, col: int) -> str:
        return {self.PROGRESS: "long", self.STATUS: "wxDataViewIconText"}.get(
            col, "string"
        )

    def GetColumnCount(self) -> int:
        return len(self.GETTERS)

    def GetCount(self) -> int:
        return len(self.items)

    def GetValueByRow(self, row: int, col: int) -> str | int | dv.DataViewIconText:
        item = self.items[row]
        value = self.GETTERS[col](item)

        if col == self.STATUS:
            return dv.DataViewIconText(value, self._get_icon(item))

        return value

    def _get_icon(self, item: DownloadItem) -> wx.BitmapBundle:
        name = get_status_icon_name(item)

        if name not in self._icons:
            self._icons[name] = get_icon(name, self._dark)

        return self._icons[name]

    def set_dark(self, dark: bool) -> None:
        """Load the icons of the theme."""
        self._dark = dark
        self._icons.clear()

        for row in range(len(self.items)):
            self.RowChanged(row)

    def SetValueByRow(self, value, row: int, col: int) -> bool:
        return False

    def sync(self) -> bool:
        """Copy the sequence of the DownloadList.

        Returns:
            False if the view has lost its selection.

        """
        old, new = self.items, self._downloads.get_items()
        self.items = new

        if new[: len(old)] == old:
            for _row in range(len(old), len(new)):
                self.RowAppended()
            return True

        new_ids = {item.object_id for item in new}
        removed = [row for row, item in enumerate(old) if item.object_id not in new_ids]

        if [item for item in old if item.object_id in new_ids] == new:
            self.RowsDeleted(removed)
            return True

        self.Reset(len(new))
        return False

    def update(self, object_ids: Iterable[int]) -> None:
        """Refresh the rows of the given items."""
        for row, item in enumerate(self.items):
            if item.object_id in object_ids:
                self.RowChanged(row)


class QueuePanel(IconPanel):
    """Table of downloads and details of the selected one."""

    # Minimum width in DIP, the title uses the remaining space
    WIDTHS = {
        QueueModel.PROGRESS: 130,
        QueueModel.SPEED: 95,
        QueueModel.ETA: 80,
        QueueModel.STATUS: 170,
    }
    MIN_TITLE_WIDTH = 120

    def __init__(self, parent: wx.Window, downloads: DownloadList, dark: bool = False):
        super().__init__(parent, dark)

        self.view = dv.DataViewCtrl(self, style=dv.DV_MULTIPLE | dv.DV_ROW_LINES)
        self.model = QueueModel(downloads, dark)
        self.view.AssociateModel(self.model)

        labels = (_("Title"), _("Progress"), _("Speed"), _("ETA"), _("Status"))
        self._widths = self._get_widths(labels)
        for column, label in enumerate(labels):
            if column == QueueModel.PROGRESS:
                renderer: dv.DataViewRenderer = dv.DataViewProgressRenderer()
            elif column == QueueModel.STATUS:
                renderer = dv.DataViewIconTextRenderer()
            else:
                renderer = dv.DataViewTextRenderer()
                if column == QueueModel.TITLE:
                    renderer.EnableEllipsize(wx.ELLIPSIZE_MIDDLE)

            self.view.AppendColumn(
                dv.DataViewColumn(
                    label,
                    renderer,
                    column,
                    width=self._widths.get(column, self.FromDIP(self.MIN_TITLE_WIDTH)),
                    align=wx.ALIGN_LEFT,
                    flags=dv.DATAVIEW_COL_RESIZABLE,
                )
            )

        self.empty_text = wx.StaticText(
            self,
            label=_("Paste a link above and press Download to start"),
            style=wx.ALIGN_CENTER_HORIZONTAL,
        )

        self.detail = wx.Panel(self)
        self.detail_text = wx.TextCtrl(
            self.detail,
            size=self.FromDIP(wx.Size(-1, 52)),
            style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        self.retry_button = wx.Button(self.detail, label=_("Try again"))
        self.set_icon(self.retry_button, "retry")
        self.log_button = wx.Button(self.detail, label=_("Log"))
        self.set_icon(self.log_button, "log")

        medium = self.FromDIP(MEDIUM)
        detail_sizer = wx.BoxSizer(wx.HORIZONTAL)
        detail_sizer.Add(self.detail_text, 1, wx.EXPAND | wx.RIGHT, medium)
        detail_sizer.Add(
            self.retry_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, medium
        )
        detail_sizer.Add(self.log_button, 0, wx.ALIGN_CENTER_VERTICAL)
        self.detail.SetSizer(detail_sizer)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.view, 1, wx.EXPAND)
        sizer.AddStretchSpacer(1)
        sizer.Add(self.empty_text, 0, wx.ALIGN_CENTER_HORIZONTAL)
        sizer.AddStretchSpacer(1)
        sizer.Add(self.detail, 0, wx.EXPAND | wx.TOP, medium)
        self.SetSizer(sizer)

        self.view.Bind(wx.EVT_SIZE, self._on_size)
        self.sync()

    def _get_widths(self, headers: tuple[str, ...]) -> dict[int, int]:
        """Return the width in pixels needed by the translated texts."""
        texts = {column: [headers[column]] for column in self.WIDTHS}
        texts[QueueModel.STATUS].extend(map(get_state_label, DownloadState))
        texts[QueueModel.STATUS].extend(get_result_labels().values())
        icons = {QueueModel.STATUS: self.FromDIP(STATUS_ICON_SIZE + MEDIUM)}
        margin = self.FromDIP(EXTRA)
        # Some themes use a bold font for the headers
        font = self.GetFont().Bold()

        return {
            column: max(
                self.FromDIP(width),
                *(
                    self.GetFullTextExtent(text, font)[0]
                    + margin
                    + icons.get(column, 0)
                    for text in texts[column]
                ),
            )
            for column, width in self.WIDTHS.items()
        }

    def _on_size(self, event: wx.SizeEvent) -> None:
        event.Skip()
        # Don't read the width of the last column, GTK gives it the unused space
        used = self._widths[QueueModel.STATUS] + sum(
            self.view.GetColumn(column).GetWidth() or width
            for column, width in self._widths.items()
            if column != QueueModel.STATUS
        )
        # Leave some space for the vertical scrollbar
        width = event.GetSize().width - used - self.FromDIP(EXTRA)
        self.view.GetColumn(QueueModel.TITLE).SetWidth(
            max(width, self.FromDIP(self.MIN_TITLE_WIDTH))
        )

    def set_dark(self, dark: bool) -> None:
        super().set_dark(dark)
        self.model.set_dark(dark)

    def get_selection(self) -> list[DownloadItem]:
        """Return the selected items in the order of the queue."""
        rows = sorted(self.model.GetRow(item) for item in self.view.GetSelections())
        return [
            self.model.items[row] for row in rows if 0 <= row < len(self.model.items)
        ]

    def select(self, object_ids: Iterable[int]) -> None:
        self.view.UnselectAll()

        for row, item in enumerate(self.model.items):
            if item.object_id in object_ids:
                self.view.Select(self.model.GetItem(row))

    def sync(self) -> None:
        """Show the current sequence of the queue."""
        selected = {item.object_id for item in self.get_selection()}

        if not self.model.sync():
            self.select(selected)

        sizer = self.GetSizer()
        is_empty = not self.model.items
        sizer.Show(0, not is_empty)
        for index in (1, 2, 3):
            sizer.Show(index, is_empty)
        self.update_detail()

    def update(self, object_ids: Iterable[int]) -> None:
        self.model.update(object_ids)
        self.update_detail()

    def update_detail(self) -> None:
        """Show the detail only for one item with a message."""
        selection = self.get_selection()
        message = translate(selection[0].error_message) if len(selection) == 1 else ""

        if message:
            # Don't lose the selection of the text
            if message != self.detail_text.GetValue():
                self.detail_text.SetValue(message)
            self.retry_button.Enable(selection[0].state.is_finished)

        self.GetSizer().Show(self.detail, bool(message))
        self.Layout()


class ActionBar(IconPanel):
    """Actions for the selected downloads."""

    def __init__(self, parent: wx.Window, dark: bool = False):
        super().__init__(parent, dark)

        self._can_resume: bool | None = None

        self.pause = self._create_button(_("Pause"), "pause")
        self.cancel = self._create_button(_("Cancel"), "cancel")
        self.remove = self._create_button(_("Remove"), "remove")
        self.open_file = self._create_button(_("Open file"), "open")
        self.clear = self._create_button(_("Clear completed"), "clear")
        self.more = self.create_icon_button("more", _("More actions"))

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        for button in (self.pause, self.cancel, self.remove, self.open_file):
            sizer.Add(button, 0, wx.RIGHT, self.FromDIP(SMALL))
        sizer.AddStretchSpacer(1)
        sizer.Add(self.clear, 0, wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.more, 0, wx.EXPAND)
        self.SetSizer(sizer)

    def _create_button(self, label: str, icon: str) -> wx.Button:
        button = wx.Button(self, label=label)
        self.set_icon(button, icon)
        return button

    def set_can_resume(self, can_resume: bool) -> None:
        """Change the function of the pause button."""
        if can_resume != self._can_resume:
            self._can_resume = can_resume
            self.pause.SetLabel(_("Resume") if can_resume else _("Pause"))
            self.set_icon(self.pause, "play" if can_resume else "pause")
            self.Layout()


class Footer(IconPanel):
    """Summary of the queue and global actions."""

    def __init__(self, parent: wx.Window, dark: bool = False):
        super().__init__(parent, dark)

        self._is_running: bool | None = None

        self.text = wx.StaticText(self, style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
        self.run = wx.Button(self)
        self.settings = self.create_icon_button("settings", _("Settings"))
        self.theme = self.create_icon_button(SUN, "")
        self._update_theme_button()

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(
            self.text, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(MEDIUM)
        )
        sizer.Add(self.run, 0, wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.theme, 0, wx.EXPAND | wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.settings, 0, wx.EXPAND)
        self.SetSizer(sizer)
        self.set_running(False)

    def set_dark(self, dark: bool) -> None:
        super().set_dark(dark)
        self._update_theme_button()

    def _update_theme_button(self) -> None:
        """Show the current theme, the button selects the other one."""
        self.set_icon(self.theme, MOON if self._dark else SUN)
        self.theme.SetToolTip(
            _("Switch to the light theme")
            if self._dark
            else _("Switch to the dark theme")
        )

    def set_text(self, text: str) -> None:
        if text != self.text.GetLabel():
            self.text.SetLabel(text)
            self.text.SetToolTip(text)

    def set_running(self, is_running: bool) -> None:
        if is_running != self._is_running:
            self._is_running = is_running
            self.run.SetLabel(_("Stop all") if is_running else _("Start queue"))
            self.set_icon(self.run, "stop" if is_running else "play")
            self.Layout()
