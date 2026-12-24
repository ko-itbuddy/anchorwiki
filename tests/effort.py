"""What a test says about speed without a clock: how much work grows with its input, and that it comes to an end."""

from __future__ import annotations

import contextlib
import faulthandler
import signal
import sys
import unittest
from collections.abc import Callable, Iterator

HUNG_AFTER = 120  # seconds; only what hangs comes here, a sound run needs a small part of it on any machine


def steps(work: Callable[[], object]) -> int:
    """How many lines of Python `work` runs: the same on every machine. It sees no work inside of `re` or `str`."""
    count = 0

    def trace(frame, event, arg):
        nonlocal count
        count += event == "line"
        return trace

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        work()
    finally:
        sys.settrace(before)
    return count


def grows_with_the_size_only(test: unittest.TestCase, work: Callable[[int], object], small: int) -> None:
    """Ten times the input takes about ten times the steps; what takes the square of it takes a hundred times."""
    with must_end(f"{test.id()} on an input of {10 * small}"):
        work(small)  # what is made at the first use is not counted
        first, second = steps(lambda: work(small)), steps(lambda: work(10 * small))
    test.assertLess(second, 15 * first + 1000, f"{first} steps for {small}, {second} for {10 * small}")


@contextlib.contextmanager
def must_end(what: str, seconds: int = HUNG_AFTER, by_signal: bool = True) -> Iterator[None]:
    """For an input so large that the fault hangs for hours: ends it and says that it hung. `re` lets a signal
    through; where there is none (Windows), or the work needs the signal itself, the whole run is ended."""
    def hung(*_) -> None:
        raise AssertionError(f"hung: {what} did not end within {seconds} s")

    if not by_signal or not hasattr(signal, "SIGALRM"):
        print(f"watched, ends the run if it hangs: {what}", file=sys.__stderr__, flush=True)
        faulthandler.dump_traceback_later(seconds, exit=True, file=sys.__stderr__)
        try:
            yield
        finally:
            faulthandler.cancel_dump_traceback_later()
        return
    before = signal.signal(signal.SIGALRM, hung)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
