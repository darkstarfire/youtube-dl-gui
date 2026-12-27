"""Custom widgets for yt-dlg"""

from __future__ import annotations

import contextlib
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import wx
import wx.lib.masked as masked

from .darktheme import Button, dark_mode, is_dark
from .icons import DIALOG_ICON_SIZE, get_icon
from .utils import IS_WINDOWS

if TYPE_CHECKING:
    from .mainframe import MainFrame
    from .models import DownloadItem

_: Callable[[str], str] = wx.GetTranslation


def create_information_icon(
    parent: wx.Window, dark: bool | None = None
) -> wx.StaticBitmap:
    """Create the icon of the dialogs with a message."""
    return wx.StaticBitmap(
        parent, bitmap=get_icon("INFORMATION", dark, DIALOG_ICON_SIZE)
    )


# noinspection PyPep8Naming
class ExtComboBox(wx.ComboBox):
    def __init__(self, parent, max_items=-1, *args, **kwargs):
        super().__init__(parent, *args, **kwargs)

        assert max_items > 0 or max_items == -1
        self.max_items = max_items

    def Append(self, new_value):
        # Two directories can have names that only differ in the case
        if self.FindString(new_value, True) == wx.NOT_FOUND:
            super().Append(new_value)

            if self.max_items != -1 and self.GetCount() > self.max_items:
                self.SetItems(self.GetStrings()[1:])

    def SetValue(self, new_value):
        index = self.FindString(new_value, True)

        if index == wx.NOT_FOUND:
            self.Append(new_value)
            index = self.FindString(new_value, True)

        self.SetSelection(index)

    def LoadMultiple(self, items_list):
        for item in items_list:
            self.Append(item)


class MessageDialog(wx.Dialog):
    STYLE = (
        wx.DEFAULT_DIALOG_STYLE
        if IS_WINDOWS
        else wx.DEFAULT_DIALOG_STYLE | wx.MAXIMIZE_BOX
    )

    def __init__(self, parent, message, title, _dark_mode=False):
        super().__init__(parent, wx.ID_ANY, title, style=self.STYLE)
        self.parent = parent
        self.message = message
        self._dark_mode = _dark_mode

        # Create components
        self.panel = wx.Panel(self)

        self.buttons: dict[str, wx.Button] = {
            "yes": Button(self.panel, wx.ID_YES, _("Yes")),
            "no": Button(self.panel, wx.ID_NO, _("No")),
        }

        info_icon = create_information_icon(self.panel, _dark_mode)

        msg_text = wx.StaticText(self.panel, wx.ID_ANY, message)

        # Set sizers
        vertical_sizer = wx.BoxSizer(wx.VERTICAL)

        message_sizer = wx.BoxSizer(wx.HORIZONTAL)
        message_sizer.Add(info_icon)
        message_sizer.AddSpacer(10)
        message_sizer.Add(msg_text, flag=wx.EXPAND | wx.TOP | wx.BOTTOM, border=5)

        vertical_sizer.Add(message_sizer, 1, wx.ALL, border=10)

        buttons_sizer = wx.StdDialogButtonSizer()

        for button in self.buttons.values():
            button.Bind(wx.EVT_BUTTON, self._on_close)
            buttons_sizer.AddButton(button)

        self.buttons["no"].SetDefault()

        buttons_sizer.Realize()

        vertical_sizer.Add(buttons_sizer, flag=wx.EXPAND | wx.ALL, border=10)

        self.panel.SetSizer(vertical_sizer)

        width, height = self.panel.GetBestSize()
        self.SetSize((width, int(height * 1.8)))

        # Set Dark Theme
        dark_mode(self.panel, self._dark_mode)

        self.Center()

    def _on_close(self, event):
        self.EndModal(event.GetEventObject().GetId())


