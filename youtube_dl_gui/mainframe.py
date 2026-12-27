"""yt-dlg module responsible for the main app window. """
from __future__ import annotations

import os
from typing import Any, Callable

import wx
import wx.adv

# noinspection PyPep8Naming
from pubsub import pub as Publisher

from .aboutdialog import AboutDialog
from .controller import EVENT_TOPIC, ITEMS_TOPIC, LIST_TOPIC, QueueController
from .darktheme import (
    apply_theme,
    can_change_theme,
    dark_mode,
    is_dark,
    refresh_widgets,
    update_colours,
)
from .events import (
    AppUpdateReady,
    Component,
    Event,
    QueueFinished,
    QueueStopping,
    ReleaseFound,
    RequirementsChecked,
    UpdateFailed,
    UpdateProgress,
    UpdateStarted,
    UpdateSucceeded,
)
from .ffmpegmanager import FFMPEG_BIN, FFmpegLocation, get_install_size
from .icons import get_app_icons
from .info import __appname__
from .jsruntime import has_js_runtime_option, is_deno_useful
from .labels import get_summary, get_title, translate
from .logmanager import LogManager
from .models import DownloadItem, DownloadState, PreviewState
from .optionsframe import PreferencesDialog
from .optionsmanager import OptionsManager
from .panels import (
    LARGE,
    MEDIUM,
    ActionBar,
    AddPanel,
    Footer,
    NoticeBar,
    show_menu_below,
)
from .presets import needs_ffmpeg
from .queuepanel import QueueCallbacks, QueuePanel
from .utils import (
    IS_WINDOWS,
    THEME_DARK,
    THEME_LIGHT,
    YTDLP_BIN,
    build_command,
    get_time,
    open_file,
    remove_shortcuts,
    shutdown_sys,
)
from .widgets import ClipDialog, LogGUI, MessageDialog, ShutdownDialog

_: Callable[[str], str] = wx.GetTranslation

FFMPEG_HELP_URL = "https://ffmpeg.org/about.html"
JS_RUNTIME_HELP_URL = "https://github.com/yt-dlp/yt-dlp/wiki/EJS"


# Name of the icon of the notices
NOTICE_ICONS = {
    wx.ICON_INFORMATION: "INFORMATION",
    wx.ICON_WARNING: "WARNING",
    wx.ICON_ERROR: DownloadState.FAILED.name,
}


