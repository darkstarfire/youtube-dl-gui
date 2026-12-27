"""Python module to download videos.

This module contains the actual downloaders responsible
for downloading the video files.

"""

from __future__ import annotations

import contextlib
import os
import re
import signal
import subprocess
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from time import sleep
from typing import IO, Callable

from .adapters import BackendAdapter, get_adapter
from .models import DownloadResult, DownloadState, DownloadUpdate
from .utils import (
    IS_WINDOWS,
    LOW_PRIORITY_FLAG,
    Message,
    _,
    get_encoding,
    lower_priority,
)

# Tags printed by the CLI Backends while they work on an already downloaded file.
# youtube-dl uses the tool name, yt-dlp uses the name of the post processor.
POST_PROCESSOR_TAGS = frozenset(
    (
        # youtube-dl
        "[ffmpeg]",
        "[avconv]",
        "[atomicparsley]",
        "[metadata]",
        "[exec]",
        # yt-dlp
        "[Concat]",
        "[CopyStream]",
        "[EmbedSubtitle]",
        "[EmbedThumbnail]",
        "[Exec]",
        "[ExtractAudio]",
        "[FixupDuplicateMoov]",
        "[FixupDuration]",
        "[FixupM3u8]",
        "[FixupM4a]",
        "[FixupStretched]",
        "[FixupTimestamp]",
        "[Merger]",
        "[Metadata]",
        "[ModifyChapters]",
        "[MoveFiles]",
        "[SplitChapters]",
        "[VideoConvertor]",
        "[VideoRemuxer]",
        "[XAttrMetadata]",
    )
)

PLAYLIST_ITEM_RE = re.compile(
    r"^\[download\]\s+Downloading\s+(?:video|item)\s+#?(\d+)\s+of\s+(\d+)"
)
ALREADY_DOWNLOADED_RE = re.compile(
    r"^\[download\]\s+(.+) has already been downloaded(?: and merged)?$"
)
# Lines which announce the file that replaces the downloaded one(s)
OUTPUT_FILE_RES = (
    re.compile(r'^\[(?:ffmpeg|avconv|Merger)\]\s+Merging formats into "(.+)"$'),
    re.compile(r"^\[(?:ffmpeg|avconv|ExtractAudio)\]\s+Destination: (.+)$"),
    re.compile(
        r"^\[(?:ffmpeg|avconv|VideoConvertor|VideoRemuxer)\]\s+"
        r"\S+ video from .+? to .+?[,;] Destination: (.+)$"
    ),
)
# "ERROR: message" or "yt-dlp: error: message" (wrong command line options)
ERROR_LINE_RE = re.compile(r"^(?:ERROR:|\S+: error:)\s*(.+)$")
WARNING_LINE_RE = re.compile(r"^WARNING:\s*(.+)$")


# noinspection PyUnresolvedReferences
class PipeReader(Thread):
    """Helper class to avoid deadlocks when reading from subprocess pipes.

    This class uses python threads and queues in order to read from subprocess
    pipes in an asynchronous way.

    Attributes:
        WAIT_TIME (float): Time in seconds to sleep.

    Args:
        queue (Queue): Python queue to store the output of the subprocess.

    Warnings:
        All the operations are based on 'str' types.

    """

    WAIT_TIME = 0.1

    def __init__(self, queue: Queue):
        super().__init__()
        self._filedescriptor: IO[str] | None = None
        self._running: bool = True
        self._queue: Queue[str] = queue
        self._finished = Event()
        self._finished.set()
        self.start()

    def run(self) -> None:
        # Flag to ignore specific lines
        ignore_line: bool = False

        while self._running:
            filedescriptor = self._filedescriptor

            if filedescriptor is not None:
                # Blocks until the process closes its side of the pipe
                pipedata: str = filedescriptor.read()
                filedescriptor.close()

                for line in pipedata.splitlines():
                    # Ignore ffmpeg stderr
                    if "ffmpeg version" in line:
                        ignore_line = True
                    elif line.startswith(("ERROR:", "WARNING:")):
                        ignore_line = False
                    if not ignore_line and line:
                        self._queue.put_nowait(line)

                ignore_line = False
                self._filedescriptor = None
                self._finished.set()

            sleep(self.WAIT_TIME)

    def attach_filedescriptor(self, filedesc: IO[str] | None = None) -> None:
        """Attach a filedescriptor to the PipeReader.

        The PipeReader closes the filedescriptor after reading it.
        """
        if filedesc is not None:
            self._finished.clear()

        self._filedescriptor = filedesc

    def wait_until_read(self, timeout: float | None = None) -> bool:
        """Wait until all the data of the attached filedescriptor is queued.

        Returns:
            False if the timeout expired else True.

        """
        return self._finished.wait(timeout)

    def join(self, timeout=None) -> None:
        self._running = False
        super().join(timeout)