class ClipDialog(wx.Dialog):
    FRAME_SIZE = (195, 170) if IS_WINDOWS else (350, 250)

    CHECK_OPTIONS = ("--external-downloader", "--external-downloader-args")

    def __init__(
        self,
        parent: MainFrame,
        download_item: DownloadItem,
        _dark_mode: bool = False,
    ):
        super().__init__(
            parent, wx.ID_ANY, title=_("Clip Multimedia"), style=wx.DEFAULT_DIALOG_STYLE
        )
        self.download_item = download_item
        clip_start, clip_end = self._get_timespans()

        self._dark_mode = _dark_mode

        # Create components
        self.panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        h_time_box = wx.BoxSizer(wx.HORIZONTAL)

        start_label = wx.StaticText(self.panel, wx.ID_ANY, _("Clip start") + ":")
        h_time_box.Add(start_label, 0, wx.ALIGN_CENTRE | wx.ALL, 5)
        h_time_box.AddStretchSpacer(1)
        self.clip_start = masked.TimeCtrl(
            self.panel, wx.ID_ANY, value=clip_start, fmt24hr=True, name="startTime"
        )
        height = self.clip_start.GetSize().height
        spin1 = wx.SpinButton(
            self.panel, wx.ID_ANY, wx.DefaultPosition, (-1, height), wx.SP_VERTICAL
        )
        self.clip_start.BindSpinButton(spin1)
        hbox1 = wx.BoxSizer(wx.HORIZONTAL)
        hbox1.Add(self.clip_start, 0, wx.ALIGN_CENTRE)
        hbox1.Add(spin1, 0, wx.ALIGN_CENTRE)

        h_time_box.Add(hbox1, 0, wx.EXPAND | wx.ALL, 5)
        sizer.Add(h_time_box, 0, wx.EXPAND | wx.ALL, 5)

        h_time_box = wx.BoxSizer(wx.HORIZONTAL)

        end_label = wx.StaticText(self.panel, wx.ID_ANY, _("Clip end") + ":")
        h_time_box.Add(end_label, 0, wx.ALIGN_CENTRE | wx.ALL, 5)
        h_time_box.AddStretchSpacer(1)
        spin2 = wx.SpinButton(
            self.panel, wx.ID_ANY, wx.DefaultPosition, (-1, height), wx.SP_VERTICAL
        )
        self.clip_end = masked.TimeCtrl(
            self.panel,
            wx.ID_ANY,
            value=clip_end,
            fmt24hr=True,
            name="endTime",
            spinButton=spin2,
        )
        hbox2 = wx.BoxSizer(wx.HORIZONTAL)
        hbox2.Add(self.clip_end, 0, wx.ALIGN_CENTRE)
        hbox2.Add(spin2, 0, wx.ALIGN_CENTRE)

        h_time_box.Add(hbox2, 0, wx.EXPAND | wx.ALL, 5)
        sizer.Add(h_time_box, 0, wx.EXPAND | wx.ALL, 5)

        line = wx.StaticLine(
            self.panel, wx.ID_ANY, size=(-1, -1), style=wx.LI_HORIZONTAL
        )
        sizer.Add(line, 0, wx.EXPAND | wx.TOP, 5)

        buttons_sizer = wx.StdDialogButtonSizer()

        btn = Button(self.panel, wx.ID_OK, _("OK"))
        btn.Bind(wx.EVT_BUTTON, self._on_close)
        btn.SetDefault()

        buttons_sizer.AddButton(btn)

        btn = Button(self.panel, wx.ID_CANCEL, _("Cancel"))
        buttons_sizer.AddButton(btn)
        buttons_sizer.Realize()

        sizer.Add(buttons_sizer, 0, wx.ALIGN_CENTER_HORIZONTAL | wx.ALL, 5)

        self.panel.SetSizer(sizer)
        # Set Dark Theme
        dark_mode(self.panel, self._dark_mode)

        self.SetSize(self.FRAME_SIZE)
        self.Center()
        # TODO: Make better decision
        self._clean_options()

    def _clean_options(self):
        """
        Clean the CHECK_OPTIONS from self.download_item.options

        """
        options = []

        for idx, opt in enumerate(self.download_item.options):
            if opt in self.CHECK_OPTIONS:
                with contextlib.suppress(IndexError):
                    opt_arg = self.download_item.options[idx + 1]
                    if opt_arg == "ffmpeg" or "-ss" in opt_arg or "-to" in opt_arg:
                        self.download_item.options.pop(idx + 1)
                continue

            options.append(opt)

        if options:
            self.download_item.options = options

    def _get_timespans(self) -> tuple[str, str]:
        """
        Get the TimeSpan if CHECK_OPTIONS[1] in self.download_item.options

        Returns:
            Tuple of strings with the clip_start and clip_end in format HH:MM:SS

        """
        external_downloader_args: str | None = None
        downloader_args: list[str] | None = None
        clip_start = clip_end = index = 0

        for idx, option in enumerate(self.download_item.options):
            if self.CHECK_OPTIONS[1] == option:
                try:
                    external_downloader_args = self.download_item.options[idx + 1]
                    index = idx
                except IndexError:
                    # No exist timespans
                    self.download_item.options.pop(idx)
                break

        if external_downloader_args:
            downloader_args = external_downloader_args.split()

        if downloader_args and len(downloader_args) == 4:
            # Clean quotes (simple/double)
            try:
                clip_start = int(downloader_args[1].strip("'\""))
                clip_end = int(downloader_args[-1].strip("'\""))
            except ValueError:
                self.download_item.options.pop(index + 1)
                self.download_item.options.pop(index)

        wx_clip_start = str(timedelta(seconds=clip_start))
        wx_clip_end = str(timedelta(seconds=clip_end))
        return wx_clip_start, wx_clip_end

    def _on_close(self, event):
        _clip_start = int(self.clip_start.GetValue(as_wxTimeSpan=True).GetSeconds())
        _clip_end = int(self.clip_end.GetValue(as_wxTimeSpan=True).GetSeconds())

        if _clip_start > _clip_end or _clip_start == _clip_end:
            # The other styles show an icon of the system
            wx.MessageBox(_("Invalid timespan"), _("Warning"), wx.OK | wx.ICON_NONE)
            return

        self.EndModal(event.GetEventObject().GetId())


