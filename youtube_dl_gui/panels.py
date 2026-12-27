"""yt-dlg module with the panels of the main window.

The panels don't know each other. They receive the user actions as callbacks and
the main window decides what to do.

"""
from __future__ import annotations

from typing import Any, Callable

import wx

from .contrast import blend, ensure_contrast
from .darktheme import Button, get_colours
from .icons import CIRCLE_ICONS, MOON, NOTICE_ICON_SIZE, SUN, get_icon
from .labels import get_preset_labels
from .links import extract_links, get_targets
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
        button = Button(self, style=wx.BU_EXACTFIT)
        self.set_icon(button, name)
        button.SetToolTip(tooltip)
        # Some versions of wxPython make them too narrow
        width = self.FromDIP(wx.Size(self.ICON_BUTTON_WIDTH, -1)).width
        button.SetMinSize(wx.Size(max(width, button.GetBestSize().width), -1))
        return button

    def set_icon(self, button: wx.Button, name: str) -> None:
        self._icons[button] = name
        colours = get_colours(self._dark)
        button.SetBitmap(get_icon(name, self._dark, colour=colours.text))
        # wx and the themes make a copy that sometimes can't be seen
        button.SetBitmapDisabled(
            get_icon(name, self._dark, colour=colours.disabled_icon)
        )

    def set_dark(self, dark: bool) -> None:
        """Load the icons of the theme."""
        self._dark = dark

        for button, name in self._icons.items():
            self.set_icon(button, name)


class NoticeBar(wx.Panel):
    """Message with buttons, e.g. a new version.

    The native bar mixes the colours of several themes, its buttons were white with a
    white text on GTK. The message uses several lines if it's needed.

    The buttons send wx.EVT_BUTTON to this panel.

    """

    # Part of the background with the colour of the icon
    TINT = 0.16
    # Minimum part of the width for the message, or the buttons go below it
    MESSAGE_RATIO = 0.4

    def __init__(self, parent: wx.Window, dark: bool = False):
        super().__init__(parent)
        self._dark = dark
        self._name = "INFORMATION"
        self._message = ""
        self._width = 0
        self.buttons: list[Button] = []
        self.icon = wx.StaticBitmap(self, bitmap=self._get_icon())
        self.text = wx.StaticText(self)
        self.SetSizer(wx.BoxSizer(wx.VERTICAL))
        self.Bind(wx.EVT_SIZE, self._on_size)
        self.Hide()

    def _get_icon(self) -> wx.BitmapBundle:
        return get_icon(self._name, self._dark, NOTICE_ICON_SIZE)

    def add_button(self, button_id: int, label: str) -> None:
        self.buttons.append(Button(self, button_id, label))

    def show_message(self, message: str, name: str) -> None:
        """Show the bar after adding its buttons.

        Args:
            message (str): Text of the notice.

            name (str): One of the CIRCLE_ICONS.

        """
        self._message = message
        self._name = name
        self.set_dark(self._dark)
        self.Show()
        self._arrange(self.GetParent().GetClientSize().width)
        self.GetParent().Layout()

    def dismiss(self) -> None:
        """Hide the bar and delete its buttons."""
        self.GetSizer().Clear()

        for button in self.buttons:
            button.Destroy()

        self.buttons = []

        if self.IsShown():
            self.Hide()
            self.GetParent().Layout()

    def set_dark(self, dark: bool) -> None:
        self._dark = dark
        self.icon.SetBitmap(self._get_icon())
        self.update_colours()

    def update_colours(self) -> None:
        """Set the colours of the bar. Call it after changing the other ones."""
        colours = get_colours(self._dark)
        tint = wx.Colour(CIRCLE_ICONS[self._name][0][self._dark])
        background = blend(colours.background, tint, self.TINT)
        self.SetBackgroundColour(background)

        for child in (self.icon, self.text):
            child.SetBackgroundColour(background)
            child.SetForegroundColour(ensure_contrast(colours.text, background))

        self.Refresh()

    def _arrange(self, width: int) -> None:
        """Put the buttons at the right of the message, or below it."""
        self._width = width
        small, medium = self.FromDIP(SMALL), self.FromDIP(MEDIUM)
        center = wx.ALIGN_CENTER_VERTICAL

        self.text.SetLabelText(self._message)
        text_width = self.text.GetBestSize().width
        icon_width = self.icon.GetBestSize().width + medium
        buttons_width = sum(
            button.GetBestSize().width + small for button in self.buttons
        )
        total = width - 2 * medium - icon_width
        available = total - buttons_width - medium
        is_below = available < min(text_width, width * self.MESSAGE_RATIO)

        if is_below:
            available = total
        if available < text_width:
            self.text.Wrap(max(available, 1))

        sizer = self.GetSizer()
        # The windows are not deleted
        sizer.Clear()

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        for button in self.buttons:
            buttons.Add(button, 0, center | wx.LEFT, small)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.Add(self.icon, 0, center | wx.RIGHT, medium)
        row.Add(self.text, 1, center)

        if not is_below:
            row.Add(buttons, 0, center | wx.LEFT, medium)

        sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, medium)

        if is_below:
            sizer.AddSpacer(small)
            sizer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT, medium)

        sizer.AddSpacer(medium)
        self.InvalidateBestSize()
        self.Layout()

    def _on_size(self, event: wx.SizeEvent) -> None:
        event.Skip()
        width = event.GetSize().width

        if self.IsShown() and width != self._width:
            self._arrange(width)
            # The height of the bar can be other
            wx.CallLater(1, self._update_parent)

    def _update_parent(self) -> None:
        # The window can be closed before this call
        if self:
            self.GetParent().Layout()


