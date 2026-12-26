"""yt-dlg module responsible for the preferences dialog. """
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, Callable

import wx
import wx.adv
import wx.dataview as dv

from .darktheme import can_change_theme, dark_mode, is_dark
from .events import (
    Component,
    Event,
    RequirementsChecked,
    UpdateFailed,
    UpdateFinished,
    UpdateProgress,
    UpdateSucceeded,
)
from .ffmpegmanager import FFMPEG_BIN, FFmpegLocation, get_install_size
from .flagart import catalog
from .formats import AUDIO_FORMATS, OUTPUT_FORMATS
from .icons import get_spacer
from .jsruntime import RUNTIMES, JsRuntime, has_js_runtime_option, is_deno_useful
from .labels import get_preset_labels, get_theme_labels, translate
from .panels import EXTRA, LARGE, MEDIUM, SMALL, show_menu_below
from .parsers import preview_filename
from .utils import IS_WINDOWS, YOUTUBEDL_BIN, YTDLP_BIN, open_file
from .widgets import MessageDialog

if TYPE_CHECKING:
    from .logmanager import LogManager
    from .optionsmanager import OptionsManager

_: Callable[[str], str] = wx.GetTranslation

Options = dict  # Name of the option -> value


class Page(wx.ScrolledWindow):
    """Category of options.

    The controls are only connected to the options by load() and save(), so
    nothing changes until the user accepts the dialog.

    Attributes:
        options: Names of the options of this page, used to reset them.

    """

    def __init__(self, parent: wx.Window):
        super().__init__(parent)
        self.options: list[str] = []
        self._loaders: list[Callable[[Options], None]] = []
        self._savers: list[Callable[[Options], None]] = []
        self._labels: list[wx.StaticText] = []

        self._sizer = wx.BoxSizer(wx.VERTICAL)
        border = wx.BoxSizer(wx.VERTICAL)
        border.Add(self._sizer, 1, wx.EXPAND | wx.ALL, self.FromDIP(EXTRA))
        self.SetSizer(border)
        self.SetScrollRate(self.FromDIP(MEDIUM), self.FromDIP(MEDIUM))

    def load(self, options: Options) -> None:
        for loader in self._loaders:
            loader(options)
        self.refresh()

    def save(self, options: Options) -> None:
        for saver in self._savers:
            saver(options)

    def align_labels(self) -> int:
        """Give all the labels the width of the longest one.

        Returns:
            Width needed to show the page without scrolling it.

        """
        if self._labels:
            width = max(label.GetBestSize().width for label in self._labels)

            for label in self._labels:
                label.SetMinSize(wx.Size(width, -1))

        return self.GetSizer().GetMinSize().width

    def refresh(self) -> None:
        """Update the controls that depend on the value of other controls."""

    # Connection between the controls and the options

    def bind_option(
        self, option: str, get: Callable[[], Any], set_: Callable[[Any], None]
    ) -> None:
        self.options.append(option)
        self._loaders.append(lambda options: set_(options[option]))
        self._savers.append(lambda options: options.update({option: get()}))

    # Controls

    def add_section(self, label: str) -> None:
        text = wx.StaticText(self, label=label)
        text.SetFont(text.GetFont().Bold())
        top = self.FromDIP(EXTRA) if self._sizer.GetItemCount() else 0
        self._sizer.Add(text, 0, wx.TOP, top)

    def add_note(self, label: str, can_be_long: bool = False) -> wx.StaticText:
        """Add a text. If it can be long (e.g. a path) it does not widen the page."""
        text = wx.StaticText(self, label=label, style=wx.ST_ELLIPSIZE_MIDDLE)

        if can_be_long:
            text.SetMinSize(wx.Size(1, -1))

        self._sizer.Add(text, 0, wx.EXPAND | wx.TOP, self.FromDIP(SMALL))
        return text

    def add_row(self, label: str, *controls: wx.Window) -> None:
        """Add a label with its controls, the first control uses all the space."""
        row = wx.BoxSizer(wx.HORIZONTAL)
        text = wx.StaticText(self, label=label)
        self._labels.append(text)
        row.Add(text, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, self.FromDIP(MEDIUM))

        # The best size of a wx.Choice depends on its longest label
        width = self.FromDIP(120)

        if isinstance(controls[0], wx.Choice):
            best_width = controls[0].GetBestSize().width
            width = min(max(width, best_width), self.FromDIP(300))

        controls[0].SetMinSize(wx.Size(width, -1))

        for index, control in enumerate(controls):
            if index:
                row.AddSpacer(self.FromDIP(SMALL))
            row.Add(control, 0 if index else 1, wx.ALIGN_CENTER_VERTICAL)

        self._sizer.Add(row, 0, wx.EXPAND | wx.TOP, self.FromDIP(MEDIUM))

    def add_buttons(self, *buttons: wx.Button) -> None:
        row = wx.BoxSizer(wx.HORIZONTAL)
        for button in buttons:
            row.Add(button, 0, wx.RIGHT, self.FromDIP(SMALL))
        self._sizer.Add(row, 0, wx.TOP, self.FromDIP(MEDIUM))

    def create_button(self, label: str, handler: Callable[[], Any]) -> wx.Button:
        button = wx.Button(
            self, label=label, style=wx.BU_EXACTFIT if label == "..." else 0
        )
        button.Bind(wx.EVT_BUTTON, lambda _event: handler())
        return button

    def create_text(self, option: str, style: int = 0) -> wx.TextCtrl:
        control = wx.TextCtrl(self, style=style)
        self.bind_option(option, control.GetValue, control.SetValue)
        return control

    def create_choice(self, option: str, choices: dict[str, str]) -> wx.Choice:
        """Create a control for the choices, a dictionary of value -> label."""
        values = list(choices)
        control = wx.Choice(self, choices=list(choices.values()))
        self.bind_option(
            option,
            lambda: values[control.GetSelection()],
            lambda value: control.SetSelection(
                values.index(value) if value in values else 0
            ),
        )
        control.Bind(wx.EVT_CHOICE, lambda _event: self.refresh())
        return control

    def create_spin(self, option: str, minimum: int, maximum: int) -> wx.SpinCtrl:
        control = wx.SpinCtrl(self, min=minimum, max=maximum)
        self.bind_option(option, control.GetValue, control.SetValue)
        return control

    def add_check(self, option: str, label: str) -> wx.CheckBox:
        control = wx.CheckBox(self, label=label)
        control.Bind(wx.EVT_CHECKBOX, lambda _event: self.refresh())
        self.bind_option(option, control.GetValue, control.SetValue)
        self._sizer.Add(control, 0, wx.TOP, self.FromDIP(MEDIUM))
        return control