class MainFrame(wx.Frame):
    """Main window class.

    Args:
        opt_manager (optionsmanager.OptionsManager): Object responsible for
            handling the settings.

        log_manager (logmanager.LogManager): Object responsible for handling
            the log stuff.

        parent (wx.Window): Frame parent.

    """

    FRAMES_MIN_SIZE = (720, 480)
    MESSAGE_TIMEOUT = 6000  # milliseconds

    def __init__(
        self,
        opt_manager: OptionsManager,
        log_manager: LogManager | None = None,
        parent: wx.Window | None = None,
    ):
        super().__init__(
            parent,
            title=__appname__,
            size=wx.Size(*opt_manager.options["main_win_size"]),
        )
        self.opt_manager = opt_manager
        self.log_manager = log_manager
        self.controller = QueueController(opt_manager, log_manager)

        self._dark_mode: bool = is_dark(opt_manager.options["theme"])
        # Ask for the FFmpeg download only once in this session
        self._ffmpeg_asked = False
        # Download of the link that the user is still writing
        self._draft_id: int | None = None
        # Replaces the summary of the queue until the next change
        self._message = ""
        self._message_timer = wx.Timer(self)
        # Buttons and handler of the visible notice
        self._notice = ""
        self._notice_handlers: dict[int, Callable[[], Any]] = {}
        # New version of yt-dlg, and if its notice has not been closed yet
        self._release: ReleaseFound | None = None
        self._is_release_unread = False
        # Name and version of the update that is ready, until the user answers
        self._ready_update = ""
        # Open dialog, it shows the updates that the user starts from it
        self._preferences: PreferencesDialog | None = None

        app_icons = get_app_icons()
        self.app_icon = app_icons.GetIcon(wx.Size(48, 48))
        self.SetIcons(app_icons)

        self._panel = wx.Panel(self)
        self.add_panel = AddPanel(
            self._panel, self._add_links, self._set_draft, self._dark_mode
        )
        self.info_bar = NoticeBar(self._panel, self._dark_mode)
        self.queue_panel = QueuePanel(
            self._panel,
            self.controller.downloads,
            self._dark_mode,
            QueueCallbacks(
                download=self._download_item,
                remove=self._remove_item,
                move=self.controller.move_before,
                select=self._on_selection,
                activate=self._open_file,
                show_menu=self._show_item_menu,
            ),
        )
        self.action_bar = ActionBar(self._panel, self._dark_mode)
        self.footer = Footer(self._panel, self._dark_mode)
        self.footer.theme.Enable(can_change_theme())

        self._set_layout()
        self._bind_events()
        self.load_options()
        dark_mode(self._panel, self._dark_mode)
        self.queue_panel.update_colours()

        # The translated texts can need more space
        min_size = self.FromDIP(wx.Size(*self.FRAMES_MIN_SIZE))
        # The window has borders in Windows
        content_size = self._panel.GetSizer().GetMinSize()
        min_size.IncTo(wx.Size(self.ClientToWindowSize(content_size).width, -1))
        self.SetMinSize(min_size)
        self.Center()
        self._update_actions()
        self.add_panel.urls.SetFocus()

        Publisher.subscribe(self._on_queue_list, LIST_TOPIC)
        Publisher.subscribe(self._on_queue_items, ITEMS_TOPIC)
        Publisher.subscribe(self._on_backend_event, EVENT_TOPIC)

    def _set_layout(self) -> None:
        large, medium = self.FromDIP(LARGE), self.FromDIP(MEDIUM)
        sides = wx.EXPAND | wx.LEFT | wx.RIGHT

        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(self.add_panel, 0, wx.EXPAND | wx.ALL, large)
        sizer.Add(self.info_bar, 0, wx.EXPAND)
        sizer.Add(self.queue_panel, 1, sides, large)
        sizer.Add(self.action_bar, 0, sides | wx.TOP, large)
        sizer.Add(wx.StaticLine(self._panel), 0, wx.EXPAND | wx.TOP | wx.BOTTOM, medium)
        sizer.Add(self.footer, 0, sides | wx.BOTTOM, large)
        self._panel.SetSizer(sizer)

    def _bind_events(self) -> None:
        add, queue, actions = self.add_panel, self.queue_panel, self.action_bar

        for button, handler in (
            (add.download_button, self._download),
            (add.browse_button, self._choose_path),
            (add.open_button, self._open_path),
            (queue.retry_button, lambda: self._run_on_selection(self.controller.retry)),
            (queue.log_button, self.show_log),
            (actions.pause, self._toggle_pause),
            (
                actions.cancel,
                lambda: self._run_on_selection(self.controller.cancel),
            ),
            (actions.remove, self._remove),
            (actions.open_file, self._open_file),
            (actions.clear, self.controller.remove_completed),
            (actions.more, lambda: self._show_item_menu(actions.more)),
            (self.footer.stop, self._stop),
            (self.footer.theme, self._toggle_theme),
            (self.footer.settings, self._show_settings_menu),
        ):
            button.Bind(wx.EVT_BUTTON, lambda _event, handler=handler: handler())

        add.preset.Bind(wx.EVT_CHOICE, self._on_preset)
        add.path.Bind(wx.EVT_COMBOBOX, self._on_path)
        self.info_bar.Bind(wx.EVT_BUTTON, self._on_notice_button)

        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_SYS_COLOUR_CHANGED, self._on_system_colours)
        self.Bind(wx.EVT_TIMER, self._on_message_timer, self._message_timer)

    def load_options(self) -> None:
        """Show the options that can be changed from this window."""
        options = self.opt_manager.options
        self.add_panel.path.LoadMultiple(options["save_path_dirs"])
        self.add_panel.path.SetValue(options["save_path"])
        self.add_panel.set_preset(options["preset"])

    # Theme

    def set_theme(self, theme: str) -> None:
        """Change the theme of the open windows."""
        self.opt_manager.options["theme"] = theme
        apply_theme(wx.GetApp(), theme)
        self._refresh_theme()

    def _toggle_theme(self) -> None:
        """Select the opposite of the visible theme, even if it's the system one."""
        self.set_theme(THEME_LIGHT if self._dark_mode else THEME_DARK)

        try:
            self.opt_manager.save_to_file()
        except OSError as error:
            self._show_error(
                _("Unable to save the settings: {0}").format(error.strerror or error)
            )

    def _refresh_theme(self) -> None:
        self._dark_mode = is_dark(self.opt_manager.options["theme"])
        update_colours(self._dark_mode)

        for panel in (self.add_panel, self.queue_panel, self.action_bar, self.footer):
            panel.set_dark(self._dark_mode)

        self.info_bar.set_dark(self._dark_mode)

        # The dialogs and the log are children of this window
        windows = [
            child
            for child in self.GetChildren()
            if isinstance(child, wx.TopLevelWindow)
        ]
        for window in (self._panel, *windows):
            dark_mode(window, self._dark_mode)
            refresh_widgets(window)

        self.queue_panel.update_colours()
        self.info_bar.update_colours()

    def _on_system_colours(self, event: wx.SysColourChangedEvent) -> None:
        event.Skip()
        # The widgets have not changed yet
        wx.CallLater(1, self._follow_system_theme)

    def _follow_system_theme(self) -> None:
        # The window can be closed before this call
        if not self:
            return

        dark = is_dark(self.opt_manager.options["theme"])

        # The theme can have other colours and still be a light or a dark one
        if update_colours(dark) or self._dark_mode != dark:
            self._refresh_theme()

    # Add panel

    def _add_links(self, urls: list[str]) -> None:
        """Add the links to the list, without downloading them."""
        if self._draft_id is not None:
            item = self.controller.downloads.get_item(self._draft_id)

            if item is not None and item.url in urls:
                # It's already in the list
                urls = [url for url in urls if url != item.url]
                self._accept_draft()

                if not urls:
                    return

        added = len(self.controller.add(urls))
        self._update_actions()

        if added < len(urls):
            self._set_message(
                _("Links that were already in the queue: {0}").format(len(urls) - added)
            )

    def _set_draft(self, url: str) -> None:
        """Show the preview of the link that the user is writing.

        The previous one is removed, unless the user has already used it.

        """
        object_id, self._draft_id = self._draft_id, None
        item = self.controller.downloads.get_item(object_id) if object_id else None

        if item is not None and item.state is DownloadState.READY:
            self.controller.remove([item.object_id])

        if url:
            added = self.controller.add([url])
            self._draft_id = added[0] if added else None

        self._update_actions()

    def _accept_draft(self) -> None:
        """The link is a download like the rest of them."""
        self._draft_id = None
        self.add_panel.clear()

    def _on_preset(self, _event: wx.CommandEvent) -> None:
        self.opt_manager.options["preset"] = self.add_panel.get_preset()

    def _on_path(self, _event: wx.CommandEvent) -> None:
        self.opt_manager.options["save_path"] = self.add_panel.path.GetValue()

    def _choose_path(self) -> None:
        with wx.DirDialog(
            self, _("Choose Directory"), self.opt_manager.options["save_path"]
        ) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.add_panel.path.SetValue(dialog.GetPath())
                self.opt_manager.options["save_path"] = dialog.GetPath()

    def _open_path(self) -> None:
        if self._create_save_path():
            open_file(remove_shortcuts(self.opt_manager.options["save_path"]))

    def _create_save_path(self) -> bool:
        path = remove_shortcuts(self.opt_manager.options["save_path"])

        try:
            os.makedirs(path, exist_ok=True)
        except OSError as error:
            # E.g. a removable drive
            self._show_error(
                _("Unable to use the directory '{0}': {1}").format(
                    path, error.strerror or error
                )
            )
            return False

        return True

    def _download(self) -> None:
        """Download all the videos that are waiting in the list."""
        if not self.controller.can_download:
            return

        has_text = self.add_panel.accept()
        items = self.controller.downloads.get_items()

        if any(item.state is DownloadState.READY for item in items):
            self._start(None)
        elif not has_text:
            self._set_message(_("There are no videos waiting in the list"))
            self.add_panel.urls.SetFocus()

    def _download_item(self, object_id: int) -> None:
        """Download only this video."""
        if object_id == self._draft_id:
            self._accept_draft()

        self._start([object_id])

    def _start(self, object_ids: list[int] | None) -> None:
        if self._create_save_path():
            self._message = ""
            self.controller.start(object_ids, self._confirm_ffmpeg())
            self._update_actions()

    def _stop(self) -> None:
        self.controller.stop()
        self._update_actions()

    def _confirm_ffmpeg(self) -> bool:
        """Ask the user, once, before downloading a missing FFmpeg."""
        size = get_install_size()
        requirements = self.controller.requirements

        if (
            self._ffmpeg_asked
            or self.controller.is_running
            or self.opt_manager.options["disable_update"]
            or size is None
            or requirements is None
            or requirements.ffmpeg is not None
            or not needs_ffmpeg(self.opt_manager.options)
        ):
            return False

        self._ffmpeg_asked = True
        return self._confirm(
            _(
                "FFmpeg was not found. It is needed for MP3 and high quality video.\n"
                "Download it now? About {0} MB to download and {1} MB on disk."
            ).format(*size),
            "FFmpeg",
        )

    # Queue

    def _get_selected_ids(self) -> list[int]:
        return [item.object_id for item in self.queue_panel.get_selection()]

    def _run_on_selection(self, action: Callable[[list[int]], None]) -> None:
        self._message = ""
        action(self._get_selected_ids())
        self._update_actions()

    def _toggle_pause(self) -> None:
        self._run_on_selection(
            self.controller.resume if self._can_resume() else self.controller.pause
        )

    def _can_resume(self) -> bool:
        return any(
            item.state is DownloadState.PAUSED
            for item in self.queue_panel.get_selection()
        )

    def _remove(self) -> None:
        object_ids = [
            item.object_id
            for item in self.queue_panel.get_selection()
            if not item.state.is_active
        ]

        if object_ids and (
            not self.opt_manager.options["confirm_deletion"]
            or self._confirm(
                _("Are you sure you want to remove selected items?"), _("Remove")
            )
        ):
            self.controller.remove(object_ids)

    def _remove_item(self, object_id: int) -> None:
        """Remove only this item, even if it's active."""
        item = self.controller.downloads.get_item(object_id)

        # It can be removed while the dialog is open
        if item is not None and (
            not self.opt_manager.options["confirm_deletion"]
            or self._confirm(
                _("Remove this video from the list?") + f"\n{get_title(item)}",
                _("Remove"),
            )
        ):
            if object_id == self._draft_id:
                self._accept_draft()

            self.controller.remove([object_id])

    def _open_file(self) -> None:
        for item in self.queue_panel.get_selection():
            if item.state is DownloadState.COMPLETED and item.files:
                if not open_file(str(item.files[-1])):
                    self._show_error(
                        _("The file does not exist: {0}").format(item.files[-1])
                    )

    def _copy_command(self, item: DownloadItem) -> None:
        if item.state is DownloadState.READY:
            self.controller.update_options(item)

        self._copy(
            build_command(
                item.options, item.url, self.opt_manager.options["cli_backend"]
            )
        )

    @staticmethod
    def _copy(text: str) -> None:
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(text))
            wx.TheClipboard.Close()

    def _clip(self, item: DownloadItem) -> None:
        """Download only a part of the video."""
        # The dialog removes the previous clip
        options = list(item.options)

        with ClipDialog(self, item, self._dark_mode) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                item.options = options
                return

            start, end = (
                control.GetValue(as_wxTimeSpan=True).GetSeconds()
                for control in (dialog.clip_start, dialog.clip_end)
            )
            item.options.extend(
                (
                    dialog.CHECK_OPTIONS[0],
                    "ffmpeg",
                    dialog.CHECK_OPTIONS[1],
                    f"-ss {start} -to {end}",
                )
            )

    def _on_selection(self) -> None:
        self.queue_panel.update_detail()
        self._update_actions()

    def _on_queue_list(self) -> None:
        self.queue_panel.sync()
        self._message = ""
        self._update_actions()

    def _on_queue_items(self, object_ids: set[int]) -> None:
        if self._draft_id in object_ids:
            item = self.controller.downloads.get_item(self._draft_id)

            if item is None or item.preview_state is PreviewState.LOADED:
                # The link is right, the user can write the next one
                self._accept_draft()

        self.queue_panel.update(object_ids)
        self._update_actions()

    def _update_actions(self) -> None:
        """Enable only the actions that make sense now."""
        items = self.controller.downloads.get_items()
        states = [item.state for item in self.queue_panel.get_selection()]
        waiting = (DownloadState.READY, DownloadState.QUEUED, DownloadState.PAUSED)
        actions = self.action_bar

        actions.set_can_resume(DownloadState.PAUSED in states)
        actions.pause.Enable(any(state in waiting for state in states))
        actions.cancel.Enable(any(not state.is_finished for state in states))
        actions.remove.Enable(any(not state.is_active for state in states))
        actions.open_file.Enable(DownloadState.COMPLETED in states)
        actions.more.Enable(bool(states))
        actions.clear.Enable(
            any(item.state is DownloadState.COMPLETED for item in items)
        )

        can_download = self.controller.can_download
        self.add_panel.download_button.Enable(can_download)
        self.queue_panel.set_can_download(can_download)
        self.footer.stop.Enable(self.controller.is_running)
        self.footer.set_text(self._message or get_summary(items))

    def _set_message(self, message: str) -> None:
        """Show the message for some seconds."""
        self._message = message
        self._message_timer.StartOnce(self.MESSAGE_TIMEOUT)
        self._update_actions()

    def _on_message_timer(self, _event: wx.TimerEvent) -> None:
        self._message = ""
        self._update_actions()

    # Menus

    @staticmethod
    def _append(
        menu: wx.Menu, label: str, handler: Callable[[], Any], enabled: bool = True
    ) -> None:
        item = menu.Append(wx.ID_ANY, label)
        item.Enable(enabled)
        menu.Bind(wx.EVT_MENU, lambda _event: handler(), item)

    def _popup(self, menu: wx.Menu, button: wx.Window | None = None) -> None:
        """Show the menu below the button or at the position of the mouse."""
        if button is None:
            self.PopupMenu(menu)
            menu.Destroy()
        else:
            show_menu_below(button, menu)

    def _show_item_menu(self, button: wx.Window | None = None) -> None:
        selection = self.queue_panel.get_selection()

        if not selection:
            return

        first, is_single = selection[0], len(selection) == 1
        controller = self.controller
        menu = wx.Menu()
        self._append(
            menu,
            _("Try again"),
            lambda: self._run_on_selection(controller.retry),
            any(item.state.is_finished for item in selection),
        )
        self._append(
            menu,
            _("Cancel"),
            lambda: self._run_on_selection(controller.cancel),
            any(not item.state.is_finished for item in selection),
        )
        self._append(
            menu, _("Open destination"), lambda: open_file(first.folder), is_single
        )
        menu.AppendSeparator()
        self._append(
            menu, _("Move up"), lambda: controller.move(self._get_selected_ids(), True)
        )
        self._append(
            menu,
            _("Move down"),
            lambda: controller.move(self._get_selected_ids(), False),
        )
        menu.AppendSeparator()
        self._append(
            menu,
            _("Copy URL"),
            lambda: self._copy("\n".join(item.url for item in selection)),
        )
        self._append(
            menu, _("Copy command"), lambda: self._copy_command(first), is_single
        )
        self._append(
            menu,
            _("Clip Multimedia"),
            lambda: self._clip(first),
            is_single and not first.state.is_active,
        )
        self._popup(menu, button)

    def _show_settings_menu(self) -> None:
        can_update = not (self.controller.is_running or self.controller.is_updating)
        requirements = self.controller.requirements
        runtime = requirements.js_runtime if requirements else None
        menu = wx.Menu()
        self._append(menu, _("Preferences") + "...", self.show_preferences)
        menu.AppendSeparator()
        self._append(
            menu,
            _("Update {0}").format(self.opt_manager.options["cli_backend"]),
            self.update_backend,
            can_update,
        )
        self._append(
            menu, _("Install or update FFmpeg"), self.install_ffmpeg, can_update
        )
        self._append(
            menu,
            _("Install or update Deno"),
            self.install_deno,
            can_update and is_deno_useful(runtime),
        )
        if self.controller.is_app_update_ready:
            self._append(menu, _("Restart and update"), self._restart)
        elif self._release is not None and self._release.can_install:
            self._append(
                menu,
                _("Update {0}").format(__appname__),
                self._update_app,
                self.controller.can_update_app,
            )
        menu.AppendSeparator()
        self._append(menu, _("View Log"), self.show_log)
        self._append(menu, _("About"), self._show_about)
        self._popup(menu, self.footer.settings)

    # Third party binaries

    def update_backend(self, name: str = "") -> bool:
        """Update a CLI Backend, the selected one by default.

        Returns:
            True if the update has started.

        """
        if self.opt_manager.options["disable_update"]:
            self._show_error(
                _(
                    "Updates are disabled for your system. "
                    "Please use the system's package manager to update the CLI Backend."
                )
            )
            return False

        return self._start_update(lambda: self.controller.update_backend(name))

    def install_ffmpeg(self, parent: wx.Window | None = None) -> bool:
        """Download FFmpeg, this is the only way to replace a working one.

        Args:
            parent: Window that asks for the installation, this one by default.

        Returns:
            True if the installation has started.

        """
        requirements = self.controller.requirements
        ffmpeg = requirements.ffmpeg if requirements else None

        if (
            ffmpeg is None
            or ffmpeg.source == FFmpegLocation.MANAGED
            or self._confirm(
                _(
                    "yt-dlg uses the FFmpeg found in {0}. "
                    "It has priority over the downloaded one. Download anyway?"
                ).format(ffmpeg.ffmpeg),
                "FFmpeg",
                parent,
            )
        ):
            return self._start_update(self.controller.install_ffmpeg)

        return False

    def install_deno(self) -> bool:
        """Download Deno. Returns True if the installation has started."""
        return self._start_update(self.controller.install_deno)

    def _start_update(self, start: Callable[[], bool]) -> bool:
        if start():
            self._dismiss_notice()
            self._update_actions()
            return True

        self._set_message(
            _("Download in progress. Please wait for all downloads to complete")
        )
        return False

    def _locate_ffmpeg(self) -> None:
        with wx.FileDialog(
            self,
            _("Locate FFmpeg"),
            wildcard=f"{FFMPEG_BIN}|{FFMPEG_BIN}*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.opt_manager.options["ffmpeg_path"] = dialog.GetPath()
                self._notice = ""
                self.controller.check_requirements()

    def _on_backend_event(self, event: Event) -> None:
        if self._preferences is not None:
            self._preferences.on_backend_event(event)

        if not isinstance(event, (RequirementsChecked, ReleaseFound)):
            # The next message is visible until something else happens
            self._message_timer.Stop()

        if isinstance(event, RequirementsChecked):
            self._show_requirements(event)
        elif isinstance(event, QueueStopping):
            self._message = _("Stopping downloads")
        elif isinstance(event, QueueFinished):
            self._on_queue_finished(event)
        elif isinstance(event, (UpdateStarted, UpdateProgress, UpdateSucceeded)):
            name = getattr(event, "name", "")
            name = name or self._get_component_name(event.component)

            if isinstance(event, UpdateProgress):
                self._message = _("Downloading {0}: {1}%").format(name, event.percent)
            elif isinstance(event, UpdateStarted):
                self._message = _("Downloading {0}...").format(name)
            else:
                self._message = _("{0} was installed").format(name)
        elif isinstance(event, UpdateFailed):
            self._message = ""
            backend = event.name
            name = backend or self._get_component_name(event.component)
            retries: dict[Component, Callable[[], Any]] = {
                Component.BACKEND: lambda: self.update_backend(backend),
                Component.FFMPEG: self.install_ffmpeg,
                Component.DENO: self.install_deno,
                Component.APP: self._update_app,
            }
            self._show_error(
                _("Failed to install {0}: {1}").format(name, translate(event.message)),
                (_("Try again"), retries[event.component]),
            )
        elif isinstance(event, ReleaseFound):
            self._release = event
            self._is_release_unread = True

            if self._notice == "release":
                self._dismiss_notice()

            self._show_release()
        elif isinstance(event, AppUpdateReady):
            self._message = ""
            self._ready_update = f"{__appname__} {event.update.version}"
            self._show_app_update()

        self._update_actions()

    def _get_component_name(self, component: Component) -> str:
        names = {
            Component.FFMPEG: "FFmpeg",
            Component.DENO: "Deno",
            Component.APP: __appname__,
        }
        return names.get(component) or self.opt_manager.options["cli_backend"]

    def _on_queue_finished(self, event: QueueFinished) -> None:
        if event.stopped:
            self._message = _("Downloads stopped")
            return

        time = get_time(event.elapsed)
        elapsed = f"{time['hours'] + time['days'] * 24}:{time['minutes']:02}"
        self._message = _("Successful downloads: {0} ({1})").format(
            event.successful, f"{elapsed}:{time['seconds']:02}"
        )

        if self.opt_manager.options["shutdown"]:
            # Don't open a modal dialog from the handler of an event
            wx.CallLater(1, self._shutdown)
        elif self.opt_manager.options["show_completion_popup"]:
            notification = wx.adv.NotificationMessage(
                __appname__, f"{_('Downloads completed')}\n{self._message}", self
            )
            notification.SetIcon(self.app_icon)

            notification.Show()

    def _shutdown(self) -> None:
        with ShutdownDialog(
            self,
            60,
            _("Shutting down in {0} second(s)"),
            _("Shutdown"),
            dark=self._dark_mode,
        ) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return

        self._save_options()

        if shutdown_sys(self.opt_manager.options["sudo_password"]):
            self._set_message(_("Shutting down system"))
        else:
            self._show_error(
                _(
                    "Error while shutting down. "
                    "Make sure you typed the correct password"
                )
            )

    # Notices

    def _show_requirements(self, requirements: RequirementsChecked) -> None:
        backend = self.opt_manager.options["cli_backend"]

        if not requirements.has_backend:
            if self.opt_manager.options["disable_update"]:
                self._show_notice(
                    "backend",
                    _("Failed to locate CLI Backend and updates are disabled"),
                    wx.ICON_ERROR,
                    # Without buttons wx adds one with an icon of the system
                    (_("Close"), self._close_notice),
                )
            else:
                self._show_notice(
                    "backend",
                    _("{0} is needed to download videos").format(backend),
                    wx.ICON_WARNING,
                    (_("Install now"), self.update_backend),
                )
        elif requirements.ffmpeg is None:
            buttons: list[tuple[str, Callable[[], Any]]] = [
                (_("Locate") + "...", self._locate_ffmpeg)
            ]

            if get_install_size() is not None:
                buttons.append((_("Install"), self.install_ffmpeg))

            buttons.append((_("Learn more"), self._open_ffmpeg_help))
            self._show_notice(
                "ffmpeg",
                _("No FFmpeg: MP3 and HD may fail"),
                wx.ICON_WARNING,
                *buttons,
                (_("Ignore"), self._close_notice),
            )
        else:
            if self._notice in ("backend", "ffmpeg", "js_runtime"):
                self._dismiss_notice()

            self._show_optional_notices()

    def _show_optional_notices(self) -> None:
        """Show the next notice, if there is not another one."""
        if self._ready_update and not self._notice:
            self._show_app_update()

        self._show_js_runtime()
        self._show_release()

    def _show_js_runtime(self) -> None:
        """Offer Deno if yt-dlp has no runtime, until the user ignores it."""
        options = self.opt_manager.options
        requirements = self.controller.requirements

        if (
            self._notice
            or requirements is None
            or not requirements.has_backend
            or requirements.js_runtime is not None
            or not options["js_runtime_notice"]
            or options["cli_backend"] != YTDLP_BIN
            or has_js_runtime_option(options["cmd_args"].split())
        ):
            return

        buttons: list[tuple[str, Callable[[], Any]]] = [
            (
                _("Learn more"),
                lambda: wx.LaunchDefaultBrowser(JS_RUNTIME_HELP_URL),
            ),
            (_("Ignore"), self._ignore_js_runtime),
        ]

        if is_deno_useful(None):
            buttons.insert(0, (_("Install Deno"), self.install_deno))

        self._show_notice(
            "js_runtime",
            _("No JavaScript runtime: YouTube may fail"),
            wx.ICON_WARNING,
            *buttons,
        )

    def _ignore_js_runtime(self) -> None:
        """Don't show it again, the preferences still have the information."""
        self.opt_manager.options["js_runtime_notice"] = False
        self._close_notice()

    def _show_release(self) -> None:
        """Notify the new version, the other notices are more important."""
        release = self._release

        if release is None or not self._is_release_unread or self._notice:
            return

        name = f"{__appname__} {release.version}"
        learn_more = (
            _("Learn more"),
            lambda: wx.LaunchDefaultBrowser(release.url),
        )

        if release.can_install:
            text = _("{0} is available").format(name)
            buttons = [(_("Update"), self._update_app), learn_more]
        else:
            text = _("{0} is available, use your package manager").format(name)
            buttons = [learn_more]

        self._show_notice(
            "release",
            text,
            wx.ICON_INFORMATION,
            *buttons,
            (_("Close"), self._close_release),
        )

    def _close_release(self) -> None:
        self._is_release_unread = False
        self._dismiss_notice()

    def _update_app(self) -> None:
        """Download the new version. It's installed when the window is closed."""
        self._is_release_unread = False
        self._dismiss_notice()
        self.controller.update_app()

    def _show_app_update(self) -> None:
        """Ask when to install the new version, it's already downloaded."""
        self._show_notice(
            "app",
            _("{0} is ready. Restart now?").format(self._ready_update),
            wx.ICON_INFORMATION,
            (_("Restart now"), self._restart),
            (_("Later"), self._postpone_restart),
        )

    def _postpone_restart(self) -> None:
        """The new version is installed when the user closes the window."""
        name, self._ready_update = self._ready_update, ""
        self._close_notice()
        self._set_message(
            _("{0} will be installed when you close the window").format(name)
        )

    def _restart(self) -> None:
        """Close yt-dlg, install the new version and open it."""
        if self.controller.is_updating:
            self._set_message(
                _("Download in progress. Please wait for all downloads to complete")
            )
        elif self._confirm_restart():
            self.controller.request_restart()
            self.close()

    def _confirm_restart(self) -> bool:
        """Warn the user if there are videos that will be lost."""
        items = self.controller.downloads.get_items()

        if self.controller.is_running:
            message = _(
                "There are downloads in progress. If you restart now they will be stopped,\n"
                "and the list of videos will be lost. Restart anyway?"
            )
        elif any(not item.state.is_finished for item in items):
            message = _(
                "The videos of the list that have not been downloaded will be lost.\n"
                "Restart anyway?"
            )
        else:
            return True

        return self._confirm(message, _("Restart"))

    @staticmethod
    def _open_ffmpeg_help() -> None:
        wx.LaunchDefaultBrowser(FFMPEG_HELP_URL)

    def _show_error(
        self, message: str, *buttons: tuple[str, Callable[[], Any]]
    ) -> None:
        self._show_notice(
            "error",
            message,
            wx.ICON_ERROR,
            *buttons,
            (_("Close"), self._close_notice),
        )

    def _show_notice(
        self,
        name: str,
        message: str,
        icon: int,
        *buttons: tuple[str, Callable[[], Any]],
    ) -> None:
        self._dismiss_notice()
        self._notice = name

        for label, handler in buttons:
            button_id = wx.NewIdRef()
            self.info_bar.add_button(button_id, label)
            self._notice_handlers[button_id] = handler

        # The buttons are new
        dark_mode(self.info_bar, self._dark_mode)
        self.info_bar.show_message(message, NOTICE_ICONS[icon])

    def _dismiss_notice(self) -> None:
        self._notice_handlers = {}
        self._notice = ""
        self.info_bar.dismiss()

    def _close_notice(self) -> None:
        """Close the notice, there can be another one waiting."""
        self._dismiss_notice()
        self._show_optional_notices()

    def _on_notice_button(self, event: wx.CommandEvent) -> None:
        handler = self._notice_handlers.get(event.GetId())

        if handler is None:
            event.Skip()
        else:
            # The handler can delete the button that sent the event
            wx.CallLater(1, handler)

    # Other windows

    def _confirm(
        self, message: str, title: str, parent: wx.Window | None = None
    ) -> bool:
        with MessageDialog(parent or self, message, title, self._dark_mode) as dialog:
            return dialog.ShowModal() == wx.ID_YES

    def show_preferences(self) -> None:
        controller = self.controller
        theme = self.opt_manager.options["theme"]

        with PreferencesDialog(
            self,
            self.opt_manager,
            self.log_manager,
            controller.requirements,
            can_update=not (controller.is_running or controller.is_updating),
            update_backend=self.update_backend,
            install_ffmpeg=self.install_ffmpeg,
            install_deno=self.install_deno,
        ) as dialog:
            self._preferences = dialog

            try:
                accepted = dialog.ShowModal() == wx.ID_OK
            finally:
                self._preferences = None

            self.opt_manager.options["opts_win_size"] = dialog.GetSize().Get()

        if accepted:
            if self.opt_manager.options["theme"] != theme:
                self.set_theme(self.opt_manager.options["theme"])

            self.load_options()
            self._notice = ""
            controller.check_requirements()
            controller.check_releases()

    def show_log(self) -> None:
        if self.log_manager is None:
            self._show_error(_("Logging is disabled"))
        else:
            log_window = LogGUI(self)
            log_window.load(self.log_manager.log_file)
            dark_mode(log_window, self._dark_mode)
            log_window.Show()

    def _show_about(self) -> None:
        with AboutDialog(self, self._dark_mode) as dialog:
            dialog.ShowModal()

    def _is_queue_focused(self) -> bool:
        """Return True if the focus is in the list or in a button of its rows."""
        window = self.FindFocus()

        while window is not None and window is not self:
            if window is self.queue_panel.view:
                return True
            window = window.GetParent()

        return False

    def _on_key(self, event: wx.KeyEvent) -> None:
        # ControlDown() is the Command key on macOS
        key = event.GetKeyCode()
        queue = self.queue_panel
        is_queue = self._is_queue_focused()

        if key == wx.WXK_ESCAPE and queue.is_dragging:
            queue.cancel_drag()
        elif is_queue and key in (wx.WXK_UP, wx.WXK_DOWN):
            if event.AltDown():
                self.controller.move(self._get_selected_ids(), key == wx.WXK_UP)
            else:
                queue.select_next(-1 if key == wx.WXK_UP else 1)
        elif is_queue and event.ControlDown() and key == ord("A"):
            queue.select_all()
        elif event.ControlDown() and key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self._download()
        elif event.ControlDown() and key == ord(","):
            self.show_preferences()
        elif is_queue and key in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
            self._remove()
        elif IS_WINDOWS and event.ControlDown() and key == ord("A"):
            # The multiline controls don't support it on Windows
            focus = self.FindFocus()
            if isinstance(focus, wx.TextCtrl):
                focus.SelectAll()
            else:
                event.Skip()
        else:
            event.Skip()

    def _save_options(self) -> None:
        options = self.opt_manager.options

        if not self.IsMaximized() and not self.IsIconized():
            options["main_win_size"] = self.GetSize().Get()

        options["save_path_dirs"] = self.add_panel.path.GetStrings()
        self.opt_manager.save_to_file()

    def _on_close(self, event: wx.CloseEvent) -> None:
        if (
            event.CanVeto()
            and self.opt_manager.options["confirm_exit"]
            and not self._confirm(_("Are you sure you want to exit?"), _("Exit"))
        ):
            event.Veto()
            return

        self.close()

    def close(self) -> None:
        """Stop the threads, save the options and close the window."""
        self._message_timer.Stop()
        self.add_panel.stop()
        self.queue_panel.stop()
        self.controller.close()

        try:
            self._save_options()
        finally:
            # A full disk must not keep the window open
            self.Destroy()
