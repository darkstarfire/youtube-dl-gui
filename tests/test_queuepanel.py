"""Contains test cases for the line of the links and for the list of downloads."""

import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import wx

PATH = Path(__file__).parent
sys.path.insert(0, str(PATH.parent))

from tests.test_mainframe import FFMPEG, NODE, OptionsTestCase
from tests.test_preview import create_png

from youtube_dl_gui import mainframe, panels, queuepanel
from youtube_dl_gui.controller import QueueController
from youtube_dl_gui.events import ItemChanged, PreviewLoaded, RequirementsChecked
from youtube_dl_gui.models import DownloadState, DownloadUpdate, Preview, PreviewState
from youtube_dl_gui.queuepanel import QueuePanel, load_thumbnail

URLS = [f"https://site/{index}" for index in range(4)]


class ListTestCase(OptionsTestCase):
    """The previews and the time are simulated, the downloads don't start."""

    def setUp(self):
        super().setUp()
        self.options["confirm_deletion"] = False
        for target, name in (
            ("youtube_dl_gui.controller", "PreviewLoader"),
            ("youtube_dl_gui.controller", "DownloadManager"),
        ):
            patcher = mock.patch(f"{target}.{name}")
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(wx.Timer, "StartOnce")
        self.mock_timer = patcher.start()
        self.addCleanup(patcher.stop)

        self.loader = self.PreviewLoader.return_value
        self.window = mainframe.MainFrame(self.opt_manager)
        self.controller = self.window.controller
        self.add_panel = self.window.add_panel
        self.panel = self.window.queue_panel
        self.emit(RequirementsChecked(True, FFMPEG, NODE))
        self.mock_timer.reset_mock()

    def emit(self, *events):
        for event in events:
            self.controller.emit(event)
        self.controller.flush()

    def add(self, *urls) -> list:
        self.add_panel.add_text("\n".join(urls))
        return self.controller.downloads.get_items()

    def get_urls(self) -> list:
        """Return the visible sequence, it's always the one of the queue."""
        children = self.panel.view.GetSizer().GetChildren()
        rows = [child.GetWindow() for child in children][1:]
        urls = [row.item.url for row in rows]
        items = self.controller.downloads.get_items()
        self.assertEqual(urls, [item.url for item in items])
        return urls

    def get_row(self, item) -> queuepanel.ItemRow:
        return self.panel.rows[item.object_id]

    def set_preview(self, item, title="Title", **kwargs):
        preview = Preview(item.url, title, **kwargs)
        self.emit(PreviewLoaded(1, item.object_id, preview))

    def click(self, button: wx.Button) -> None:
        event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button.GetId())
        event.SetEventObject(button)
        with mock.patch.object(
            wx, "CallLater", side_effect=lambda _delay, function, *args: function(*args)
        ):
            button.ProcessEvent(event)