def kill_process(proc: subprocess.Popen) -> None:
    """Kill the process and its children (e.g. ffmpeg)."""
    if IS_WINDOWS:
        # os.killpg is not available on Windows. Popen.kill is not enough,
        # the standalone binaries run the real process as a child
        # See: https://bugs.python.org/issue5115
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=10,
            )

        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill()
    else:
        # macOS raises PermissionError if the process has just finished
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)  # type: ignore


class YoutubeDLDownloader:
    """Python class for downloading videos using youtube-dl & subprocess.

    Attributes:
        OK, ERROR, STOPPED, ALREADY, FILESIZE_ABORT, WARNING (int): Integers
            that describe the return code from the download() method. The
            larger the number the higher is the hierarchy of the code.
            Codes with smaller hierachy cannot overwrite codes with higher
            hierarchy.

    Args:
        youtubedl_path (str): Absolute path to youtube-dl binary.

        data_hook (Callable): Optional callback function to retrieve download
            process data.

        log_data (Callable): Optional callback function to write data to
            the log file.

        adapter (BackendAdapter): Optional adapter, by default it depends
            on the name of the binary.

    Warnings:
        The caller is responsible for calling the close() method after he has
        finished with the object in order for the object to be able to properly
        close down itself.

    Example:
        How to use YoutubeDLDownloader from a python script.

            from downloaders import YoutubeDLDownloader

            def data_hook(data):
                print(data)

            downloader = YoutubeDLDownloader('/usr/bin/youtube-dl', data_hook)

            downloader.download(<URL STRING>, ['-f', 'flv'])

    """

    OK = 0
    WARNING = 1
    ERROR = 2
    FILESIZE_ABORT = 3
    ALREADY = 4
    STOPPED = 5

    # Exit code used by the CLI Backends when a limit set by the user
    # (e.g. --max-downloads) ends the process. It is not a failure.
    LIMIT_REACHED_EXIT_CODE = 101

    # Max time in seconds to wait for the remaining stderr of a finished process
    STDERR_TIMEOUT = 5

    def __init__(
        self,
        youtubedl_path: str,
        data_hook: Callable[[DownloadUpdate], None] | None = None,
        log_data: Callable[[str], None] | None = None,
        adapter: BackendAdapter | None = None,
    ):
        self.youtubedl_path: str = youtubedl_path
        self.data_hook = data_hook
        self.log_data = log_data
        self.adapter: BackendAdapter = adapter or get_adapter(youtubedl_path)

        self._return_code: int = self.OK
        self._proc: subprocess.Popen | None = None
        self._stopped: bool = False
        self._error_message: str = ""

        self._stderr_queue: Queue = Queue()
        self._stderr_reader = PipeReader(self._stderr_queue)

    def download(self, url: str, options: list[str] | None = None) -> int:
        """Download url using given options.

        Args:
            url (str): URL string to download.
            options (list): Python list that contains youtube-dl options.

        Returns:
            An integer that shows the status of the download process.
            There are 6 different return codes.

            OK (0): The download process completed successfully.
            WARNING (1): A warning occured during the download process.
            ERROR (2): An error occured during the download process.
            FILESIZE_ABORT (3): The corresponding url video file was larger or
                smaller from the given filesize limit.
            ALREADY (4): The given url is already downloaded.
            STOPPED (5): The download process was stopped by the user.

        """
        self._return_code = self.OK
        self._error_message = ""

        if self._stopped:
            self._set_returncode(self.STOPPED)
        else:
            self._create_process(self._get_cmd(url, options))

        if self._stopped:
            # stop() was called before the process existed
            self.stop()

        if self._proc is not None:
            self._stderr_reader.attach_filedescriptor(self._proc.stderr)

            try:
                self._read_stdout(self._proc)
            except Exception:
                self._discard_process(self._proc)
                raise

            self._proc.wait()
            self._stderr_reader.wait_until_read(self.STDERR_TIMEOUT)

        # We don't need to read stderr in real time
        self._process_stderr()

        if self._proc is not None and self._return_code != self.STOPPED:
            self._check_exit_code(self._proc.returncode)

        self._last_data_hook()
        self._proc = None
        self._stopped = False

        return self._return_code

    def reset_stop(self) -> None:
        """Forget a stop() called when there were no downloads."""
        self._stopped = False

    def _read_stdout(self, proc: subprocess.Popen) -> None:
        """Extract the data from the process stdout until the process closes it."""
        assert proc.stdin is not None
        assert proc.stdout is not None

        with proc.stdin, proc.stdout:
            for line in iter(proc.stdout.readline, ""):
                if self._stopped:
                    break

                stdout = line.rstrip()

                if stdout:
                    update = self.adapter.parse(stdout)
                    self._check_result(update)
                    self._hook_data(update)

    def _discard_process(self, proc: subprocess.Popen) -> None:
        """Kill a process that nobody is going to read."""
        kill_process(proc)
        proc.wait()
        # The next download must not have the errors of this one
        self._stderr_reader.wait_until_read(self.STDERR_TIMEOUT)
        self._process_stderr()
        self._proc = None

    def _process_stderr(self) -> None:
        """Log the stderr and keep the message that describes the problem."""
        error = warning = ""

        while not self._stderr_queue.empty():
            stderr = str(self._stderr_queue.get_nowait()).rstrip()

            self._log(stderr)

            if self._is_warning(stderr):
                self._set_returncode(self.WARNING)

            # The first error is the one that caused the rest
            error_line = ERROR_LINE_RE.match(stderr)
            warning_line = WARNING_LINE_RE.match(stderr)

            if error_line and not error:
                error = error_line[1]
            elif warning_line and not warning:
                warning = warning_line[1]

        self._error_message = self._error_message or error or warning

    def _check_exit_code(self, exit_code: int) -> None:
        """Set the return code to ERROR if the process has failed.

        Note:
            On POSIX the exit code is negative when a signal ended the process.

        """
        if exit_code in (0, self.LIMIT_REACHED_EXIT_CODE):
            return

        message = Message(_("Child process exited with non-zero code: {0}"), exit_code)
        self._log(message)
        self._error_message = self._error_message or message

        if self._return_code == self.ALREADY:
            # Do not hide the failure behind a successful return code
            self._return_code = self.ERROR
        else:
            self._set_returncode(self.ERROR)

    def stop(self) -> None:
        """Stop the download process and set return code to STOPPED.

        If the process does not exist yet it won't be created.
        """
        # Set the state before killing the process, download() is
        # running on another thread and reads it when the process ends
        self._stopped = True

        # download() can finish at any moment
        proc = self._proc

        if proc is None or proc.poll() is not None:
            return

        self._set_returncode(self.STOPPED)

        # NOTE Do not close the pipes here. close() blocks while another
        # thread is reading from the pipe i.e. until the process ends
        kill_process(proc)

    def close(self) -> None:
        """Destructor like function for the object."""
        self._stderr_reader.join()

    def _set_returncode(self, code) -> None:
        """Set self._return_code only if the hierarchy of the given code is
        higher than the current self._return_code."""
        if code >= self._return_code:
            self._return_code = code

    @staticmethod
    def _is_warning(stderr: str) -> bool:
        warning_error = stderr.split(":")[0]
        warning_error = warning_error.strip()
        return warning_error in ["WARNING", "ERROR"]

    def _last_data_hook(self) -> None:
        """Report the final state based on the return code."""
        state, result = {
            self.OK: (DownloadState.COMPLETED, DownloadResult.NONE),
            self.WARNING: (DownloadState.COMPLETED, DownloadResult.WARNING),
            self.ERROR: (DownloadState.FAILED, DownloadResult.NONE),
            self.FILESIZE_ABORT: (DownloadState.FAILED, DownloadResult.FILESIZE_ABORT),
            self.ALREADY: (DownloadState.COMPLETED, DownloadResult.ALREADY_DOWNLOADED),
            self.STOPPED: (DownloadState.CANCELLED, DownloadResult.NONE),
        }[self._return_code]
        has_message = self._return_code in (self.ERROR, self.WARNING)

        self._hook_data(
            DownloadUpdate(
                state=state,
                result=result,
                error_message=self._error_message if has_message else "",
            )
        )

    def _check_result(self, update: DownloadUpdate) -> None:
        """Remember the results that are only reported in the stdout."""
        if update.result is DownloadResult.ALREADY_DOWNLOADED:
            self._set_returncode(self.ALREADY)
        elif update.result is DownloadResult.FILESIZE_ABORT:
            self._set_returncode(self.FILESIZE_ABORT)

    def _log(self, data: str) -> None:
        """Log data using the callback function."""
        if self.log_data is not None:
            self.log_data(data)

    def _hook_data(self, data: DownloadUpdate) -> None:
        """Pass data back to the caller."""
        if self.data_hook is not None:
            self.data_hook(data)

    def _get_cmd(self, url: str, options: list[str] | None = None) -> list[str]:
        """Build the subprocess command.

        Args:
            url (str): URL string to download.
            options (list): Python list that contains youtube-dl options.

        Returns:
            Python list that contains the command to execute.

        """
        cmd_list: list[str] = [self.youtubedl_path]

        if options:
            cmd_list.extend(options)

        cmd_list.extend(self.adapter.get_options())

        # The url can be in the options, see preview.get_info_options()
        if url:
            cmd_list.append(url)

        return cmd_list

    def _create_process(self, cmd: list[str]) -> None:
        """Create new subprocess.

        Args:
            cmd (list): Python list that contains the command to execute.

        """
        info = None
        # Forget the previous process, the new one may fail to start
        self._proc = None

        kwargs = dict(
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            universal_newlines=True,
            encoding=get_encoding(),
            # Never lose a line because of a character we can't decode
            errors="replace",
            creationflags=0,
        )

        if IS_WINDOWS:
            # Hide subprocess window
            info = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
            info.dwFlags |= subprocess.STARTF_USESHOWWINDOW  # type: ignore[attr-defined]
            info.wShowWindow = subprocess.SW_HIDE  # type: ignore[attr-defined]

            kwargs["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
                | LOW_PRIORITY_FLAG
            )
        else:
            kwargs["start_new_session"] = True

        try:
            self._proc = subprocess.Popen(cmd, startupinfo=info, **kwargs)  # type: ignore
        except (ValueError, OSError) as error:
            # The arguments can have passwords
            self._log(f"Failed to start process: {cmd[0]}")
            self._log(str(error))
            self._error_message = Message(_("Failed to start CLI Backend: {0}"), error)
            self._set_returncode(self.ERROR)
        else:
            lower_priority(self._proc.pid)


