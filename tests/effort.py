"""What a test says about speed without a clock: how much work grows with its input."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Callable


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
    work(small)  # what is made at the first use is not counted
    first, second = steps(lambda: work(small)), steps(lambda: work(10 * small))
    test.assertLess(second, 15 * first + 1000, f"{first} steps for {small}, {second} for {10 * small}")