class TestInput(ListTestCase):
    def paste(self, text: str) -> bool:
        """Return True if the control receives the text as usual."""

        def get_data(data):
            data.SetText(text)
            return True

        event = wx.CommandEvent(wx.wxEVT_TEXT_PASTE)
        with mock.patch.object(panels.wx, "TheClipboard") as clipboard:
            clipboard.GetData.side_effect = get_data
            self.add_panel._on_paste(event)
        return event.GetSkipped()

    def write(self, text: str):
        self.add_panel.urls.SetValue(text)

    def fire(self):
        self.add_panel._on_draft_timer(mock.Mock())

    def test_paste_one_link(self):
        self.assertFalse(self.paste(f" {URLS[0]}\n"))
        self.assertEqual(self.get_urls(), URLS[:1])
        self.assertEqual(self.add_panel.urls.GetValue(), "")
        self.loader.request.assert_called_once()

    def test_paste_several_links(self):
        self.assertFalse(self.paste("\n".join(URLS[:2]) + " " + "".join(URLS[2:])))
        self.assertEqual(self.get_urls(), URLS)
        requested = [call[0][1] for call in self.loader.request.call_args_list]
        self.assertEqual(requested, URLS)

        # The same batch again
        self.assertFalse(self.paste("\n".join(URLS)))
        self.assertEqual(self.get_urls(), URLS)
        self.assertIn("4", self.window.footer.text.GetLabel())
        self.assertEqual(self.loader.request.call_count, 4)

    def test_paste_other_text(self):
        self.assertTrue(self.paste("two words"))
        self.assertEqual(len(self.controller.downloads), 0)

    def test_drop(self):
        for target in (self.add_panel, self.add_panel.urls):
            drop = target.GetDropTarget()
            self.assertIsInstance(drop, panels.LinkDropTarget)

        for text, uris, expected in (
            (URLS[0], None, URLS[:1]),
            (None, "\r\n".join(["# comment", *URLS]), URLS),
        ):
            received = []
            drop = panels.LinkDropTarget(received.append)
            data = drop._text if uris is None else drop._uris
            if uris is None:
                drop._text.SetText(text)
            else:
                drop._uris.SetData(uris.encode())
            with mock.patch.object(
                drop, "GetData", return_value=True
            ), mock.patch.object(drop, "_data") as composite, mock.patch.object(
                wx, "CallLater"
            ) as later:
                composite.GetReceivedFormat.return_value = data.GetFormat()
                self.assertEqual(drop.OnData(0, 0, wx.DragCopy), wx.DragCopy)
            later.call_args[0][1](*later.call_args[0][2:])
            self.assertEqual(panels.extract_links(received[0]), expected)

    def test_debounce(self):
        """A link is not used until the user stops writing."""
        for length in range(len("https://s"), len(URLS[0]) + 1):
            self.write(URLS[0][:length])
        self.mock_timer.assert_called_with(panels.AddPanel.DRAFT_DELAY)
        self.assertEqual(len(self.controller.downloads), 0)
        self.fire()
        self.assertEqual(self.get_urls(), URLS[:1])
        # The user can still change it
        self.assertEqual(self.add_panel.urls.GetValue(), URLS[0])

    def test_change_the_link_before_the_preview(self):
        self.write(URLS[0])
        self.fire()
        (item,) = self.controller.downloads.get_items()
        self.write(URLS[0] + "x")
        self.loader.cancel.assert_called_once_with(item.object_id)
        self.assertEqual(self.get_urls(), [])
        self.fire()
        self.assertEqual(self.get_urls(), [URLS[0] + "x"])
        self.write("")
        self.assertEqual(self.get_urls(), [])

    def test_written_link_is_kept(self):
        """The line is ready for the next link when the preview is ready."""
        self.write(URLS[0])
        self.fire()
        self.set_preview(*self.controller.downloads.get_items())
        self.assertEqual(self.add_panel.urls.GetValue(), "")
        self.write(URLS[1])
        self.assertTrue(self.add_panel.accept())  # Enter
        self.assertEqual(self.get_urls(), URLS[:2])

    def test_written_link_is_not_duplicated(self):
        self.write(URLS[0])
        self.fire()
        self.paste("\n".join(URLS))
        self.write("")
        self.assertEqual(self.get_urls(), URLS)

    def test_written_link_already_downloading(self):
        self.write(URLS[0])
        self.fire()
        (item,) = self.controller.downloads.get_items()
        self.window._download_item(item.object_id)
        self.write("")
        self.assertEqual(self.get_urls(), URLS[:1])
        self.assertIs(item.state, DownloadState.QUEUED)

    def test_text_with_several_links(self):
        """GTK can also paste with the middle button."""
        self.write(" ".join(URLS))
        self.fire()
        self.assertEqual(self.get_urls(), URLS)
        self.assertEqual(self.add_panel.urls.GetValue(), "")