class GeneralPage(Page):
    def __init__(self, parent: wx.Window):
        super().__init__(parent)

        # Lang code = <ISO 639-1>_<ISO 3166-1 alpha-2>
        languages = {
            "sq_AL": _("Albanian"),
            "ar_SA": _("Arabic"),
            "es_CU": _("Cuba"),
            "cs_CZ": _("Czech"),
            "de_DE": _("German"),
            "en_US": _("English"),
            "fr_FR": _("French"),
            "it_IT": _("Italian"),
            "ja_JP": _("Japanese"),
            "ko_KR": _("Korean"),
            "pl_PL": _("Polish"),
            "pt_BR": _("Portuguese"),
            "ru_RU": _("Russian"),
            "sk_SK": _("Slovak"),
            "es_ES": _("Spanish"),
            "zh_CN": _("Simplified Chinese"),
            "zh_TW": _("Traditional Chinese"),
        }

        self.add_section(_("Appearance"))
        self.add_row(_("Language"), self._create_language(languages))
        self.add_note(_("The language changes after a restart"))
        self.theme = self.create_choice("theme", get_theme_labels())
        self.theme.Enable(can_change_theme())
        self.add_row(_("Theme"), self.theme)

        self.add_section(_("Confirmations"))
        self.add_check("confirm_exit", _("Confirm on exit"))
        self.add_check("confirm_deletion", _("Confirm item deletion"))

        self.add_section(_("Updates"))
        self.add_check("check_releases", _("Look for new versions of yt-dlg"))

        self.add_section(_("When the queue ends"))
        self.add_check("show_completion_popup", _("Show a system notification"))
        self.shutdown = self.add_check("shutdown", _("Shut down the computer"))
        self.sudo: wx.TextCtrl | None = None
        if not IS_WINDOWS:
            self.sudo = self.create_text("sudo_password", wx.TE_PASSWORD)
            self.add_row(_("SUDO password"), self.sudo)

    def _create_language(self, languages: dict[str, str]) -> wx.adv.BitmapComboBox:
        codes = list(languages)
        control = wx.adv.BitmapComboBox(self, style=wx.CB_READONLY)

        for code, name in languages.items():
            flag = catalog.get(code.split("_")[1], catalog["BLANK"])
            control.Append(name, flag.GetBitmap())

        self.bind_option(
            "locale_name",
            lambda: codes[control.GetSelection()],
            lambda code: control.SetSelection(
                codes.index(code if code in codes else "en_US")
            ),
        )
        return control

    def refresh(self) -> None:
        if self.sudo is not None:
            self.sudo.Enable(self.shutdown.GetValue())


