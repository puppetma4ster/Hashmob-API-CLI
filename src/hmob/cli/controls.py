"""Cooperative keyboard controls for interactive download batches."""

import os
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic, sleep

from hmob.exceptions import DownloadQueueStopped, DownloadSkipped


@dataclass(slots=True)
class DownloadControls:
    read_keys: Callable[[], str] | None = None  # Nonblocking terminal input.
    show_pause: Callable[[bool], None] | None = None  # Update the active progress label.

    def checkpoint(self) -> None:
        """Check queued input and wait here while the user has paused the batch."""
        if self.read_keys is None:
            return
        paused = False
        try:
            while True:
                keys = self.read_keys()
                if "q" in keys:
                    raise DownloadQueueStopped()
                if "s" in keys:
                    raise DownloadSkipped()
                for key in keys:
                    if key in ("p", "r"):
                        paused = key == "p"
                        if self.show_pause is not None:
                            self.show_pause(paused)
                if not paused:
                    return
                sleep(0.1)
        finally:
            if paused and self.show_pause is not None:
                self.show_pause(False)

    def wait(self, seconds: int) -> None:
        """Wait between attempts while still accepting keyboard input."""
        if self.read_keys is None:
            sleep(seconds)
            return
        deadline = monotonic() + seconds
        while True:
            self.checkpoint()
            remaining = deadline - monotonic()
            if remaining <= 0:
                return
            sleep(min(0.1, remaining))


@contextmanager
def download_controls(enabled: bool) -> Iterator[DownloadControls]:
    """Capture individual keys on a terminal and restore its settings on exit."""
    if not enabled or not sys.stdin.isatty():
        yield DownloadControls()
        return
    if os.name == "nt":
        import msvcrt

        def read_windows() -> str:
            keys = []
            while msvcrt.kbhit():
                key = msvcrt.getwch()
                if key in ("\x00", "\xe0"):
                    msvcrt.getwch()
                else:
                    keys.append(key)
            return "".join(keys)

        yield DownloadControls(read_windows)
        return

    import select
    import termios
    import tty

    descriptor = sys.stdin.fileno()
    previous = termios.tcgetattr(descriptor)

    def read_posix() -> str:
        if select.select([descriptor], [], [], 0)[0]:
            return os.read(descriptor, 32).decode("ascii", errors="ignore")
        return ""

    try:
        tty.setcbreak(descriptor)
        yield DownloadControls(read_posix)
    finally:
        termios.tcsetattr(descriptor, termios.TCSANOW, previous)
