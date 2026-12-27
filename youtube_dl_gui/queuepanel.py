"""yt-dlg module with the list of downloads of the main window.

Every download is a row with its preview, its progress and its own buttons. The
rows can be dragged to change the order of the queue.

"""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

import wx

from .contrast import blend, ensure_contrast
from .darktheme import Button, dark_mode, get_list_colours
from .icons import get_icon, get_placeholder, get_status_icon_name
from .labels import get_detail, get_progress, get_title, translate
from .models import DownloadItem, DownloadList, DownloadState
from .panels import LARGE, MEDIUM, SMALL, IconPanel

_: Callable[[str], str] = wx.GetTranslation


def _ignore(*_args: Any) -> None:
    """Default callback."""


@dataclass
class QueueCallbacks:
    """Actions of the user, the main window decides what to do.

    Attributes:
        download, remove: Buttons of a row, with the object_id.

        move: Rows dropped, with their object_ids and the object_id of the
            next row or None.

        select, activate, show_menu: Without arguments, see get_selection().

    """

    download: Callable[[int], Any] = _ignore
    remove: Callable[[int], Any] = _ignore
    move: Callable[[list[int], int | None], Any] = _ignore
    select: Callable[[], Any] = _ignore
    activate: Callable[[], Any] = _ignore
    show_menu: Callable[[], Any] = _ignore


def load_thumbnail(path: Path, size: tuple[int, int]) -> wx.BitmapBundle | None:
    """Return the image centered in the given size, keeping its aspect ratio."""
    # Don't show a dialog if wx does not support the image
    no_log = wx.LogNull()
    image = wx.Image()
    # The JPEG images are decoded faster with a similar size
    image.SetOption(wx.IMAGE_OPTION_MAX_WIDTH, size[0] * 4)
    image.SetOption(wx.IMAGE_OPTION_MAX_HEIGHT, size[1] * 4)
    image.LoadFile(str(path))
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


class Line(wx.Panel):
    """Colored line between two rows. It must not take the focus of the list."""

    HEIGHT = 2  # In DIP

    def __init__(self, parent: wx.Window):
        super().__init__(parent)
        self.SetMinSize(self.FromDIP(wx.Size(-1, self.HEIGHT)))

    # noinspection PyPep8Naming
    def AcceptsFocus(self) -> bool:
        return False

    # noinspection PyPep8Naming
    def AcceptsFocusFromKeyboard(self) -> bool:
        return False