class TestRows(ListTestCase):
    def test_preview_is_persistent(self):
        path = Path(self.options["save_path"], "a.png")
        path.write_bytes(create_png())
        (item,) = self.add(URLS[0])
        row = self.get_row(item)
        self.assertEqual(row.title.GetLabelText(), URLS[0])
        self.assertIn("Loading", row.detail.GetLabelText())
        height = row.GetBestSize().height

        self.set_preview(item, "A & B", uploader="Me", duration=3723, thumbnail=path)

        def check():
            self.assertIs(self.get_row(item), row)
            self.assertTrue(row.IsShown())
            self.assertTrue(row.has_thumbnail)
            self.assertEqual(row.title.GetLabelText(), "A & B")
            self.assertIn("Me", row.detail.GetLabelText())
            self.assertIn("1:02:03", row.detail.GetLabelText())

        check()
        self.assertEqual(row.GetBestSize().height, height)
        self.add(*URLS)
        check()

        self.window._download()
        for state in (
            DownloadState.PREPARING,
            DownloadState.DOWNLOADING,
            DownloadState.PROCESSING,
            DownloadState.COMPLETED,
        ):
            item.apply(DownloadUpdate(state, filename="other name", extension=".mp4"))
            self.emit(ItemChanged(item.object_id))
            check()
        self.add("https://site/new")
        check()

        self.click(row.remove_button)
        self.assertEqual(self.get_urls(), [*URLS[1:], "https://site/new"])
        self.assertNotIn(item.object_id, self.panel.rows)

    def test_progress(self):
        """Every item has its own progress."""
        first, second, *_others = self.add(*URLS)
        for item, progress in ((first, 42.9), (second, 7.0)):
            item.apply(
                DownloadUpdate(
                    DownloadState.DOWNLOADING, progress=progress, speed=2048.0, eta=61
                )
            )
        self.emit(ItemChanged(first.object_id), ItemChanged(second.object_id))
        self.assertEqual(self.get_row(first).gauge.GetValue(), 42)
        self.assertEqual(self.get_row(second).gauge.GetValue(), 7)
        status = self.get_row(first).status.GetLabelText()
        for text in ("Downloading", "42%", "2.0 KiB/s", "1:01"):
            self.assertIn(text, status)
        self.assertFalse(self.get_row(first).download_button.IsEnabled())
        self.assertFalse(self.get_row(_others[0]).gauge.IsShown())
        self.assertTrue(self.get_row(_others[0]).download_button.IsEnabled())

    def test_failed_preview_does_not_block_the_rest(self):
        first, second = self.add(*URLS[:2])
        self.emit(PreviewLoaded(1, first.object_id, None))
        self.set_preview(second)
        self.assertIs(first.preview_state, PreviewState.UNAVAILABLE)
        self.assertIn("not available", self.get_row(first).detail.GetLabelText())
        self.assertEqual(self.get_row(second).title.GetLabelText(), "Title")
        self.assertFalse(self.window.info_bar.IsShown())
        self.assertTrue(self.get_row(first).download_button.IsEnabled())

    def test_buttons(self):
        with mock.patch.object(queuepanel, "_", lambda text: f"<{text}>"):
            first, second, third = self.add(*URLS[:3])
        row = self.get_row(second)
        self.window.Layout()
        row.Layout()

        for button, icon, tooltip in (
            (row.download_button, "download", "<Download only this video>"),
            (row.remove_button, "remove", "<Remove only this video>"),
        ):
            self.assertEqual(button.GetLabel(), "")
            self.assertEqual(button.GetToolTipText(), tooltip)
            self.assertEqual(row._icons[button], icon)
            self.assertTrue(button.GetBitmap().IsOk())
            # They are at the end of the row
            self.assertGreater(
                button.GetPosition().x, row.status.GetParent().GetSize().width // 2
            )

        self.click(row.download_button)
        self.assertEqual(
            [item.state for item in (first, second, third)],
            [DownloadState.READY, DownloadState.QUEUED, DownloadState.READY],
        )
        self.click(row.remove_button)
        self.assertEqual(self.get_urls(), [URLS[0], URLS[2]])

    def test_remove_an_active_item(self):
        first, second = self.add(*URLS[:2])
        self.window._download()
        first.state = DownloadState.DOWNLOADING
        self.click(self.get_row(first).remove_button)
        self.DownloadManager.return_value.cancel.assert_called_once_with(
            first.object_id
        )
        first.state = DownloadState.CANCELLED
        self.emit(ItemChanged(first.object_id))
        self.assertEqual(self.get_urls(), [URLS[1]])
        self.assertIs(second.state, DownloadState.QUEUED)

    def test_remove_needs_confirmation(self):
        self.options["confirm_deletion"] = True
        (item,) = self.add(URLS[0])
        for answer, count in ((False, 1), (True, 0)):
            with mock.patch.object(self.window, "_confirm", return_value=answer):
                self.click(self.get_row(item).remove_button)
            self.assertEqual(len(self.controller.downloads), count)

    def test_download_all_is_one_update(self):
        """The states of several items don't repeat the layout nor the painting."""
        urls = [f"https://site/{index}" for index in range(8)]
        items = self.add(*urls)
        methods = {
            name: mock.patch.object(target, name, wraps=getattr(target, name))
            for target, name in (
                (self.panel, "Layout"),
                (self.panel, "sync"),
                (self.panel.view, "FitInside"),
                (self.panel.view, "Freeze"),
                (self.panel.view, "Thaw"),
            )
        }
        with methods["Layout"] as layout, methods["sync"] as sync, methods[
            "FitInside"
        ] as fit, methods["Freeze"] as freeze, methods["Thaw"] as thaw:
            self.window._download()
            self.assertEqual({i.state for i in items}, {DownloadState.QUEUED})
            self.assertEqual((freeze.call_count, thaw.call_count), (1, 1))

            for progress in range(5):
                for item in items:
                    item.apply(
                        DownloadUpdate(DownloadState.DOWNLOADING, progress=progress)
                    )
                    self.controller.emit(ItemChanged(item.object_id))
            self.controller.flush()
            self.assertEqual((freeze.call_count, thaw.call_count), (2, 2))
            for method in (layout, sync, fit):
                method.assert_not_called()
        self.assertFalse(self.panel.view.IsFrozen())
        for item in items:
            self.assertEqual(self.get_row(item).gauge.GetValue(), 4)

    def test_the_layout_changes_with_the_detail(self):
        (item,) = self.add(URLS[0])
        self.panel.click(item.object_id)
        for message in ("bad", ""):
            item.error_message = message
            with mock.patch.object(self.panel, "Layout") as layout:
                for _index in range(3):
                    self.emit(ItemChanged(item.object_id))
            layout.assert_called_once()
            self.assertEqual(self.panel.detail.IsShown(), bool(message))

    def test_big_batch(self):
        """The user interface is not blocked while the rows are created."""
        step = QueuePanel.ROWS_PER_STEP
        urls = [f"https://site/{index}" for index in range(step + 5)]
        with mock.patch.object(wx, "CallLater") as later:
            self.add(*urls)
            self.assertEqual(len(self.panel.rows), step)
            later.call_args[0][1]()
        self.assertEqual(self.get_urls(), urls)

    def test_long_title_does_not_change_the_window(self):
        (item,) = self.add(URLS[0])
        width = self.window._panel.GetSizer().GetMinSize().width
        self.set_preview(item, "W" * 500, uploader="W" * 500)
        self.assertLessEqual(self.window._panel.GetSizer().GetMinSize().width, width)

    def test_thumbnail_keeps_the_aspect_ratio(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "a.png")
            path.write_bytes(create_png(20, 40))
            bitmap = load_thumbnail(path, (96, 54)).GetBitmap(wx.Size(96, 54))
            image = bitmap.ConvertToImage()
            self.assertEqual(image.GetSize(), (96, 54))
            visible = [x for x in range(96) if image.GetAlpha(x, 27) > 128]
            self.assertAlmostEqual(len(visible), 27, delta=1)

            path.write_bytes(b"not an image")
            self.assertIsNone(load_thumbnail(path, (96, 54)))