class FilesPage(Page):
    # Label -> field, None is a separator
    TEMPLATE_FIELDS = (
        "id",
        "title",
        "ext",
        "uploader",
        "resolution",
        "autonumber",
        None,
        "view_count",
        "like_count",
        "comment_count",
        "age_limit",
        "width",
        "height",
        "extractor",
        None,
        "playlist",
        "playlist_index",
    )

    def __init__(self, parent: wx.Window):
        super().__init__(parent)

        self.add_section(_("Destination"))
        self.path = self.create_text("save_path")
        self.add_row(
            _("Default folder"), self.path, self.create_button("...", self._choose_path)
        )

        self.add_section(_("Filename"))
        self.format = self.create_choice(
            "output_format", {key: _(label) for key, label in OUTPUT_FORMATS.items()}
        )
        self.template = self.create_text("output_template")
        self.template.Bind(wx.EVT_TEXT, lambda _event: self.refresh())
        self.field_button = self.create_button(_("Insert") + "...", self._show_fields)
        self.add_row(_("Filename format"), self.format)
        self.add_row(_("Custom"), self.template, self.field_button)
        self.ascii = self.add_check(
            "restrict_filenames", _("Restrict filenames to ASCII")
        )
        self.preview = self.add_note("", can_be_long=True)

        self.add_section(_("Modification date"))
        self.add_check("nomtime", _("Use the download date instead of the video date"))

    def _choose_path(self) -> None:
        with wx.DirDialog(self, _("Choose Directory"), self.path.GetValue()) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.path.SetValue(dialog.GetPath())

    def _show_fields(self) -> None:
        menu = wx.Menu()

        for field in self.TEMPLATE_FIELDS:
            if field is None:
                menu.AppendSeparator()
            else:
                item = menu.Append(wx.ID_ANY, field)
                menu.Bind(
                    wx.EVT_MENU, lambda _event, field=field: self.add_field(field), item
                )

        show_menu_below(self.field_button, menu)

    def add_field(self, field: str) -> None:
        template = self.template.GetValue()
        prefix = "." if field == "ext" else "-"

        if not template or template[-1] == os.sep:
            prefix = ""

        self.template.SetValue(f"{template}{prefix}%({field})s")

    def refresh(self) -> None:
        options: Options = {}
        self.save(options)
        is_custom = options["output_format"] == "3"
        self.template.Enable(is_custom)
        self.field_button.Enable(is_custom)
        # The label interprets the character &
        name = wx.Control.EscapeMnemonics(preview_filename(options))
        self.preview.SetLabel(f"{_('Preview')}: {name}")