class ShutdownDialog(wx.Dialog):
    STYLE = (
        wx.DEFAULT_DIALOG_STYLE
        if IS_WINDOWS
        else wx.DEFAULT_DIALOG_STYLE | wx.MAXIMIZE_BOX
    )

    TIMER_INTERVAL = 1000  # milliseconds

    def __init__(self, parent, timeout, message, *args, dark=None, **kwargs):
        super().__init__(parent, wx.ID_ANY, *args, style=self.STYLE, **kwargs)
        assert timeout > 0

        self.timeout = timeout
        self.message = message

        # Create components
        panel = wx.Panel(self)

        info_icon = create_information_icon(panel, dark)

        self.msg_text = msg_text = wx.StaticText(panel, wx.ID_ANY, self._get_message())
        ok_button = Button(panel, wx.ID_OK, _("OK"))
        cancel_button = Button(panel, wx.ID_CANCEL, _("Cancel"))

        # Set layout
        vertical_sizer = wx.BoxSizer(wx.VERTICAL)

        message_sizer = wx.BoxSizer(wx.HORIZONTAL)
        message_sizer.Add(info_icon)
        message_sizer.AddSpacer(10)
        message_sizer.Add(msg_text, flag=wx.EXPAND)

        vertical_sizer.Add(message_sizer, 1, wx.ALL, border=10)

        buttons_sizer = wx.BoxSizer(wx.HORIZONTAL)
        buttons_sizer.Add(ok_button)
        buttons_sizer.AddSpacer(5)
        buttons_sizer.Add(cancel_button)

        vertical_sizer.Add(buttons_sizer, flag=wx.ALIGN_RIGHT | wx.ALL, border=10)

        panel.SetSizer(vertical_sizer)

        dark_mode(panel, is_dark() if dark is None else dark)

        width, height = panel.GetBestSize()
        self.SetSize((int(width * 1.3), int(height * 1.3)))

        self.Center()

        # Set up timer
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_timer, self.timer)
        self.timer.Start(self.TIMER_INTERVAL)

    def _get_message(self):
        return self.message.format(self.timeout)

    # noinspection PyUnusedLocal
    def _on_timer(self, event):
        self.timeout -= 1
        self.msg_text.SetLabel(self._get_message())

        if self.timeout <= 0:
            self.EndModal(wx.ID_OK)

    def Destroy(self):
        self.timer.Stop()
        return super().Destroy()


# noinspection PyUnresolvedReferences
class LogGUI(wx.Frame):
    """Simple window for reading the STDERR.

    Attributes:
        FRAME_SIZE (tuple): Tuple that holds the frame size (width, height).

    Args:
        parent (MainFrame): Frame parent.

    """

    FRAME_SIZE: tuple[int, int] = (750, 200)

    def __init__(self, parent: MainFrame | None = None):
        super().__init__(parent, title=_("Log Viewer"), size=self.FRAME_SIZE)
        self.parent = parent
        self.app_icon: wx.Icon | None = self.parent.app_icon

        if self.app_icon:
            self.SetIcon(self.app_icon)

        self.panel = wx.Panel(self)

        self._text_area = wx.TextCtrl(
            self.panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.HSCROLL
        )

        sizer = wx.BoxSizer()
        sizer.Add(self._text_area, 1, wx.EXPAND)
        self.panel.SetSizerAndFit(sizer)

    def load(self, filename: str):
        """Load file content on the text area."""
        if Path(filename).exists():
            self._text_area.LoadFile(filename)
