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
from youtube_dl_gui.controller import QueueController
from youtube_dl_gui.events import (
    Component,
    QueueFinished,
    RequirementsChecked,
    UpdateFailed,
)
from youtube_dl_gui.ffmpegmanager import FFmpegLocation
from youtube_dl_gui.icons import CIRCLE_ICONS, get_status_icon_name
from youtube_dl_gui.labels import get_eta, get_speed, get_status, get_title
from youtube_dl_gui.models import (
    DownloadItem,
    DownloadResult,
    DownloadState,
    DownloadUpdate,
)
from youtube_dl_gui.optionsframe import PreferencesDialog
from youtube_dl_gui.optionsmanager import OptionsManager
from youtube_dl_gui.panels import QueueModel
from youtube_dl_gui.utils import Message

FFMPEG = FFmpegLocation(Path("ffmpeg"), FFmpegLocation.SYSTEM)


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

    def set_requirements(self, has_backend, ffmpeg):
        self.controller.emit(RequirementsChecked(has_backend, ffmpeg))
        self.controller.flush()

    def add(self, *urls):
        self.window.add_panel.add_text("\n".join(urls))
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

        self.add("a", "", " b ", "a")
        self.mock_start.assert_called_once_with(False)
        self.assertEqual([item.url for item in panel.model.items], ["a", "b"])
        self.assertEqual(self.window.add_panel.urls.GetValue(), "")
        self.assertTrue(panel.view.IsShown())
        self.assertFalse(panel.empty_text.IsShown())

    def test_download_buttons_size(self):
        """Half of the height of the links and centered with them."""
        panel = self.window.add_panel
        self.window.Layout()
        panel.Layout()
        urls = panel.urls.GetRect()

        for button in (panel.download_button, panel.download_menu_button):
            rect = button.GetRect()
            height = max(urls.height // 2, panel.download_button.GetBestSize().height)
            self.assertAlmostEqual(rect.height, height, delta=1)
            self.assertAlmostEqual(
                rect.y + rect.height / 2, urls.y + urls.height / 2, delta=1
            )

    def test_buttons_without_text(self):
        """Only an icon, and a translated tooltip."""
        with mock.patch.object(panels, "_", lambda text: f"<{text}>"):
            window = mainframe.MainFrame(self.opt_manager)
        add, footer = window.add_panel, window.footer
        buttons = {
            add.download_button: "<Download>",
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
        self.assertEqual(footer.settings.GetSize().height, footer.run.GetSize().height)

    def test_only_add(self):
        self.window.add_panel.add_text("a")
        self.window._download(start=False)
        self.mock_start.assert_not_called()
        self.assertEqual(len(self.controller.downloads), 1)

    def test_no_urls(self):
        self.window._download()
        self.mock_start.assert_not_called()
        self.assertIn("URL", self.window.footer.text.GetLabel())

    def test_actions_depend_on_the_selection(self):
        items = self.add("a", "b", "c")
        self.window.queue_panel.view.UnselectAll()
        self.window._update_actions()
        self.assertEqual(self.get_enabled(), [])

        for state, enabled in (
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
        self.assertFalse(panel.detail.IsShown())
        self.assertIs(items[0].state, DownloadState.QUEUED)

    def test_selection_survives_changes_in_the_list(self):
        items = self.add("a", "b", "c")
        self.select(items[1])
        self.controller.move([items[1].object_id], up=True)
        self.assertEqual(self.window.queue_panel.get_selection(), [items[1]])
        self.controller.remove([items[2].object_id])
        self.assertEqual(self.window.queue_panel.get_selection(), [items[1]])
        self.assertEqual(self.window.queue_panel.model.GetCount(), 2)

    def test_model(self):
        item = self.add("a")[0]
        item.apply(DownloadUpdate(DownloadState.DOWNLOADING, progress=42.9))
        model = self.window.queue_panel.model
        self.assertEqual(model.GetValueByRow(0, QueueModel.PROGRESS), 42)
        status = model.GetValueByRow(0, QueueModel.STATUS)
        self.assertEqual(status.GetText(), "Downloading")
        self.assertTrue(status.GetBitmapBundle().IsOk())

    def test_missing_backend(self):
        self.set_requirements(False, None)
        self.assertTrue(self.window.info_bar.IsShown())
        self.assertFalse(self.window.add_panel.download_button.IsEnabled())
        self.window.add_panel.add_text("a")
        self.window._download()
        self.assertEqual(len(self.controller.downloads), 0)

        self.set_requirements(True, FFMPEG)
        self.assertEqual(self.window._notice, "")
        self.assertTrue(self.window.add_panel.download_button.IsEnabled())

    def test_missing_ffmpeg(self):
        self.set_requirements(True, None)
        self.assertEqual(self.window._notice, "ffmpeg")
        self.assertTrue(self.window.add_panel.download_button.IsEnabled())

    def test_ffmpeg_confirmation(self):
        self.set_requirements(True, None)

        with mock.patch.object(
            mainframe, "get_install_size", return_value=(1, 2)
        ), mock.patch.object(self.window, "_confirm", return_value=True) as confirm:
            self.add("a")
            confirm.assert_not_called()  # The best quality works without it
            self.options["preset"] = "mp3"
            self.add("b")
            self.mock_start.assert_called_with(True)
            self.add("c")
            self.mock_start.assert_called_with(False)
            confirm.assert_called_once()

    def test_failed_update(self):
        self.controller.emit(UpdateFailed(Component.FFMPEG, "offline"))
        self.controller.flush()
        self.assertEqual(self.window._notice, "error")
        self.assertEqual(len(self.window._notice_handlers), 2)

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
        self.assertEqual(len(self.controller.downloads), 0)
        self.assertEqual(self.window.add_panel.get_urls(), ["a"])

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
            self.window.queue_panel.view, "HasFocus", return_value=True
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
        dialog.accept(PreferencesDialog.INSTALL_FFMPEG)
        self.assertEqual(self.options["video_format"], "bestvideo+bestaudio")
        self.assertEqual(dialog.action, PreferencesDialog.INSTALL_FFMPEG)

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

    def test_update_buttons(self):
        self.assertFalse(
            self.create(can_update=False).pages[2].install_button.IsEnabled()
        )