class FormatsPage(Page):
    def __init__(self, parent: wx.Window, dialog: PreferencesDialog):
        super().__init__(parent)

        self.add_section(_("Quality"))
        self.preset = self.create_choice("preset", get_preset_labels())
        self.add_row(_("Default format"), self.preset)
        self.add_row(
            _("Audio quality"),
            self.create_choice(
                "audio_quality", {"0": _("high"), "5": _("mid"), "9": _("low")}
            ),
        )

        self.add_section(_("Custom format"))
        self.filter = wx.TextCtrl(self)
        self.filter.SetHint("bestvideo[height<=480]+bestaudio/best")
        # The option can't be empty, "0" is the best quality
        self.bind_option(
            "video_format",
            lambda: self.filter.GetValue().strip() or "0",
            lambda value: self.filter.SetValue("" if value == "0" else value),
        )
        self.add_row(_("Filter"), self.filter)
        audio_formats = {"": _("Don't convert"), **AUDIO_FORMATS}
        self.add_row(
            _("Convert to audio"), self.create_choice("audio_format", audio_formats)
        )
        self.add_check("to_audio", _("Extract audio from video file"))

        self.add_section(_("After the download"))
        self.add_check("keep_video", _("Keep original files"))
        self.add_check("embed_thumbnail", _("Embed thumbnail in audio file"))
        self.add_check("add_metadata", _("Add metadata to file"))

        self.add_section("FFmpeg")
        self.ffmpeg_path = self.create_text("ffmpeg_path")
        self.ffmpeg_path.SetHint(_("Automatic"))
        self.add_row(
            _("Location"),
            self.ffmpeg_path,
            self.create_button(_("Locate") + "...", self._locate_ffmpeg),
        )
        self.ffmpeg_note = self.add_note("", can_be_long=True)
        self.set_ffmpeg(dialog.requirements.ffmpeg if dialog.requirements else None)
        self.install_button = self.create_button(
            _("Install or update FFmpeg"),
            dialog.start_ffmpeg_installation,
        )
        self.add_buttons(self.install_button)

    def set_ffmpeg(self, ffmpeg: FFmpegLocation | None) -> None:
        """Show the FFmpeg that yt-dlg is using."""
        path = str(ffmpeg.ffmpeg) if ffmpeg else _("not found")
        self.ffmpeg_note.SetLabel(
            wx.Control.EscapeMnemonics(_("In use: {0}").format(path))
        )

    def _locate_ffmpeg(self) -> None:
        with wx.FileDialog(
            self,
            _("Locate FFmpeg"),
            wildcard=f"{FFMPEG_BIN}|{FFMPEG_BIN}*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.ffmpeg_path.SetValue(dialog.GetPath())


class SubtitlesPage(Page):
    # Option of each choice, only one of them can be enabled
    MODES = (None, "write_auto_subs", "write_all_subs", "write_subs")

    UNITS = {
        "": "Bytes",
        "k": "Kilobytes",
        "m": "Megabytes",
        "g": "Gigabytes",
        "t": "Terabytes",
        "p": "Petabytes",
        "e": "Exabytes",
        "z": "Zettabytes",
        "y": "Yottabytes",
    }

    def __init__(self, parent: wx.Window):
        super().__init__(parent)

        # Lang code = ISO 639-1
        languages = {
            "en": _("English"),
            "fr": _("French"),
            "de": _("German"),
            "el": _("Greek"),
            "he": _("Hebrew"),
            "it": _("Italian"),
            "pl": _("Polish"),
            "pt": _("Portuguese"),
            "ru": _("Russian"),
            "es": _("Spanish"),
            "sv": _("Swedish"),
            "tr": _("Turkish"),
            "sq": _("Albanian"),
            "zh": _("Chinese"),
        }

        self.add_section(_("Subtitles"))
        self.mode = wx.Choice(
            self,
            choices=[
                _("None"),
                _("Automatic subtitles (YOUTUBE ONLY)"),
                _("All available subtitles"),
                _("Subtitles by language"),
            ],
        )
        self.mode.Bind(wx.EVT_CHOICE, lambda _event: self.refresh())
        self.options.extend(mode for mode in self.MODES if mode)
        self._loaders.append(self._load_mode)
        self._savers.append(self._save_mode)
        self.language = self.create_choice("subs_lang", languages)
        self.add_row(_("Download"), self.mode)
        self.add_row(_("Language"), self.language)
        self.add_check("embed_subs", _("Embed subtitles into video file (mp4 ONLY)"))

        self.add_section(_("Playlist"))
        self.add_row(_("First video"), self.create_spin("playlist_start", 1, 9999))
        self.add_row(_("Last video"), self.create_spin("playlist_end", 0, 9999))
        self.add_row(_("Maximum downloads"), self.create_spin("max_downloads", 0, 9999))

        self.add_section(_("Filesize"))
        for label, option in (
            (_("Min"), "min_filesize"),
            (_("Max"), "max_filesize"),
        ):
            self.add_row(
                label,
                self.create_spin(option, 0, 9999),
                self.create_choice(f"{option}_unit", self.UNITS),
            )
        self.add_note(_("0 means no limit"))

    def _load_mode(self, options: Options) -> None:
        enabled = [index for index, mode in enumerate(self.MODES) if options.get(mode)]
        self.mode.SetSelection(max(enabled, default=0))

    def _save_mode(self, options: Options) -> None:
        for index, mode in enumerate(self.MODES):
            if mode is not None:
                options[mode] = index == self.mode.GetSelection()

    def refresh(self) -> None:
        self.language.Enable(self.MODES[self.mode.GetSelection()] == "write_subs")


class NetworkPage(Page):
    def __init__(self, parent: wx.Window):
        super().__init__(parent)

        self.add_section(_("Network"))
        self.add_row(_("Proxy"), self.create_text("proxy"))
        self.add_row(_("User agent"), self.create_text("user_agent"))
        self.add_row(_("Referer"), self.create_text("referer"))
        self.add_row(_("Retries"), self.create_spin("retries", 1, 999))

        self.add_section(_("Authentication"))
        self.add_row(_("Username"), self.create_text("username"))
        self.add_row(_("Password"), self.create_text("password", wx.TE_PASSWORD))
        self.add_row(
            _("Video password"), self.create_text("video_password", wx.TE_PASSWORD)
        )
        self.add_note(_("The passwords are not saved when you exit"))


class AdvancedPage(Page):
    def __init__(self, parent: wx.Window, dialog: PreferencesDialog):
        super().__init__(parent)

        self.add_section(_("CLI Backend"))
        self.update_button = self.create_button(
            _("Update"),
            lambda: dialog.start_update(self.backend.GetStringSelection()),
        )
        self.backend = self.create_choice(
            "cli_backend",
            # The name is the same in all the languages
            {YTDLP_BIN: YTDLP_BIN, YOUTUBEDL_BIN: YOUTUBEDL_BIN},
        )
        self.add_row(_("Program"), self.backend, self.update_button)
        self.backend_note = self.add_note(
            _("It may fail on some sites, yt-dlp is recommended")
        )
        # The other controls don't move when it's shown
        item = self._sizer.GetItem(self.backend_note)
        item.SetFlag(item.GetFlag() | wx.RESERVE_SPACE_EVEN_IF_HIDDEN)
        self.add_row(
            _("Simultaneous downloads"), self.create_spin("workers_number", 1, 20)
        )
        self.cmd_args = self.create_text("cmd_args")
        self.cmd_args.Bind(wx.EVT_TEXT, lambda _event: self.refresh())
        self.add_row(_("Extra arguments"), self.cmd_args)
        self.add_check("ignore_errors", _("Ignore errors"))
        self.add_check("ignore_config", _("Ignore CLI Backend config"))
        self.add_check("native_hls", _("Prefer native HLS"))

        self.add_section(_("JavaScript runtime"))
        self.add_note(_("yt-dlp needs it for some formats of YouTube"))
        self.js_note = self.add_note("", can_be_long=True)
        self.js_note.SetToolTip(
            ", ".join(
                f"{runtime.name} >= {'.'.join(map(str, runtime.minimum))}"
                for runtime in RUNTIMES
            )
        )
        self.deno_button = self.create_button(
            _("Install or update Deno"), dialog.start_deno_installation
        )
        self.add_buttons(self.deno_button)
        self.requirements = dialog.requirements

        self.add_section(_("Logging"))
        self.add_check("enable_log", _("Enable log") + f" ({_('after a restart')})")
        self.add_check("youtube_dl_debug", _("Debug CLI Backend"))
        log_manager = dialog.log_manager
        if log_manager is not None:
            self.add_buttons(
                self.create_button(
                    _("Open log"), lambda: open_file(log_manager.log_file)
                ),
                self.create_button(_("Clear log"), log_manager.clear),
            )

    def refresh(self) -> None:
        is_youtube_dl = self.backend.GetStringSelection() == YOUTUBEDL_BIN
        self.backend_note.Show(is_youtube_dl)

        if is_youtube_dl:
            text = _("youtube-dl does not use it")
        elif has_js_runtime_option(self.cmd_args.GetValue().split()):
            text = _("Selected in the extra arguments")
        elif self.requirements is None:
            text = ""  # They are being checked
        else:
            text = _("In use: {0}").format(
                self._get_runtime_label(self.requirements.js_runtime)
            )

        self.js_note.SetLabel(wx.Control.EscapeMnemonics(text))

    @staticmethod
    def _get_runtime_label(runtime: JsRuntime | None) -> str:
        if runtime is None:
            return _("not found")

        return f"{runtime.name} {runtime.version} ({runtime.path})"

    def set_requirements(self, requirements: RequirementsChecked) -> None:
        """Show the runtime that yt-dlp is using."""
        self.requirements = requirements
        self.refresh()


class CategoryList(dv.DataViewListCtrl):
    """Names of the pages, aligned to the left.

    The list of a wx.Listbook centers them, and with wxPython 4.2 it does not change
    its colours with the theme.

    """

    # In DIP
    ROW_HEIGHT = 30

    def __init__(self, parent: wx.Window, labels: list[str]):
        super().__init__(parent, style=dv.DV_SINGLE | dv.DV_NO_HEADER)
        self.SetRowHeight(self.FromDIP(self.ROW_HEIGHT))
        width = max(self.GetTextExtent(label).width for label in labels)
        width += self.FromDIP(EXTRA + LARGE)
        self.AppendIconTextColumn("", width=width, align=wx.ALIGN_LEFT)

        # GTK ignores the height of the rows, but it leaves space for the image
        spacer = get_spacer(SMALL, self.ROW_HEIGHT - SMALL)

        for label in labels:
            self.AppendItem([dv.DataViewIconText(label, spacer)])

        # The borders and the space that some systems leave at the sides
        self.SetMinSize(wx.Size(width + self.FromDIP(MEDIUM), -1))


class PreferencesDialog(wx.Dialog):
    """Preferences grouped by category.

    The updates don't close the dialog, on_backend_event() must be called with their
    events to show the progress and the result.

    Args:
        update_backend: Called with the name of the CLI Backend to update, returns
            True if the update has started.

        install_ffmpeg: Called with this dialog, returns True if the installation has
            started. The user can reject it.

        install_deno: Returns True if the installation has started.

    """

    MIN_SIZE = (600, 420)

    def __init__(
        self,
        parent: wx.Window | None,
        opt_manager: OptionsManager,
        log_manager: LogManager | None = None,
        requirements: RequirementsChecked | None = None,
        can_update: bool = True,
        update_backend: Callable[[str], bool] | None = None,
        install_ffmpeg: Callable[[wx.Window], bool] | None = None,
        install_deno: Callable[[], bool] | None = None,
    ):
        super().__init__(
            parent,
            title=_("Preferences"),
            size=wx.Size(*opt_manager.options["opts_win_size"]),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.opt_manager = opt_manager
        self.log_manager = log_manager
        self.requirements = requirements
        self.can_update = can_update
        self._update_backend = update_backend
        self._install_ffmpeg = install_ffmpeg
        self._install_deno = install_deno
        self._is_updating = False

        self.book = wx.Simplebook(self)
        self.pages: list[Page] = []

        for page, label in (
            (GeneralPage(self.book), _("General")),
            (FilesPage(self.book), _("Files")),
            (FormatsPage(self.book, self), _("Formats")),
            (SubtitlesPage(self.book), _("Subtitles and playlists")),
            (NetworkPage(self.book), _("Network and account")),
            (AdvancedPage(self.book, self), _("Advanced")),
        ):
            self.pages.append(page)
            self.book.AddPage(page, label)
            page.load(opt_manager.options)

        self.formats_page: FormatsPage = self.pages[2]  # type: ignore
        self.advanced_page: AdvancedPage = self.pages[-1]  # type: ignore
        self._set_updating(False)

        self.categories = CategoryList(
            self,
            [self.book.GetPageText(index) for index in range(len(self.pages))],
        )
        self.categories.SelectRow(0)
        self.categories.Bind(dv.EVT_DATAVIEW_SELECTION_CHANGED, self._on_category)
        self.categories.SetFocus()

        reset_button = wx.Button(self, label=_("Restore defaults"))
        reset_button.SetToolTip(_("Restore the options of this page"))
        reset_button.Bind(wx.EVT_BUTTON, self._on_reset)
        # Don't use the stock labels, they follow the language of the system
        ok_button = wx.Button(self, wx.ID_OK, _("OK"))
        ok_button.SetDefault()
        ok_button.Bind(wx.EVT_BUTTON, lambda _event: self.accept())

        dialog_buttons = wx.StdDialogButtonSizer()
        dialog_buttons.AddButton(ok_button)
        dialog_buttons.AddButton(wx.Button(self, wx.ID_CANCEL, _("Cancel")))
        dialog_buttons.Realize()

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        buttons.Add(reset_button, 0, wx.ALIGN_CENTER_VERTICAL)
        # Result of the updates, it does not widen the dialog
        self.status = wx.StaticText(
            self, style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE
        )
        self.status.SetMinSize(wx.Size(1, -1))
        buttons.Add(
            self.status,
            1,
            wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT,
            self.FromDIP(MEDIUM),
        )
        buttons.Add(dialog_buttons, 0, wx.ALIGN_CENTER_VERTICAL)

        sizer = wx.BoxSizer(wx.VERTICAL)
        content = wx.BoxSizer(wx.HORIZONTAL)
        content.Add(self.categories, 0, wx.EXPAND | wx.RIGHT, self.FromDIP(SMALL))
        content.Add(self.book, 1, wx.EXPAND)
        sizer.Add(content, 1, wx.EXPAND | wx.ALL, self.FromDIP(MEDIUM))
        sizer.Add(
            buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, self.FromDIP(LARGE)
        )
        self.SetSizer(sizer)
        self._set_min_size()
        dark_mode(self, is_dark(opt_manager.options["theme"]))
        self.CentreOnParent()

    def _set_min_size(self) -> None:
        """Show the longest page without cutting its texts, if the screen allows it."""
        page_width = max(page.align_labels() for page in self.pages)
        # The pages also have a vertical scrollbar
        scrollbar = max(wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, self), 0)
        list_width = self.categories.GetMinSize().width
        width = page_width + scrollbar + list_width + self.FromDIP(EXTRA + LARGE)

        min_size = self.FromDIP(wx.Size(*self.MIN_SIZE))
        min_size.IncTo(wx.Size(width, -1))
        min_size.DecTo(wx.GetClientDisplayRect().GetSize())
        self.SetMinSize(min_size)

        size = self.GetSize()
        size.IncTo(min_size)
        self.SetSize(size)

    def _on_category(self, event: dv.DataViewEvent) -> None:
        event.Skip()
        row = self.categories.GetSelectedRow()

        if row == wx.NOT_FOUND:
            # There is always a visible page
            self.categories.SelectRow(self.book.GetSelection())
        elif row != self.book.GetSelection():
            self.book.SetSelection(row)

    def start_update(self, name: str) -> None:
        """Update the CLI Backend without closing the dialog.

        The options are not changed, the user can still cancel them.

        """
        if self._update_backend is None:
            return

        if self._update_backend(name):
            self._set_updating(True)
            self._set_status(_("Downloading {0}...").format(name))
        else:
            self._set_status(
                _("Download in progress. Please wait for all downloads to complete")
            )

    def start_ffmpeg_installation(self) -> None:
        """Install FFmpeg without closing the dialog or changing the options."""
        if self._install_ffmpeg is not None and self._install_ffmpeg(self):
            self._set_updating(True)
            self._set_status(_("Downloading {0}...").format("FFmpeg"))

    def start_deno_installation(self) -> None:
        """Install Deno without closing the dialog or changing the options."""
        if self._install_deno is not None and self._install_deno():
            self._set_updating(True)
            self._set_status(_("Downloading {0}...").format("Deno"))

    def on_backend_event(self, event: Event) -> None:
        """Show the progress and the result of the updates."""
        if isinstance(event, UpdateFinished):
            self._set_updating(False)
        elif isinstance(event, RequirementsChecked):
            self.formats_page.set_ffmpeg(event.ffmpeg)
            self.advanced_page.set_requirements(event)
            self._set_updating(self._is_updating)
        elif (
            isinstance(event, (UpdateProgress, UpdateSucceeded, UpdateFailed))
            and event.component is not Component.APP
        ):
            # Only the CLI Backend has a name
            name = getattr(event, "name", "") or (
                "Deno" if event.component is Component.DENO else "FFmpeg"
            )

            if isinstance(event, UpdateProgress):
                text = _("Downloading {0}: {1}%").format(name, event.percent)
            elif isinstance(event, UpdateSucceeded):
                text = _("{0} was installed").format(name)
            else:
                text = _("Failed to install {0}: {1}").format(
                    name, translate(event.message)
                )

            self._set_status(text)

    def _set_updating(self, is_updating: bool) -> None:
        """Only one update at the same time is possible."""
        self._is_updating = is_updating
        can_update = self.can_update and not is_updating
        update_button = self.advanced_page.update_button
        install_button = self.formats_page.install_button
        deno_button = self.advanced_page.deno_button
        buttons = (update_button, install_button, deno_button)

        if is_updating and any(button.HasFocus() for button in buttons):
            # A disabled button loses the focus, and then Escape doesn't work
            self.categories.SetFocus()

        update_button.Enable(
            can_update and not self.opt_manager.options["disable_update"]
        )
        install_button.Enable(can_update and get_install_size() is not None)
        requirements = self.advanced_page.requirements
        runtime = requirements.js_runtime if requirements else None
        deno_button.Enable(can_update and is_deno_useful(runtime))

    def _set_status(self, text: str) -> None:
        self.status.SetLabel(wx.Control.EscapeMnemonics(text))
        self.status.SetToolTip(text)

    def accept(self) -> None:
        """Change the options and close the dialog."""
        for page in self.pages:
            page.save(self.opt_manager.options)

        self.EndModal(wx.ID_OK)

    def reset_page(self, page: Page) -> None:
        """Show the default values, they are applied when the dialog is accepted."""
        options = self.opt_manager.options.copy()
        defaults = self.opt_manager.get_default_options()
        options.update({option: defaults[option] for option in page.options})
        page.load(options)

    def _on_reset(self, _event: wx.CommandEvent) -> None:
        name = self.book.GetPageText(self.book.GetSelection())
        message = _("Restore the default options of the page '{0}'?").format(name)

        with MessageDialog(
            self,
            message,
            _("Restore defaults"),
            is_dark(self.opt_manager.options["theme"]),
        ) as dialog:
            if dialog.ShowModal() == wx.ID_YES:
                self.reset_page(self.pages[self.book.GetSelection()])
