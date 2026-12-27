"""Contains test cases for the main window and the preferences."""

import sys
import tempfile
from pathlib import Path
from unittest import mock

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.wtc import WidgetTestCase

from youtube_dl_gui import labels, mainframe, panels
from youtube_dl_gui.aboutdialog import AboutDialog
from youtube_dl_gui.controller import QueueController
from youtube_dl_gui.events import (
    AppUpdateReady,
    Component,
    QueueFinished,
    ReleaseFound,
    RequirementsChecked,
    UpdateFailed,
    UpdateFinished,
    UpdateProgress,
    UpdateSucceeded,
)
from youtube_dl_gui.ffmpegmanager import FFmpegLocation
from youtube_dl_gui.jsruntime import JsRuntime
from youtube_dl_gui.icons import CIRCLE_ICONS, get_status_icon_name
from youtube_dl_gui.labels import get_eta, get_speed, get_status, get_title
from youtube_dl_gui.models import (
    DownloadItem,
    DownloadResult,
    DownloadState,
    DownloadUpdate,
    StagedUpdate,
)
from youtube_dl_gui.optionsframe import PreferencesDialog
from youtube_dl_gui.optionsmanager import OptionsManager
from youtube_dl_gui.utils import YOUTUBEDL_BIN, YTDLP_BIN, Message
from youtube_dl_gui.version import __version__

FFMPEG = FFmpegLocation(Path("ffmpeg"), FFmpegLocation.SYSTEM)
NODE = JsRuntime("node", Path("node"), "22.1.0", in_path=True)


class OptionsTestCase(WidgetTestCase):
    def setUp(self):
        super().setUp()
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.opt_manager = OptionsManager(temp_dir.name)
        self.options = self.opt_manager.options
        self.options.update(save_path=temp_dir.name, confirm_exit=False)


class TestLabels(WidgetTestCase):
    def test_labels(self):
        item = DownloadItem("url", [])
        self.assertEqual(
            (get_title(item), get_speed(item), get_eta(item)), ("url", "", "")
        )

        item.apply(
            DownloadUpdate(
                DownloadState.DOWNLOADING,
                speed=1.5 * 1024**2,
                eta=3723,
                filename="a",
                playlist_index=2,
                playlist_size=5,
            )
        )
        self.assertEqual(get_title(item), "(2/5) a")
        self.assertEqual(get_speed(item), "1.5 MiB/s")
        self.assertEqual(get_eta(item), "1:02:03")

    def test_every_state_has_text(self):
        item = DownloadItem("url", [])
        labels = set()
        for state in DownloadState:
            item.state = state
            labels.add(get_status(item))
        self.assertEqual(len(labels), len(DownloadState))

        item.state = DownloadState.COMPLETED
        item.result = DownloadResult.WARNING
        self.assertIn("warnings", get_status(item))
        self.assertEqual(get_status_icon_name(item), "WARNING")

    def test_every_state_has_an_icon(self):
        item = DownloadItem("url", [])
        names = set()
        for state in DownloadState:
            item.state = state
            names.add(get_status_icon_name(item))
        self.assertEqual(len(names), len(DownloadState))
        self.assertLessEqual(names, set(CIRCLE_ICONS))