class LinkDropTarget(wx.DropTarget):
    """Receive texts and links, even if the browser only sends the links."""

    def __init__(self, add_text: Callable[[str], Any]):
        super().__init__()
        self._add_text = add_text
        self._text = wx.TextDataObject()
        self._uris = wx.CustomDataObject(wx.DataFormat("text/uri-list"))
        data = wx.DataObjectComposite()
        data.Add(self._text, preferred=True)
        data.Add(self._uris)
        self.SetDataObject(data)
        self._data = data

    def OnData(self, x: int, y: int, result: int) -> int:
        if not self.GetData():
            return wx.DragNone

        if self._data.GetReceivedFormat() == self._uris.GetFormat():
            text = bytes(self._uris.GetData()).decode("utf-8", "replace")
        else:
            text = self._text.GetText()

        # The handler can open a dialog, don't block the other application
        wx.CallLater(1, self._add_text, text)
        return result


class AddPanel(IconPanel):
    """Links, format and destination of the new downloads.

    Args:
        add_links: Called with the links that the user has pasted, dropped or
            accepted with Enter.

        set_draft: Called with the link that the user is writing when it does not
            change for a moment, or with an empty string when it's obsolete.

    """

    MAX_RECENT_PATHS = 5
    # Width in DIP
    DOWNLOAD_BUTTON_WIDTH = 64
    # Milliseconds without changes before using the text
    DRAFT_DELAY = 600

    def __init__(
        self,
        parent: wx.Window,
        add_links: Callable[[list[str]], Any],
        set_draft: Callable[[str], Any],
        dark: bool = False,
    ):
        super().__init__(parent, dark)

        self._add_links = add_links
        self._set_draft = set_draft
        self._draft = ""
        self._draft_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_draft_timer, self._draft_timer)

        # GTK hides the hint of the control that has the focus
        url_label = wx.StaticText(self, label=_("Paste or drop one or more links"))
        self.urls = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.urls.Bind(wx.EVT_TEXT_PASTE, self._on_paste)
        self.urls.Bind(wx.EVT_TEXT, self._on_text)
        self.urls.Bind(wx.EVT_TEXT_ENTER, lambda _event: self.accept())

        # The space around the control is also useful. Every window owns its target
        for window in (self, self.urls):
            window.SetDropTarget(LinkDropTarget(self.add_text))

        self.download_button = self.create_icon_button(
            "download",
            f"{_('Download all')} (Ctrl+Enter)\n"
            + _("Start the videos of the list, in the same order"),
        )
        # The main action of the window
        self.download_button.SetMinSize(
            self.FromDIP(wx.Size(self.DOWNLOAD_BUTTON_WIDTH, -1))
        )

        preset_label = wx.StaticText(self, label=_("Format"))
        labels = get_preset_labels()
        self._presets = list(labels)
        self.preset = wx.Choice(self, choices=list(labels.values()))

        path_label = wx.StaticText(self, label=_("Save to"))
        self.path = ExtComboBox(self, self.MAX_RECENT_PATHS, style=wx.CB_READONLY)
        # The width depends on the longest path, let the sizer decide
        self.path.SetMinSize(self.FromDIP(wx.Size(120, -1)))
        self.browse_button = Button(self, label="...", style=wx.BU_EXACTFIT)
        self.browse_button.SetToolTip(_("Choose Directory"))
        self.open_button = self.create_icon_button("folder", _("Open destination"))

        small, extra = self.FromDIP(SMALL), self.FromDIP(EXTRA)
        center = wx.ALIGN_CENTER_VERTICAL

        options_row = wx.BoxSizer(wx.HORIZONTAL)
        options_row.Add(self.download_button, 0, wx.EXPAND | wx.RIGHT, extra)
        options_row.Add(preset_label, 0, center | wx.RIGHT, small)
        options_row.Add(self.preset, 0, center | wx.RIGHT, extra)
        options_row.Add(path_label, 0, center | wx.RIGHT, small)
        options_row.Add(self.path, 1, center | wx.RIGHT, small)
        options_row.Add(self.browse_button, 0, center | wx.RIGHT, small)
        options_row.Add(self.open_button, 0, wx.EXPAND)

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(url_label, 0, wx.BOTTOM, small)
        sizer.Add(self.urls, 0, wx.EXPAND | wx.BOTTOM, self.FromDIP(MEDIUM))
        sizer.Add(options_row, 0, wx.EXPAND)
        self.SetSizer(sizer)

    # Links

    def add_text(self, text: str) -> bool:
        """Use the links of a pasted or dropped text. Return False without links."""
        links = extract_links(text)

        if links:
            self._add_links(links)

        return bool(links)

    def accept(self) -> bool:
        """Use the text that the user has written, if there is any."""
        self._draft_timer.Stop()
        targets = get_targets(self.urls.GetValue())

        if targets:
            self._add_links(targets)
            self.clear()

        return bool(targets)

    def clear(self) -> None:
        """Empty the control, its content is already in the list."""
        self._draft_timer.Stop()
        self._draft = ""
        # It does not send events
        self.urls.ChangeValue("")

    def _on_paste(self, event: wx.CommandEvent) -> None:
        data = wx.TextDataObject()
        has_text = False

        if wx.TheClipboard.Open():
            has_text = wx.TheClipboard.GetData(data)
            wx.TheClipboard.Close()

        # Other texts, e.g. a part of a link, are pasted as usual
        if not (has_text and self.add_text(data.GetText())):
            event.Skip()

    def _on_text(self, event: wx.CommandEvent) -> None:
        event.Skip()
        links = extract_links(self.urls.GetValue())

        if self._draft and links != [self._draft]:
            self._draft = ""
            self._set_draft("")

        if links and links != [self._draft]:
            self._draft_timer.StartOnce(self.DRAFT_DELAY)
        else:
            self._draft_timer.Stop()

    def _on_draft_timer(self, _event: wx.TimerEvent) -> None:
        links = extract_links(self.urls.GetValue())

        if len(links) > 1:
            self.accept()
        elif links:
            self._draft = links[0]
            self._set_draft(self._draft)

    def stop(self) -> None:
        """The window is closing."""
        self._draft_timer.Stop()

    # Options

    def get_preset(self) -> str:
        return self._presets[self.preset.GetSelection()]

    def set_preset(self, preset: str) -> None:
        self.preset.SetSelection(self._presets.index(preset))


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
        button = Button(self, label=label)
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

        self.text = wx.StaticText(self, style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
        self.stop = Button(self, label=_("Stop all"))
        self.set_icon(self.stop, "stop")
        self.settings = self.create_icon_button("settings", _("Settings"))
        self.theme = self.create_icon_button(SUN, "")
        self._update_theme_button()

        sizer = wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(
            self.text, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(MEDIUM)
        )
        sizer.Add(self.stop, 0, wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.theme, 0, wx.EXPAND | wx.RIGHT, self.FromDIP(SMALL))
        sizer.Add(self.settings, 0, wx.EXPAND)
        self.SetSizer(sizer)
        self.stop.Disable()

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