class TestOrder(ListTestCase):
    def setUp(self):
        super().setUp()
        self.items = self.add(*URLS)
        self.window.SetSize(self.window.FromDIP(wx.Size(800, 700)))
        self.window.Layout()
        self.window._panel.Layout()
        self.panel.Layout()
        self.panel.view.Layout()

    def send(self, name: str, item, y: int, is_down: bool = True):
        """Send a mouse event to the title of the row, y is a position of the list."""
        window = self.get_row(item).title
        event = wx.MouseEvent(getattr(wx, f"wxEVT_{name}"))
        event.SetEventObject(window)
        event.SetLeftDown(is_down)
        position = window.ScreenToClient(self.panel.view.ClientToScreen(wx.Point(5, y)))
        event.SetPosition(position)
        window.ProcessEvent(event)

    def drag(self, item, y: int, drop: bool = True):
        rect = self.get_row(item).GetRect()
        self.send("LEFT_DOWN", item, rect.y + rect.height // 2)
        for position in (rect.y, y):
            self.send("MOTION", item, position)
        if drop:
            self.send("LEFT_UP", item, y, is_down=False)

    def get_middle(self, item) -> int:
        rect = self.get_row(item).GetRect()
        return rect.y + rect.height // 2

    def get_order(self) -> str:
        return "".join(url[-1] for url in self.get_urls())

    def test_drag(self):
        self.drag(self.items[0], self.get_middle(self.items[2]) + 5)
        self.assertEqual(self.get_order(), "1203")
        self.assertFalse(self.panel.is_dragging)
        self.assertFalse(self.panel.view.HasCapture())
        self.panel.view.Layout()
        self.drag(self.items[3], self.get_middle(self.items[1]) - 5)
        self.assertEqual(self.get_order(), "3120")
        self.panel.view.Layout()
        self.drag(self.items[3], 5000)
        self.assertEqual(self.get_order(), "1203")

        # It's also the sequence of the downloads
        self.window._download()
        order = []
        while self.controller.downloads.fetch_next() is not None:
            item = self.controller.downloads.fetch_next()
            order.append(item.url[-1])
            item.state = DownloadState.COMPLETED
        self.assertEqual("".join(order), "1203")

    def test_drag_while_downloading(self):
        """The sequence can change after starting the queue."""
        self.window._download()
        self.items[0].state = DownloadState.DOWNLOADING
        self.drag(self.items[3], self.get_middle(self.items[1]) - 5)
        self.assertEqual(self.controller.downloads.fetch_next(), self.items[3])

    def test_drag_several_items(self):
        self.panel.click(self.items[1].object_id)
        self.panel.click(self.items[3].object_id, control=True)
        self.drag(self.items[3], 0)
        self.assertEqual(self.get_order(), "1302")
        self.assertEqual(len(self.panel.get_selection()), 2)

    def test_marker(self):
        """A line shows where the item will be."""
        self.drag(self.items[0], self.get_middle(self.items[2]) + 5, drop=False)
        self.assertTrue(self.panel.is_dragging)
        self.assertIs(self.panel._marker, self.get_row(self.items[2]).separator)
        self.send("MOTION", self.items[0], 0)
        self.assertIs(self.panel._marker, self.panel.first_line)

        with mock.patch.object(wx, "GetKeyState", return_value=True):  # Escape
            self.panel._on_scroll_timer(mock.Mock())
        self.assertFalse(self.panel.is_dragging)
        self.assertIsNone(self.panel._marker)
        self.assertFalse(self.panel.view.HasCapture())
        self.assertEqual(self.get_order(), "0123")

    def test_item_removed_while_dragging(self):
        self.drag(self.items[0], self.get_middle(self.items[2]) + 5, drop=False)
        self.controller.remove([self.items[2].object_id])
        self.controller.remove([self.items[0].object_id])
        self.assertFalse(self.panel.is_dragging)
        self.assertEqual(self.get_order(), "13")

    def test_click_is_not_a_drag(self):
        y = self.get_middle(self.items[1])
        self.send("LEFT_DOWN", self.items[1], y)
        self.send("MOTION", self.items[1], y + 2)
        self.send("LEFT_UP", self.items[1], y + 2, is_down=False)
        self.assertEqual(self.get_order(), "0123")
        self.assertEqual(self.panel.get_selection(), [self.items[1]])

    def test_selection(self):
        ids = [item.object_id for item in self.items]
        self.panel.click(ids[0])
        self.panel.click(ids[2], shift=True)
        self.assertEqual(self.panel.get_selection(), self.items[:3])
        self.panel.click(ids[1], control=True)
        self.assertEqual(self.panel.get_selection(), [self.items[0], self.items[2]])
        self.panel.click(ids[3])
        self.panel.select_next(1)
        self.assertEqual(self.panel.get_selection(), [self.items[3]])
        self.panel.select_next(-1)
        self.assertEqual(self.panel.get_selection(), [self.items[2]])

    def test_keyboard(self):
        """The order can also be changed without the mouse."""
        self.panel.click(self.items[1].object_id)
        event = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
        event.SetKeyCode(wx.WXK_UP)
        event.SetAltDown(True)
        with mock.patch.object(self.window, "FindFocus", return_value=self.panel.view):
            self.window._on_key(event)
        self.assertEqual(self.get_order(), "1023")


BACKEND = """#!{python}
import json, sys
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if "--load-info-json" in args:
    with open(args[args.index("--load-info-json") + 1]) as file:
        url = json.load(file)["webpage_url"]
else:
    url = args[-1]
name = url.rsplit("/", 1)[1]
if name == "bad":
    sys.exit("ERROR: bad video")
if "--dump-single-json" in args:
    print(json.dumps({{
        "id": name, "extractor_key": "Site", "webpage_url": url, "title": "T" + name,
        "formats": [{{"url": url}}],
    }}))
else:
    print("[download] Destination: " + name + ".mp4", flush=True)
    print("[download]  50.0% of 1.00MiB at 1.00MiB/s ETA 00:01", flush=True)
"""


@unittest.skipIf(sys.platform == "win32", "The CLI Backend is a script")
class TestWholeFlow(OptionsTestCase):
    """Real threads and processes, from the paste to the end of the downloads."""

    def wait(self, condition):
        limit = time.monotonic() + 30
        while not condition():
            self.assertLess(time.monotonic(), limit)
            wx.Yield()
            time.sleep(0.01)

    def create(self) -> mainframe.MainFrame:
        directory = Path(self.options["save_path"])
        log = directory / "log"
        backend = directory / "yt-dlp"
        backend.write_text(BACKEND.format(python=sys.executable, log=str(log)))
        backend.chmod(0o755)
        self.options.update(
            youtubedl_path=str(directory),
            cli_backend="yt-dlp",
            disable_update=True,
            workers_number=1,
            show_completion_popup=False,
        )
        window = mainframe.MainFrame(self.opt_manager)
        self.addCleanup(window.controller.close)
        self.log = log
        return window

    def test_download_all_while_the_previews_are_loading(self):
        """The click does not wait, and every video is only loaded once."""
        window = self.create()
        controller = window.controller
        controller.emit(RequirementsChecked(True, FFMPEG, NODE))
        controller.flush()
        threads = []
        popen = subprocess.Popen

        def create_process(*args, **kwargs):
            threads.append(threading.current_thread())
            return popen(*args, **kwargs)

        with mock.patch.object(subprocess, "Popen", side_effect=create_process):
            urls = [f"https://a/{index}" for index in range(7)]
            window.add_panel.add_text("\n".join(urls))
            items = controller.downloads.get_items()
            window._download()
            # Nothing was done by the click, only the state has changed
            self.assertEqual({item.state for item in items}, {DownloadState.QUEUED})
            controller.move_before([items[6].object_id], items[3].object_id)
            self.wait(lambda: not controller.is_running)

        self.assertNotIn(threading.main_thread(), threads)
        self.assertEqual({item.state for item in items}, {DownloadState.COMPLETED})
        commands = [json.loads(line) for line in self.log.read_text().splitlines()]
        previews = [args for args in commands if "--dump-single-json" in args]
        option = "--load-info-json"
        downloads = [
            args[args.index(option) + 1] for args in commands if option in args
        ]
        self.assertEqual(sorted(args[-1] for args in previews), urls)
        self.assertEqual(len(downloads), 7)
        # The other one checks if the CLI Backend supports the JavaScript runtime
        helps = [args for args in commands if "--help" in args]
        self.assertLessEqual(len(helps), 1)
        self.assertEqual(len(commands) - len(helps), 14)
        self.assertEqual(
            downloads,
            [str(item.preview.info.path) for item in controller.downloads.get_items()],
        )

    def test_flow(self):
        window = self.create()
        log = self.log
        controller: QueueController = window.controller
        window.add_panel.add_text("https://a/1 https://a/bad\nhttps://a/2")
        controller.emit(RequirementsChecked(True, FFMPEG, NODE))
        items = controller.downloads.get_items()
        done = (PreviewState.LOADED, PreviewState.UNAVAILABLE)
        self.wait(lambda: all(i.preview_state in done for i in items))
        first, bad, last = items
        self.assertEqual([first.preview.title, last.preview.title], ["T1", "T2"])
        self.assertIsNone(bad.preview)

        controller.move_before([last.object_id], first.object_id)
        log.unlink()
        window._download()
        self.wait(lambda: not controller.is_running)

        self.assertEqual(
            [item.state for item in (first, bad, last)],
            [DownloadState.COMPLETED, DownloadState.FAILED, DownloadState.COMPLETED],
        )
        # One process for each item and without looking for the videos again
        lines = log.read_text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn(last.preview.info.path.name, lines[0])
        self.assertIn(first.preview.info.path.name, lines[1])
        self.assertIn("https://a/bad", lines[2])
        for item in (first, last):
            row = window.queue_panel.rows[item.object_id]
            self.assertEqual(row.title.GetLabelText(), item.preview.title)
            self.assertIn("Completed", row.status.GetLabelText())

        files = first.preview.info.path.parent
        self.assertTrue(files.is_dir())
        controller.close()
        self.assertFalse(files.exists())


if __name__ == "__main__":
    unittest.main()