def extract_filename(input_data: str) -> tuple[str, str, str]:
    """Extract the component of the filename

    Args:
        input_data (str): Filename with extension

    Returns:
        Python tuple with path, filename and extension

    """
    _filename = Path(input_data.strip('"'))
    path: str = str(_filename.parent) if str(_filename.parent) != "." else ""
    filename: str = _filename.stem
    extension: str = _filename.suffix

    return path, filename, extension


def extract_data(stdout: str) -> dict[str, str]:
    """Extract data from youtube-dl stdout.

    Args:
        stdout (str): String that contains the youtube-dl stdout.

    Returns:
        Python dictionary. The returned dictionary can be empty if there are
        no data to extract else it may contain one or more of the
        following keys:

        'status'         : Contains the status of the download process.
        'path'           : Destination path.
        'extension'      : The file extension.
        'filename'       : The filename without the extension.
        'percent'        : The percentage of the video being downloaded.
        'eta'            : Estimated time for the completion of the download process.
        'speed'          : Download speed.
        'filesize'       : The size of the video file being downloaded.
        'playlist_index' : The playlist index of the current video file being downloaded.
        'playlist_size'  : The number of videos in the playlist.

    """
    # REFACTOR
    # noinspection PyShadowingNames

    data_dictionary: dict[str, str] = {}

    if not stdout:
        return data_dictionary

    # We want to keep the spaces in order to extract filenames with
    # multiple whitespaces correctly.
    # Fix output of yt-dlp compatible with youtube-dl
    stdout_list: list[str] = re.sub(r"~\s+", "~", stdout, count=1).split()

    stdout_list[0] = stdout_list[0].lstrip("\r")

    if stdout_list[0] == "[download]":
        data_dictionary["status"] = "Downloading"

        if len(stdout_list) == 1:
            return data_dictionary

        # Get path, filename & extension
        if stdout_list[1] == "Destination:":
            path, filename, extension = extract_filename(
                stdout.split("Destination:", 1)[1].strip()
            )

            data_dictionary["path"] = path
            data_dictionary["filename"] = filename
            data_dictionary["extension"] = extension

        # Get progress info
        if "%" in stdout_list[1]:
            if "of" not in stdout_list[2:3] or len(stdout_list) < 4:
                # The CLI Backend does not know the filesize
                data_dictionary["percent"] = stdout_list[1]
            elif stdout_list[1] == "100%":
                data_dictionary["speed"] = ""
                data_dictionary["eta"] = ""
                data_dictionary["percent"] = "100%"
                data_dictionary["filesize"] = stdout_list[3]
            else:
                data_dictionary["percent"] = stdout_list[1]
                data_dictionary["filesize"] = stdout_list[3]

                if len(stdout_list) > 7:
                    data_dictionary["speed"] = stdout_list[5]
                    data_dictionary["eta"] = stdout_list[7]

        # Get playlist info
        playlist_item = PLAYLIST_ITEM_RE.match(stdout)
        if playlist_item:
            data_dictionary["playlist_index"] = playlist_item[1]
            data_dictionary["playlist_size"] = playlist_item[2]

        # Get file already downloaded status
        already_downloaded = ALREADY_DOWNLOADED_RE.match(stdout)
        if already_downloaded:
            data_dictionary["status"] = "Already Downloaded"
            data_dictionary["percent"] = "100%"
            path, filename, extension = extract_filename(already_downloaded[1])

            data_dictionary["path"] = path
            data_dictionary["filename"] = filename
            data_dictionary["extension"] = extension

        # Get filesize abort status
        if stdout_list[-1] == "Aborting.":
            data_dictionary["status"] = "Filesize Abort"

    elif stdout_list[0] == "[hlsnative]":
        # native hls extractor
        # see: https://github.com/rg3/youtube-dl/blob/master/youtube_dl/downloader/hls.py#L54
        data_dictionary["status"] = "Downloading"

        if len(stdout_list) == 7:
            # Other messages can have the same number of words
            with contextlib.suppress(ValueError, ZeroDivisionError):
                segment_no = float(stdout_list[6])
                current_segment = float(stdout_list[4])

                # Get the percentage
                percent = f"{current_segment / segment_no * 100:.1f}%"
                data_dictionary["percent"] = percent

    elif stdout_list[0] in POST_PROCESSOR_TAGS:
        data_dictionary["status"] = "Post Processing"

        # Get the final file, the downloaded one(s) may be deleted afterwards
        for output_file_re in OUTPUT_FILE_RES:
            output_file = output_file_re.match(stdout)

            if output_file:
                path, filename, extension = extract_filename(output_file[1])

                data_dictionary["path"] = path
                data_dictionary["filename"] = filename
                data_dictionary["extension"] = extension
                break

    elif stdout_list[0][0] == "[" and stdout_list[0] != "[debug]":
        data_dictionary["status"] = "Pre Processing"

    return data_dictionary