class TestMainFrame(OptionsTestCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(QueueController, "start", return_value=True)
        self.mock_start = patcher.start()
        self.addCleanup(patcher.stop)
        self.window = mainframe.MainFrame(self.opt_manager)
        self.controller = self.window.controller
        self.set_requirements(True, FFMPEG)

    def set_requirements(self, has_backend, ffmpeg, js_runtime=NODE):
        self.controller.emit(RequirementsChecked(has_backend, ffmpeg, js_runtime))
        self.controller.flush()

    def add(self, *urls):
        self.controller.add(urls)
        self.window._download()
        return self.controller.downloads.get_items()

    def select(self, *items):
        self.window.queue_panel.select([item.object_id for item in items])
        self.window.queue_panel.update_detail()
        self.window._update_actions()

    def get_enabled(self):
        actions = self.window.action_bar
        names = ("pause", "cancel", "remove", "open_file", "clear", "more")
        return [name for name in names if getattr(actions, name).IsEnabled()]

    def test_download(self):
        panel = self.window.queue_panel
        self.assertFalse(panel.view.IsShown())
        self.assertTrue(panel.empty_text.IsShown())

        self.add("a", "b", "a")
        self.mock_start.assert_called_once_with(None, False)
        self.assertEqual([item.url for item in panel.items], ["a", "b"])
        self.assertTrue(panel.view.IsShown())
        self.assertFalse(panel.empty_text.IsShown())

    def test_download_button_position(self):
        """Below the line of the links."""
        panel = self.window.add_panel
        self.window.Layout()
        panel.Layout()
        self.assertFalse(panel.urls.IsMultiLine())
        self.assertGreaterEqual(
            panel.download_button.GetPosition().y, panel.urls.GetRect().GetBottom()
        )

    def test_buttons_without_text(self):
        """Only an icon, and a translated tooltip."""
        with mock.patch.object(panels, "_", lambda text: f"<{text}>"):
            window = mainframe.MainFrame(self.opt_manager)
        add, footer = window.add_panel, window.footer
        buttons = {
            add.download_button: "<Download all>",
            add.open_button: "<Open destination>",
            footer.settings: "<Settings>",
        }
        window.Layout()
        for dark in (False, True, False):
            for panel in (add, footer):
                panel.set_dark(dark)
                panel.Layout()
            sizes = [button.GetSize() for button in buttons]
            for button, tooltip in buttons.items():
                self.assertEqual(button.GetLabel(), "")
                self.assertTrue(button.GetBitmap().IsOk())
                self.assertIn(tooltip, button.GetToolTipText())
                self.assertGreaterEqual(button.GetSize().width, button.FromDIP(36))
            self.assertEqual(sizes, [button.GetSize() for button in buttons])
        self.assertEqual(footer.settings.GetSize().height, footer.stop.GetSize().height)

    def test_written_text(self):
        """The button also uses the text that is not in the list yet."""
        self.window.add_panel.urls.SetValue("ytsearch:two words")
        self.window._download()
        self.mock_start.assert_called_once_with(None, False)
        self.assertEqual(self.window.add_panel.urls.GetValue(), "")
        (item,) = self.controller.downloads.get_items()
        self.assertEqual(item.url, "ytsearch:two words")

    def test_nothing_to_download(self):
        self.window._download()
        self.mock_start.assert_not_called()
        self.assertIn("no videos", self.window.footer.text.GetLabel())

    def test_actions_depend_on_the_selection(self):
        items = self.add("a", "b", "c")
        self.window.queue_panel.select([])
        self.window._update_actions()
        self.assertEqual(self.get_enabled(), [])

        for state, enabled in (
            (DownloadState.READY, ["pause", "cancel", "remove", "more"]),
            (DownloadState.QUEUED, ["pause", "cancel", "remove", "more"]),
            (DownloadState.PAUSED, ["pause", "cancel", "remove", "more"]),
            (DownloadState.DOWNLOADING, ["cancel", "more"]),
            (DownloadState.FAILED, ["remove", "more"]),
            (DownloadState.COMPLETED, ["remove", "open_file", "clear", "more"]),
        ):
            with self.subTest(state=state):
                items[1].state = state
                self.select(items[1])
                self.assertEqual(self.get_enabled(), enabled)

    def test_error_detail(self):
        items = self.add("a", "b")
        items[0].apply(DownloadUpdate(DownloadState.FAILED, error_message="Private"))
        panel = self.window.queue_panel

        self.select(items[1])
        self.assertFalse(panel.detail.IsShown())
        self.select(items[0])
        self.assertTrue(panel.detail.IsShown())
        self.assertEqual(panel.detail_text.GetValue(), "Private")

        self.window._run_on_selection(self.controller.retry)
        self.mock_start.assert_called_with([items[0].object_id])

    def test_selection_survives_changes_in_the_list(self):
        items = self.add("a", "b", "c")
        self.select(items[1])
        self.controller.move([items[1].object_id], up=True)
        self.assertEqual(self.window.queue_panel.get_selection(), [items[1]])
        self.controller.remove([items[2].object_id])
        self.assertEqual(self.window.queue_panel.get_selection(), [items[1]])
        self.assertEqual(len(self.window.queue_panel.rows), 2)

    def test_missing_backend(self):
        self.set_requirements(False, None)
        self.assertTrue(self.window.info_bar.IsShown())
        self.assertFalse(self.window.add_panel.download_button.IsEnabled())
        # It's possible to prepare the list
        self.window.add_panel.add_text("https://site/a")
        self.window._download()
        self.assertEqual(len(self.controller.downloads), 1)
        self.mock_start.assert_not_called()

        self.set_requirements(True, FFMPEG)
        self.assertEqual(self.window._notice, "")
        self.assertTrue(self.window.add_panel.download_button.IsEnabled())

    def test_missing_ffmpeg(self):
        self.set_requirements(True, None)
        self.assertEqual(self.window._notice, "ffmpeg")
        self.assertTrue(self.window.add_panel.download_button.IsEnabled())

    def test_missing_js_runtime(self):
        self.set_requirements(False, None, None)
        self.assertEqual(self.window._notice, "backend")
        self.set_requirements(True, None, None)
        self.assertEqual(self.window._notice, "ffmpeg")
        # Only one notice at the same time
        self.window._close_notice()
        self.assertEqual(self.window._notice, "js_runtime")

        # It was installed
        self.set_requirements(True, FFMPEG)
        self.assertEqual(self.window._notice, "")
        self.set_requirements(True, FFMPEG, None)
        self.assertEqual(self.window._notice, "js_runtime")

        # Ignored forever
        self.window._ignore_js_runtime()
        self.assertEqual(self.window._notice, "")
        self.set_requirements(True, FFMPEG, None)
        self.assertEqual(self.window._notice, "")
        self.assertFalse(self.options["js_runtime_notice"])

    def test_js_runtime_is_not_needed(self):
        for name, value in (
            ("cli_backend", YOUTUBEDL_BIN),
            ("cmd_args", "--js-runtimes bun"),
            ("cmd_args", "--no-js-runtimes"),
        ):
            with self.subTest(value=value), mock.patch.dict(
                self.options, {name: value}
            ):
                self.set_requirements(True, FFMPEG, None)
                self.assertEqual(self.window._notice, "")

    def test_install_deno_from_the_notice(self):
        for can_install in (True, False):
            with self.subTest(can_install=can_install), mock.patch(
                "youtube_dl_gui.jsruntime.can_install_deno", return_value=can_install
            ), mock.patch.object(self.window, "_show_notice") as show:
                self.set_requirements(True, FFMPEG, None)
                buttons = dict(show.call_args[0][3:])
                self.assertEqual("Install Deno" in buttons, can_install)

                if can_install:
                    with mock.patch.object(
                        self.controller, "install_deno", return_value=True
                    ) as install:
                        buttons["Install Deno"]()
                    install.assert_called_once_with()

    def test_ffmpeg_confirmation(self):
        self.set_requirements(True, None)

        with mock.patch.object(
            mainframe, "get_install_size", return_value=(1, 2)
        ), mock.patch.object(self.window, "_confirm", return_value=True) as confirm:
            self.add("a")
            confirm.assert_not_called()  # The best quality works without it
            self.options["preset"] = "mp3"
            self.add("b")
            self.mock_start.assert_called_with(None, True)
            self.add("c")
            self.mock_start.assert_called_with(None, False)
            confirm.assert_called_once()

    def test_failed_update(self):
        self.controller.emit(UpdateFailed(Component.FFMPEG, "offline"))
        self.controller.flush()
        self.assertEqual(self.window._notice, "error")
        self.assertEqual(len(self.window._notice_handlers), 2)

    def send(self, event):
        self.controller.emit(event)
        self.controller.flush()

    def get_notice(self, event) -> tuple:
        """Return the message and the labels of the buttons."""
        with mock.patch.object(self.window, "_show_notice") as show_notice:
            self.send(event)
        _name, message, _icon, *buttons = show_notice.call_args[0]
        return message, [label for label, _handler in buttons]

    def test_release_of_a_standalone_executable(self):
        event = ReleaseFound("2.1.0", "https://site/release", True)
        message, labels = self.get_notice(event)
        self.assertEqual(message, "yt-dlg 2.1.0 is available")
        self.assertEqual(labels, ["Update", "Learn more", "Close"])
        self.send(event)
        self.assertEqual(self.window._notice, "release")

        with mock.patch.object(self.controller, "update_app") as update_app:
            self.window._update_app()
        update_app.assert_called_once_with()
        self.assertEqual(self.window._notice, "")

        path = Path("yt-dlg")
        self.send(AppUpdateReady(StagedUpdate("2.1.0", path, "", path)))
        self.assertEqual(self.window._notice, "app")

    def test_release_of_a_package(self):
        """There is no way to install it from here, only the notice."""
        event = ReleaseFound("2.1.0", "https://site/release", False)
        message, labels = self.get_notice(event)
        self.assertIn("package manager", message)
        self.assertEqual(labels, ["Learn more", "Close"])

        with mock.patch.object(self.window, "_popup") as popup:
            self.window._show_settings_menu()
        labels = [i.GetItemLabel() for i in popup.call_args[0][0].GetMenuItems()]
        self.assertNotIn("Update yt-dlg", labels)

    def test_deno_in_the_settings_menu(self):
        """It's below FFmpeg, and disabled if the system already has Deno."""
        managed = JsRuntime("deno", Path("deno"), "2.9.10", is_managed=True)
        system = JsRuntime("deno", Path("deno"), "2.9.10", in_path=True)

        for runtime, enabled in (
            (None, True),
            (NODE, True),
            (managed, True),
            (system, False),
        ):
            with self.subTest(runtime=runtime), mock.patch.object(
                self.window, "_popup"
            ) as popup, mock.patch(
                "youtube_dl_gui.jsruntime.can_install_deno", return_value=True
            ):
                self.controller.requirements = RequirementsChecked(
                    True, FFMPEG, runtime
                )
                self.window._show_settings_menu()
                items = list(popup.call_args[0][0].GetMenuItems())
                labels = [item.GetItemLabel() for item in items]
                index = labels.index("Install or update Deno")
                self.assertEqual(labels[index - 1], "Install or update FFmpeg")
                self.assertEqual(items[index].IsEnabled(), enabled)

    def test_release_waits_for_other_notices(self):
        self.set_requirements(True, None)
        self.send(ReleaseFound("2.1.0", "https://site/release", True))
        self.assertEqual(self.window._notice, "ffmpeg")
        self.window._close_notice()
        self.assertEqual(self.window._notice, "release")

        # Closed only once
        self.window._close_release()
        self.set_requirements(True, FFMPEG)
        self.assertEqual(self.window._notice, "")

    def test_failed_app_update(self):
        message, labels = self.get_notice(UpdateFailed(Component.APP, "offline"))
        self.assertEqual(message, "Failed to install yt-dlg: offline")
        self.assertEqual(labels, ["Try again", "Close"])

    def set_app_update(self):
        path = Path("yt-dlg")
        self.send(AppUpdateReady(StagedUpdate("2.2.0", path, "", path)))
        self.assertEqual(self.window._notice, "app")

    def restart(self, answer=None) -> bool:
        """Return True if yt-dlg is closed. Without an answer there is no question."""
        with mock.patch.object(self.window, "close") as close, mock.patch.object(
            self.window, "_confirm", return_value=answer
        ) as confirm:
            self.window._restart()
        self.assertEqual(confirm.called, answer is not None)
        self.assertEqual(self.controller._must_restart, close.called)
        return close.called

    def test_app_update_question(self):
        path = Path("yt-dlg")
        event = AppUpdateReady(StagedUpdate("2.2.0", path, "", path))
        message, labels = self.get_notice(event)
        self.assertEqual(message, "yt-dlg 2.2.0 is ready. Restart now?")
        self.assertEqual(labels, ["Restart now", "Later"])

    def test_restart_with_an_empty_queue(self):
        self.set_app_update()
        self.assertTrue(self.restart())

    def test_restart_with_finished_videos(self):
        (item,) = self.add("a")
        item.state = DownloadState.COMPLETED
        self.set_app_update()
        self.assertTrue(self.restart())

    def test_restart_with_active_downloads(self):
        self.add("a")
        self.set_app_update()
        with mock.patch.object(
            QueueController, "is_running", new_callable=mock.PropertyMock
        ) as is_running:
            is_running.return_value = True
            self.assertFalse(self.restart(False))
            # It's still possible to do it later
            self.assertEqual(self.window._notice, "app")
            self.assertTrue(self.restart(True))

    def test_restart_with_waiting_videos(self):
        for state in (DownloadState.READY, DownloadState.PAUSED):
            with self.subTest(state=state):
                (item,) = self.add("a") or self.controller.downloads.get_items()
                item.state = state
                self.set_app_update()
                self.assertFalse(self.restart(False))

    def test_restart_waits_for_the_installations(self):
        """E.g. FFmpeg is being installed."""
        self.set_app_update()
        self.controller._update_thread = mock.Mock()
        self.assertFalse(self.restart())
        self.assertIn("Please wait", self.window.footer.text.GetLabel())
        self.controller._update_thread = None

    def test_restart_later(self):
        self.set_app_update()
        self.window._postpone_restart()
        self.assertEqual(self.window._notice, "")
        self.assertIn(
            "2.2.0 will be installed when you close",
            self.window.footer.text.GetLabel(),
        )
        self.assertFalse(self.controller._must_restart)

        # It does not ask again, but it's in the menu
        self.set_requirements(True, FFMPEG)
        self.assertEqual(self.window._notice, "")
        with mock.patch.object(self.window, "_popup") as popup:
            self.window._show_settings_menu()
        labels = [i.GetItemLabel() for i in popup.call_args[0][0].GetMenuItems()]
        self.assertIn("Restart and update", labels)
        self.assertNotIn("Update yt-dlg", labels)

    def test_question_returns_after_other_notice(self):
        self.set_app_update()
        self.window._show_error("Error")
        self.window._close_notice()
        self.assertEqual(self.window._notice, "app")

    def test_queue_finished(self):
        self.mock_start.return_value = False  # The queue is empty

        with mock.patch.object(mainframe.wx.adv, "NotificationMessage") as notification:
            for stopped, enabled, shown in (
                (True, True, 0),
                (False, False, 0),
                (False, True, 1),
            ):
                self.options["show_completion_popup"] = enabled
                self.controller.emit(QueueFinished(3, 3700, stopped))
                self.controller.flush()
                self.assertEqual(notification.call_count, shown)

        self.assertIn("3 (1:01:40)", self.window.footer.text.GetLabel())

    def test_invalid_destination(self):
        self.options["save_path"] = str(Path(__file__) / "folder")
        self.add("a")
        self.assertEqual(self.window._notice, "error")
        self.mock_start.assert_not_called()
        self.assertEqual(len(self.controller.downloads), 1)

    def test_shortcuts(self):
        def press(key, control=False):
            event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
            event.SetKeyCode(key)
            event.SetControlDown(control)
            self.window._on_key(event)
            return event.GetSkipped()

        for name in ("_download", "show_preferences", "_remove"):
            patcher = mock.patch.object(self.window, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

        self.assertFalse(press(wx.WXK_RETURN, control=True))
        self._download.assert_called_once()
        self.assertFalse(press(ord(","), control=True))
        self.show_preferences.assert_called_once()

        # Delete is for the text while the focus is not in the queue
        self.assertTrue(press(wx.WXK_DELETE))
        self._remove.assert_not_called()
        with mock.patch.object(
            self.window, "FindFocus", return_value=self.window.queue_panel.view
        ):
            self.assertFalse(press(wx.WXK_DELETE))
        self._remove.assert_called_once()
        self.assertTrue(press(wx.WXK_RETURN))

    def test_close_when_the_options_cannot_be_saved(self):
        with mock.patch.object(
            self.opt_manager, "save_to_file", side_effect=OSError("full")
        ), mock.patch.object(self.window, "Destroy") as mock_destroy:
            with self.assertRaises(OSError):
                self.window.close()
        mock_destroy.assert_called_once()

    def test_backend_messages_are_translated(self):
        def translate(text):
            return {"Failed: {0}": "Falhou: {0}"}.get(text, text)

        (item,) = self.add("a")
        with mock.patch.object(labels, "_", translate):
            for message, expected in (
                (Message("Failed: {0}", "{x}"), "Falhou: {x}"),
                ("Failed: {0}", "Failed: {0}"),  # Output of the CLI Backend
            ):
                item.apply(DownloadUpdate(DownloadState.FAILED, error_message=message))
                self.select(item)
                self.assertEqual(
                    self.window.queue_panel.detail_text.GetValue(), expected
                )

    def test_options_are_saved(self):
        self.window.add_panel.set_preset("720p")
        self.window._on_preset(None)
        self.window.close()
        options = OptionsManager(self.opt_manager.config_path).options
        self.assertEqual(options["preset"], "720p")


class TestAbout(OptionsTestCase):
    def get_texts(self, window):
        texts = []
        for child in window.GetChildren():
            texts.append(child.GetLabel())
            texts.extend(self.get_texts(child))
        return texts

    def test_pages(self):
        dialog = AboutDialog(self.frame)
        self.assertIn(f"yt-dlg {__version__}", self.get_texts(dialog))
        about, _changes, history, _license = map(dialog.book.GetPage, range(4))
        self.assertIn("darkstarfire", self.get_texts(about))
        self.assertIn("darkstarfire/youtube-dl-gui", self.get_texts(about))
        self.assertEqual(dialog.book.GetPageText(1), "What's new")
        self.assertEqual(dialog.book.GetPageText(2), "History")
        self.assertLessEqual(
            {
                "1.8.6",
                "Oleksis Fraga",
                "Sotiris Papadopoulos",
                "oleksis/youtube-dl-gui",
            },
            set(self.get_texts(history)),
        )


class TestPreferences(OptionsTestCase):
    def create(self, **kwargs) -> PreferencesDialog:
        dialog = PreferencesDialog(self.frame, self.opt_manager, **kwargs)
        patcher = mock.patch.object(dialog, "EndModal")
        patcher.start()
        self.addCleanup(patcher.stop)
        return dialog

    def test_accept_without_changes(self):
        """No option changes its value only because the dialog was opened."""
        self.options.update(
            write_all_subs=True,
            subs_lang="pl",
            video_format="22",
            min_filesize_unit="k",
            ffmpeg_path="/opt/ffmpeg",
            workers_number=7,
            locale_name="pt_BR",
        )
        expected = self.options.copy()
        self.create().accept()
        self.assertEqual(self.options, expected)

    def test_categories(self):
        dialog = self.create()
        categories, book = dialog.categories, dialog.book
        self.assertEqual(categories.GetItemCount(), len(dialog.pages))
        self.assertEqual(categories.GetColumn(0).GetAlignment(), wx.ALIGN_LEFT)
        for row in range(len(dialog.pages)):
            value = categories.GetValue(row, 0)
            self.assertEqual(value.GetText(), book.GetPageText(row))
            # The space around the text
            spacer = value.GetBitmapBundle()
            self.assertTrue(spacer.IsOk())
            image = spacer.GetBitmap(spacer.GetDefaultSize()).ConvertToImage()
            self.assertGreater(image.GetHeight(), 20)
            self.assertFalse(any(bytes(image.GetAlpha())))
            width = categories.GetTextExtent(book.GetPageText(row)).width
            self.assertLess(width, categories.GetMinSize().width)
        self.assertEqual(categories.GetSelectedRow(), 0)

        event = mock.Mock()
        categories.SelectRow(3)
        dialog._on_category(event)
        self.assertEqual(book.GetSelection(), 3)
        # Ctrl+click removes the selection
        categories.UnselectAll()
        dialog._on_category(event)
        self.assertEqual((book.GetSelection(), categories.GetSelectedRow()), (3, 3))

    def test_changes_need_to_be_accepted(self):
        dialog = self.create()
        formats = dialog.pages[2]
        formats.filter.SetValue("bestvideo+bestaudio")
        self.assertEqual(self.options["video_format"], "0")
        dialog.accept()
        self.assertEqual(self.options["video_format"], "bestvideo+bestaudio")

    def test_reset_only_one_page(self):
        self.options.update(proxy="proxy", retries=3, workers_number=9)
        dialog = self.create()
        dialog.reset_page(dialog.pages[4])
        self.assertEqual(self.options["proxy"], "proxy")
        dialog.accept()
        self.assertEqual((self.options["proxy"], self.options["retries"]), ("", 10))
        self.assertEqual(self.options["workers_number"], 9)

    def test_reset_needs_confirmation(self):
        self.options["confirm_deletion"] = False
        dialog = self.create()

        for answer, expected in ((wx.ID_NO, False), (wx.ID_YES, True)):
            with mock.patch("youtube_dl_gui.optionsframe.MessageDialog") as message:
                message.return_value.__enter__.return_value.ShowModal.return_value = (
                    answer
                )
                dialog._on_reset(None)
            dialog.accept()
            self.assertEqual(self.options["confirm_deletion"], expected)

    def test_every_option_is_in_one_page(self):
        names = [name for page in self.create().pages for name in page.options]
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual(set(names), set(self.options))

    def test_filename(self):
        files = self.create().pages[1]
        self.assertIn("My video.mp4", files.preview.GetLabel())
        self.assertFalse(files.template.IsEnabled())
        files.format.SetSelection(files.format.GetCount() - 1)
        files.template.SetValue("")
        files.add_field("title")
        files.add_field("ext")
        self.assertEqual(files.template.GetValue(), "%(title)s.%(ext)s")
        self.assertTrue(files.template.IsEnabled())

    def test_backend_note(self):
        """Only youtube-dl has a warning, and yt-dlp is the default."""
        dialog = self.create()
        page = dialog.pages[5]
        self.assertEqual(page.backend.GetStringSelection(), YTDLP_BIN)
        self.assertFalse(page.backend_note.IsShown())

        for name, expected in ((YOUTUBEDL_BIN, True), (YTDLP_BIN, False)):
            page.backend.SetStringSelection(name)
            event = wx.CommandEvent(wx.wxEVT_CHOICE, page.backend.GetId())
            page.backend.GetEventHandler().ProcessEvent(event)
            self.assertEqual(page.backend_note.IsShown(), expected)

        self.options["cli_backend"] = YOUTUBEDL_BIN
        self.assertTrue(self.create().pages[5].backend_note.IsShown())

    def test_backend_changes_keep_the_dialog_open(self):
        """Select and update both programs in the real modal dialog."""
        window = mainframe.MainFrame(self.opt_manager)
        steps, errors = [], []

        def run():
            dialog = window._preferences
            try:
                page = dialog.advanced_page
                for name in (YOUTUBEDL_BIN, YTDLP_BIN, YOUTUBEDL_BIN):
                    page.backend.SetStringSelection(name)
                    for control, kind in (
                        (page.backend, wx.wxEVT_CHOICE),
                        (page.update_button, wx.wxEVT_BUTTON),
                    ):
                        event = wx.CommandEvent(kind, control.GetId())
                        control.GetEventHandler().ProcessEvent(event)
                    self.assertFalse(page.update_button.IsEnabled())
                    self.assertIn(name, dialog.status.GetLabel())
                    # The result, while the dialog is open
                    window._on_backend_event(UpdateSucceeded(Component.BACKEND, name))
                    window._on_backend_event(UpdateFinished())
                    self.assertTrue(page.update_button.IsEnabled())
                    self.assertEqual(dialog.status.GetLabel(), f"{name} was installed")
                    self.assertTrue(dialog.IsModal())
                    self.assertTrue(dialog.IsShown())
                    steps.append(name)
            except Exception as error:  # Exceptions in wx callbacks are only printed
                errors.append(error)
            finally:
                dialog.EndModal(wx.ID_CANCEL)

        with mock.patch.object(
            window.controller, "update_backend", return_value=True
        ) as update_backend:
            wx.CallLater(100, run)
            window.show_preferences()

        self.assertEqual(errors, [])
        self.assertEqual(steps, [YOUTUBEDL_BIN, YTDLP_BIN, YOUTUBEDL_BIN])
        self.assertEqual([call[0][0] for call in update_backend.call_args_list], steps)
        # Cancelled, the selected program is still the same
        self.assertEqual(self.options["cli_backend"], YTDLP_BIN)
        self.assertIsNone(window._preferences)

    def test_ffmpeg_installation_keeps_the_dialog_open(self):
        """Use the real button in the real modal dialog."""
        window = mainframe.MainFrame(self.opt_manager)
        errors, done = [], []

        def run():
            dialog = window._preferences
            try:
                page = dialog.formats_page
                buttons = (page.install_button, dialog.advanced_page.update_button)
                page.preset.SetSelection(1)
                positions = [child.GetPosition() for child in page.GetChildren()]
                event = wx.CommandEvent(wx.wxEVT_BUTTON, page.install_button.GetId())
                page.install_button.GetEventHandler().ProcessEvent(event)
                self.assertFalse(any(button.IsEnabled() for button in buttons))

                for event, text in (
                    (UpdateProgress(Component.FFMPEG, 40), "Downloading FFmpeg: 40%"),
                    (UpdateSucceeded(Component.FFMPEG), "FFmpeg was installed"),
                ):
                    window._on_backend_event(event)
                    self.assertEqual(dialog.status.GetLabel(), text)

                window._on_backend_event(RequirementsChecked(True, FFMPEG))
                window._on_backend_event(UpdateFinished())
                self.assertIn(str(FFMPEG.ffmpeg), page.ffmpeg_note.GetLabel())
                self.assertTrue(all(button.IsEnabled() for button in buttons))
                self.assertEqual(
                    positions, [child.GetPosition() for child in page.GetChildren()]
                )
                self.assertTrue(dialog.IsModal())
                self.assertTrue(dialog.IsShown())
                done.append(True)
            except Exception as error:  # Exceptions in wx callbacks are only printed
                errors.append(error)
            finally:
                dialog.EndModal(wx.ID_CANCEL)

        preset = self.options["preset"]
        with mock.patch.object(
            window.controller, "install_ffmpeg", return_value=True
        ) as install, mock.patch(
            "youtube_dl_gui.optionsframe.get_install_size", return_value=(1, 2)
        ):
            wx.CallLater(100, run)
            window.show_preferences()

        self.assertEqual((errors, done), ([], [True]))
        install.assert_called_once_with()
        self.assertEqual(self.options["preset"], preset)

    def test_failed_ffmpeg_installation(self):
        dialog = self.create(install_ffmpeg=lambda parent: True)
        dialog.start_ffmpeg_installation()
        dialog.on_backend_event(UpdateFailed(Component.FFMPEG, "offline"))
        self.assertEqual(dialog.status.GetLabel(), "Failed to install FFmpeg: offline")
        dialog.EndModal.assert_not_called()

    def test_rejected_ffmpeg_installation(self):
        """The user wants to keep the FFmpeg of the system."""
        window = mainframe.MainFrame(self.opt_manager)
        window.controller.requirements = RequirementsChecked(True, FFMPEG)
        dialog = self.create(install_ffmpeg=window.install_ffmpeg)
        with mock.patch.object(
            window.controller, "install_ffmpeg"
        ) as install, mock.patch.object(
            window, "_confirm", return_value=False
        ) as confirm:
            dialog.start_ffmpeg_installation()
        install.assert_not_called()
        self.assertIs(confirm.call_args[0][2], dialog)
        self.assertEqual(dialog.status.GetLabel(), "")
        self.assertTrue(dialog.advanced_page.update_button.IsEnabled())

    def test_js_runtime(self):
        """The text depends on the program and on the extra arguments."""
        dialog = self.create()
        page = dialog.advanced_page
        # Still unknown
        self.assertEqual(page.js_note.GetLabel(), "")

        dialog.on_backend_event(RequirementsChecked(True, FFMPEG))
        self.assertEqual(page.js_note.GetLabel(), "In use: not found")

        runtime = JsRuntime("node", Path("node"), "22.1.0", in_path=True)
        dialog.on_backend_event(RequirementsChecked(True, FFMPEG, runtime))
        self.assertEqual(page.js_note.GetLabel(), "In use: node 22.1.0 (node)")

        page.cmd_args.SetValue("--js-runtimes bun")
        self.assertIn("extra arguments", page.js_note.GetLabel())
        page.backend.SetStringSelection(YOUTUBEDL_BIN)
        page.refresh()
        self.assertIn("youtube-dl", page.js_note.GetLabel())

    def test_deno_installation(self):
        window = mainframe.MainFrame(self.opt_manager)
        with mock.patch.object(
            window.controller, "install_deno", return_value=True
        ) as install, mock.patch(
            "youtube_dl_gui.jsruntime.can_install_deno", return_value=True
        ):
            dialog = self.create(
                requirements=RequirementsChecked(True, FFMPEG),
                install_deno=window.install_deno,
            )
            button = dialog.advanced_page.deno_button
            self.assertTrue(button.IsEnabled())
            dialog.start_deno_installation()
            install.assert_called_once_with()
            self.assertFalse(button.IsEnabled())

            for event, text in (
                (UpdateProgress(Component.DENO, 40), "Downloading Deno: 40%"),
                (UpdateFailed(Component.DENO, "bad"), "Failed to install Deno: bad"),
                (UpdateSucceeded(Component.DENO), "Deno was installed"),
            ):
                window._on_backend_event(event)
                dialog.on_backend_event(event)
                self.assertEqual(dialog.status.GetLabel(), text)

            deno = JsRuntime("deno", Path("deno"), "2.9.10", is_managed=True)
            dialog.on_backend_event(RequirementsChecked(True, FFMPEG, deno))
            # The installation has not finished
            self.assertFalse(button.IsEnabled())
            dialog.on_backend_event(UpdateFinished())
            self.assertTrue(button.IsEnabled())

            # The one of the system has priority
            deno = JsRuntime("deno", Path("deno"), "2.9.10", in_path=True)
            dialog.on_backend_event(RequirementsChecked(True, FFMPEG, deno))
            self.assertFalse(button.IsEnabled())

    def test_disabled_updates(self):
        """The end of an installation must not enable the other button."""
        self.options["disable_update"] = True
        dialog = self.create()
        dialog.on_backend_event(UpdateFinished())
        self.assertFalse(dialog.advanced_page.update_button.IsEnabled())

    def test_focus_is_kept_during_an_update(self):
        """Escape doesn't close the dialog if no control has the focus."""
        dialog = self.create(update_backend=lambda name: True)
        button = dialog.advanced_page.update_button

        for has_focus in (True, False):
            with self.subTest(has_focus=has_focus), mock.patch.object(
                button, "HasFocus", return_value=has_focus
            ), mock.patch.object(dialog.categories, "SetFocus") as set_focus:
                dialog.start_update(YTDLP_BIN)
                self.assertEqual(set_focus.called, has_focus)
                dialog.on_backend_event(UpdateFinished())

    def test_failed_backend_update(self):
        dialog = self.create(update_backend=lambda name: True)
        dialog.start_update(YOUTUBEDL_BIN)
        dialog.on_backend_event(
            UpdateFailed(Component.BACKEND, "offline", YOUTUBEDL_BIN)
        )
        dialog.on_backend_event(UpdateFinished())
        self.assertEqual(
            dialog.status.GetLabel(), f"Failed to install {YOUTUBEDL_BIN}: offline"
        )
        self.assertTrue(dialog.advanced_page.update_button.IsEnabled())
        dialog.EndModal.assert_not_called()

    def test_update_buttons(self):
        self.assertFalse(
            self.create(can_update=False).pages[2].install_button.IsEnabled()
        )