class ItemRow(IconPanel):
    """Preview, progress and buttons of a download."""

    # In DIP
    THUMBNAIL_SIZE = (96, 54)
    GAUGE_SIZE = (140, 8)

    def __init__(self, parent: wx.Window, item: DownloadItem, dark: bool = False):
        super().__init__(parent, dark)

        self.item = item
        self.has_thumbnail = False
        self.is_selected = False
        self._status = ""
        self._thumbnail: Path | None = None

        size = self.FromDIP(wx.Size(*self.THUMBNAIL_SIZE))
        self.thumbnail = wx.StaticBitmap(
            self, bitmap=get_placeholder(self.THUMBNAIL_SIZE, dark), size=size
        )
        self.thumbnail.SetMinSize(size)

        style = wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE
        self.title = wx.StaticText(self, style=style)
        self.title.SetFont(self.title.GetFont().Bold())
        self.detail = wx.StaticText(self, style=style)
        self.status_icon = wx.StaticBitmap(self, bitmap=get_icon("READY", dark))
        self.status = wx.StaticText(self, style=style)
        self.gauge = wx.Gauge(
            self, size=self.FromDIP(wx.Size(*self.GAUGE_SIZE)), style=wx.GA_SMOOTH
        )
        self.gauge.SetMinSize(self.FromDIP(wx.Size(*self.GAUGE_SIZE)))

        self.download_button = self.create_icon_button(
            "download", _("Download only this video")
        )
        self.remove_button = self.create_icon_button(
            "remove", _("Remove only this video")
        )

        # A long text must not make the window wider
        for text in (self.title, self.detail, self.status):
            text.SetMinSize(wx.Size(1, -1))

        center = wx.ALIGN_CENTER_VERTICAL
        small, medium = self.FromDIP(SMALL), self.FromDIP(MEDIUM)

        progress = wx.BoxSizer(wx.HORIZONTAL)
        progress.Add(self.status_icon, 0, center | wx.RIGHT, small)
        progress.Add(self.status, 1, center | wx.RIGHT, medium)
        progress.Add(
            self.gauge, 0, center | wx.RESERVE_SPACE_EVEN_IF_HIDDEN | wx.RIGHT, small
        )

        texts = wx.BoxSizer(wx.VERTICAL)
        texts.Add(self.title, 0, wx.EXPAND)
        texts.Add(self.detail, 0, wx.EXPAND | wx.TOP | wx.BOTTOM, small // 2)
        texts.Add(progress, 0, wx.EXPAND)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(self.thumbnail, 0, center | wx.ALL, small)
        row.Add(texts, 1, center | wx.LEFT | wx.RIGHT, small)
        row.Add(self.download_button, 0, center | wx.RIGHT, small)
        row.Add(self.remove_button, 0, center | wx.RIGHT, medium)

        self.separator = Line(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(row, 1, wx.EXPAND)
        sizer.Add(self.separator, 0, wx.EXPAND)
        self.SetSizer(sizer)

    @property
    def mouse_windows(self) -> list[wx.Window]:
        """Windows used to select and to drag the row: all but the buttons."""
        others = (self.download_button, self.remove_button, self.separator)
        return [self, *(child for child in self.GetChildren() if child not in others)]

    def update(self, can_download: bool) -> None:
        """Show the current values of the download, only if they are different."""
        item = self.item
        state = item.state

        for control, text in (
            (self.title, get_title(item)),
            (self.detail, get_detail(item)),
            (self.status, get_progress(item)),
        ):
            if control.GetLabelText() != text:
                control.SetLabelText(text)
                control.SetToolTip(text)

        status = get_status_icon_name(item)

        if status != self._status:
            self._status = status
            self.status_icon.SetBitmap(get_icon(status, self._dark))

        progress = min(max(int(item.progress), 0), 100)

        if self.gauge.GetValue() != progress:
            self.gauge.SetValue(progress)

        if self.gauge.IsShown() != state.is_active:
            self.gauge.Show(state.is_active)

        self.download_button.Enable(
            can_download and not state.is_active and state is not DownloadState.QUEUED
        )
        self._load_thumbnail()

    def _load_thumbnail(self) -> None:
        preview = self.item.preview
        path = preview.thumbnail if preview is not None else None

        if path is not None and path != self._thumbnail:
            # Don't try it again if the image is not valid
            self._thumbnail = path
            bundle = load_thumbnail(path, self.THUMBNAIL_SIZE)

            if bundle is not None:
                self.thumbnail.SetBitmap(bundle)
                self.has_thumbnail = True

    def set_dark(self, dark: bool) -> None:
        super().set_dark(dark)
        self.status_icon.SetBitmap(get_icon(self._status or "READY", dark))

        if not self.has_thumbnail:
            self.thumbnail.SetBitmap(get_placeholder(self.THUMBNAIL_SIZE, dark))

    def update_colours(self) -> None:
        background, foreground, highlight = get_list_colours(self._dark)
        secondary = blend(foreground, background, 0.25)
        self.separator.SetBackgroundColour(blend(background, foreground, 0.12))

        if self.is_selected:
            background = blend(background, highlight, 0.3)
            secondary = foreground

        # The colours of the system can be too similar
        foreground = ensure_contrast(foreground, background)
        secondary = ensure_contrast(secondary, background)
        self.SetBackgroundColour(background)

        for child in self.mouse_windows[1:]:
            if child is not self.gauge:
                child.SetBackgroundColour(background)
                child.SetForegroundColour(
                    secondary if child is self.detail else foreground
                )

        self.Refresh()

    def set_selected(self, is_selected: bool) -> None:
        if is_selected != self.is_selected:
            self.is_selected = is_selected
            self.update_colours()


class QueuePanel(IconPanel):
    """List of downloads and details of the error of the selected one."""

    # In DIP, distance before the drag starts and size of the zone that scrolls
    DRAG_DISTANCE = 6
    SCROLL_ZONE = 24
    SCROLL_INTERVAL = 60  # milliseconds
    # Rows created at once, the rest of them wait for the pending events
    ROWS_PER_STEP = 30

    def __init__(
        self,
        parent: wx.Window,
        downloads: DownloadList,
        dark: bool = False,
        callbacks: QueueCallbacks | None = None,
    ):
        super().__init__(parent, dark)

        self.callbacks = callbacks or QueueCallbacks()
        self._downloads = downloads
        self._can_download = True
        self.items: list[DownloadItem] = []
        self.rows: dict[int, ItemRow] = {}
        self._selection: set[int] = set()
        self._anchor: int | None = None

        # Drag and drop
        self._pressed: int | None = None
        self._drag_start = wx.Point()
        self._drag_y = 0
        self._is_dragging = False
        self._scroll_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_scroll_timer, self._scroll_timer)

        # wx.ScrolledWindow is a panel, it would give the focus to the first button
        self.view = wx.ScrolledCanvas(
            self, style=wx.VSCROLL | wx.BORDER_THEME | wx.TAB_TRAVERSAL
        )
        self.view.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.view.SetScrollRate(0, self.FromDIP(LARGE))
        self.view.Bind(wx.EVT_MOTION, self._on_drag)
        self.view.Bind(wx.EVT_LEFT_UP, self._on_drop)
        self.view.Bind(wx.EVT_MOUSE_CAPTURE_LOST, lambda _event: self.cancel_drag(True))
        self.view.Bind(wx.EVT_LEFT_DOWN, self._on_empty_space)
        # The line before the first row, the other ones are part of the rows
        self.first_line = Line(self.view)
        self._marker: wx.Window | None = None

        self.empty_text = wx.StaticText(
            self,
            label=_("Paste a link above to add it to the list"),
            style=wx.ALIGN_CENTER_HORIZONTAL,
        )

        self.detail = wx.Panel(self)
        self.detail_text = wx.TextCtrl(
            self.detail,
            size=self.FromDIP(wx.Size(-1, 52)),
            style=wx.TE_MULTILINE | wx.TE_READONLY,
        )
        self.retry_button = Button(self.detail, label=_("Try again"))
        self.set_icon(self.retry_button, "retry")
        self.log_button = Button(self.detail, label=_("Log"))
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

        self.update_colours()
        self.sync()

    # Content

    def _create_row(self, item: DownloadItem) -> ItemRow:
        row = ItemRow(self.view, item, self._dark)
        object_id = item.object_id
        row.download_button.Bind(
            wx.EVT_BUTTON, lambda _event: self.callbacks.download(object_id)
        )
        # The handler deletes the button that sends the event
        row.remove_button.Bind(
            wx.EVT_BUTTON,
            lambda _event: wx.CallLater(1, self.callbacks.remove, object_id),
        )

        for window in row.mouse_windows:
            window.Bind(
                wx.EVT_LEFT_DOWN, lambda event: self._on_press(event, object_id)
            )
            window.Bind(wx.EVT_MOTION, self._on_drag)
            window.Bind(wx.EVT_LEFT_UP, self._on_drop)
            window.Bind(wx.EVT_LEFT_DCLICK, lambda _event: self.callbacks.activate())
            window.Bind(
                wx.EVT_CONTEXT_MENU, lambda _event: self._on_context_menu(object_id)
            )

        dark_mode(row, self._dark)
        row.is_selected = object_id in self._selection
        row.update(self._can_download)
        row.update_colours()
        return row

    def sync(self) -> None:
        """Show the current sequence of the queue."""
        self.items = self._downloads.get_items()
        object_ids = {item.object_id for item in self.items}
        self._selection &= object_ids

        if not self._selection:
            self.cancel_drag()

        # It can be in a row that will be destroyed
        self._set_marker(None)
        self.view.Freeze()

        try:
            for object_id in [key for key in self.rows if key not in object_ids]:
                self.rows.pop(object_id).Destroy()

            missing = [item for item in self.items if item.object_id not in self.rows]

            for item in missing[: self.ROWS_PER_STEP]:
                self.rows[item.object_id] = self._create_row(item)

            sizer = self.view.GetSizer()
            sizer.Clear()
            sizer.Add(self.first_line, 0, wx.EXPAND)

            for item in self.items:
                row = self.rows.get(item.object_id)
                if row is not None:
                    sizer.Add(row, 0, wx.EXPAND)
        finally:
            self.view.Thaw()

        if len(missing) > self.ROWS_PER_STEP:
            wx.CallLater(1, self._continue_sync)

        main_sizer = self.GetSizer()
        main_sizer.Show(0, bool(self.items))
        for index in (1, 2, 3):
            main_sizer.Show(index, not self.items)

        self.update_detail()
        self.Layout()
        self.view.FitInside()
        self.view.Layout()

    def _continue_sync(self) -> None:
        # The window can be closed before this call
        if self:
            self.sync()

    def update(self, object_ids: Iterable[int]) -> None:
        """Refresh the rows of the given items."""
        rows = [self.rows[key] for key in object_ids if key in self.rows]

        # Several downloads change at the same time: paint them only once
        self.view.Freeze()

        try:
            for row in rows:
                row.update(self._can_download)
        finally:
            self.view.Thaw()

        self.update_detail()

    def set_can_download(self, can_download: bool) -> None:
        if can_download != self._can_download:
            self._can_download = can_download
            self.update(list(self.rows))

    def update_detail(self) -> None:
        """Show the detail only for one item with a message."""
        selection = self.get_selection()
        message = translate(selection[0].error_message) if len(selection) == 1 else ""

        if message:
            # Don't lose the selection of the text
            if message != self.detail_text.GetValue():
                self.detail_text.SetValue(message)
            self.retry_button.Enable(selection[0].state.is_finished)

        # It's called with every change of a download
        if self.detail.IsShown() != bool(message):
            self.GetSizer().Show(self.detail, bool(message))
            self.Layout()

    # Theme

    def set_dark(self, dark: bool) -> None:
        super().set_dark(dark)

        for row in self.rows.values():
            row.set_dark(dark)

        self.update_colours()

    def update_colours(self) -> None:
        """Set the colours of the list. Call it after changing the other ones."""
        background = get_list_colours(self._dark)[0]
        self.view.SetBackgroundColour(background)
        self.first_line.SetBackgroundColour(background)

        for row in self.rows.values():
            row.update_colours()

        self.view.Refresh()

    # Selection

    def get_selection(self) -> list[DownloadItem]:
        """Return the selected items in the order of the queue."""
        return [item for item in self.items if item.object_id in self._selection]

    def select(self, object_ids: Iterable[int]) -> None:
        self._selection = {item.object_id for item in self.items} & set(object_ids)

        for object_id, row in self.rows.items():
            row.set_selected(object_id in self._selection)

    def _change_selection(self, object_ids: Iterable[int]) -> None:
        self.select(object_ids)
        self.callbacks.select()

    def select_all(self) -> None:
        self._change_selection(item.object_id for item in self.items)

    def select_next(self, offset: int) -> None:
        """Select the row before (-1) or after (1) the current one."""
        if not self.items:
            return

        object_ids = [item.object_id for item in self.items]
        index = 0 if offset > 0 else len(object_ids) - 1

        if self._anchor in object_ids:
            index = object_ids.index(self._anchor) + offset

        self._anchor = object_ids[min(max(index, 0), len(object_ids) - 1)]
        self._change_selection([self._anchor])

        if self._anchor in self.rows:
            self._scroll_to(self.rows[self._anchor])

    def _scroll_to(self, row: ItemRow) -> None:
        """Scroll only what is needed to show the whole row."""
        rect = row.GetRect()  # Relative to the visible part
        unit = self.view.GetScrollPixelsPerUnit()[1]
        start = self.view.GetViewStart()[1]
        hidden = rect.y + rect.height - self.view.GetClientSize().height

        if rect.y < 0:
            self.view.Scroll(-1, max((start * unit + rect.y) // unit, 0))
        elif hidden > 0:
            self.view.Scroll(-1, start + -(-hidden // unit))

    def click(self, object_id: int, control: bool = False, shift: bool = False) -> None:
        """Change the selection like a native list."""
        object_ids = [item.object_id for item in self.items]

        if shift and self._anchor in object_ids:
            first, last = sorted(map(object_ids.index, (self._anchor, object_id)))
            self._change_selection(object_ids[first : last + 1])
            return

        self._anchor = object_id
        self._change_selection(
            self._selection ^ {object_id} if control else {object_id}
        )

    def _on_empty_space(self, _event: wx.MouseEvent) -> None:
        self.view.SetFocus()
        self._change_selection(())

    def _on_context_menu(self, object_id: int) -> None:
        if object_id not in self._selection:
            self.click(object_id)

        self.callbacks.show_menu()

    # Drag and drop

    @property
    def is_dragging(self) -> bool:
        return self._is_dragging

    def _get_position(self, event: wx.MouseEvent) -> wx.Point:
        """Return the position of the mouse in the visible part of the list."""
        window = event.GetEventObject()
        return self.view.ScreenToClient(window.ClientToScreen(event.GetPosition()))

    def _on_press(self, event: wx.MouseEvent, object_id: int) -> None:
        self.view.SetFocus()
        self._pressed = object_id
        self._drag_start = self._get_position(event)

        # A click in a selected row can be the start of a drag of all of them
        if object_id not in self._selection or event.ControlDown() or event.ShiftDown():
            self.click(object_id, event.ControlDown(), event.ShiftDown())

    def _on_drag(self, event: wx.MouseEvent) -> None:
        if self._pressed is None:
            event.Skip()
        elif not event.LeftIsDown():
            # The button was released in other window
            self.cancel_drag()
        else:
            position = self._get_position(event)
            distance = self.FromDIP(self.DRAG_DISTANCE)

            if (
                not self._is_dragging
                and abs(position.y - self._drag_start.y) >= distance
                and self._pressed in self._selection
            ):
                self._is_dragging = True
                self.view.CaptureMouse()
                self.view.SetCursor(wx.Cursor(wx.CURSOR_SIZENS))
                self._scroll_timer.Start(self.SCROLL_INTERVAL)

            if self._is_dragging:
                self._drag_y = position.y
                self._show_marker()

    def _on_drop(self, event: wx.MouseEvent) -> None:
        pressed, is_dragging = self._pressed, self._is_dragging
        position = self._get_position(event)
        self.cancel_drag()

        if is_dragging:
            self.drop(position.y)
        elif pressed is None:
            event.Skip()
        elif not (event.ControlDown() or event.ShiftDown()):
            self.click(pressed)

    def cancel_drag(self, is_lost: bool = False) -> None:
        """Forget the drag without moving the rows.

        Args:
            is_lost: The system has already released the mouse.

        """
        self._pressed = None

        if self._is_dragging:
            self._is_dragging = False
            self._scroll_timer.Stop()
            self._set_marker(None)
            self.view.SetCursor(wx.NullCursor)

            if not is_lost:
                # wx raises it if the system has rejected the capture, but it
                # must be released anyway
                with suppress(wx.wxAssertionError):
                    self.view.ReleaseMouse()

    def drop(self, y: int) -> None:
        """Move the selected rows to the position y of the visible part."""
        target = self._get_target(y)
        self.callbacks.move([item.object_id for item in self.get_selection()], target)

    def _get_target(self, y: int) -> int | None:
        """Return the row after the position, None if it's at the end."""
        for item in self.items:
            row = self.rows.get(item.object_id)

            if row is not None:
                rect = row.GetRect()
                if y < rect.y + rect.height // 2:
                    return item.object_id

        return None

    def _show_marker(self) -> None:
        """Show where the rows will be dropped."""
        target = self._get_target(self._drag_y)
        marker = self.first_line

        for item in self.items:
            if item.object_id == target:
                break
            if item.object_id in self.rows:
                marker = self.rows[item.object_id].separator

        self._set_marker(marker)

    def _set_marker(self, marker: wx.Window | None) -> None:
        """Highlight the line, only one of them at the same time."""
        if marker is self._marker:
            return

        self._marker = marker
        self.update_colours()

        if marker is not None:
            marker.SetBackgroundColour(get_list_colours(self._dark)[2])
            marker.Refresh()

    def _on_scroll_timer(self, _event: wx.TimerEvent) -> None:
        # GTK does not send the keys while the mouse is captured
        if wx.GetKeyState(wx.WXK_ESCAPE):
            self.cancel_drag()
            return

        zone = self.FromDIP(self.SCROLL_ZONE)
        lines = 0

        if self._drag_y < zone:
            lines = -1
        elif self._drag_y > self.view.GetClientSize().height - zone:
            lines = 1

        if lines:
            self.view.ScrollLines(lines)
            self._show_marker()

    def stop(self) -> None:
        """The window is closing."""
        self.cancel_drag()
