"""Tells on stderr which file a command is reading when that takes long.

A signal does it where there is one: while a single regular expression runs, no other thread of Python gets a turn.
"""

from __future__ import annotations

import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from gungye_wiki.adapters.system.kind import has_alarm_signal
from gungye_wiki.domain.now_reading import unwatch, watch
from gungye_wiki.domain.told import one_line

AFTER = 10.0  # seconds


class SlowFiles:
    def __init__(self, command: str) -> None:
        self.command, self.name, self.depth, self.begun, self.told = command, "", 0, 0.0, False
        self.by_signal = has_alarm_signal() and threading.current_thread() is threading.main_thread()
        self.timer: threading.Timer | None = None

    def begins(self, name: str) -> None:
        self.depth += 1
        if self.depth > 1:  # a loop over files within the reading of one
            return
        self.name, self.begun, self.told = name, time.monotonic(), False
        if self.by_signal:
            signal.setitimer(signal.ITIMER_REAL, AFTER)
        else:
            self.timer = threading.Timer(AFTER, self.tell)
            self.timer.daemon = True
            self.timer.start()

    def ends(self) -> None:
        self.depth -= 1
        if self.depth:
            return
        self.stop()
        if self.told:
            self.say(f"{self.name} took {time.monotonic() - self.begun:.0f} s")

    def stop(self) -> None:
        if self.by_signal:
            signal.setitimer(signal.ITIMER_REAL, 0)
        elif self.timer:
            self.timer.cancel()

    def tell(self, *_: Any) -> None:
        if self.depth:
            self.told = True
            self.say(f"still reading {self.name}, {time.monotonic() - self.begun:.0f} s so far")

    def say(self, text: str) -> None:
        try:
            print(one_line(f"note {self.command}: {text}"), file=sys.stderr, flush=True)
        except RuntimeError:
            pass  # the signal came in the middle of another line to stderr


@contextmanager
def telling_slow_files(command: str) -> Iterator[None]:
    watcher = SlowFiles(command)
    if not watch(watcher):
        yield
        return
    before = signal.signal(signal.SIGALRM, watcher.tell) if watcher.by_signal else None
    try:
        yield
    finally:
        unwatch()
        watcher.stop()
        if watcher.by_signal:
            signal.signal(signal.SIGALRM, before or signal.SIG_DFL)
