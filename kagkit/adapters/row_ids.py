"""Gives new ids to the rows of one knowledge base."""

from __future__ import annotations

import os
from collections.abc import Callable, Container

from kagkit.domain import tsid
from kagkit.ports.protocols import Clock


class RowIds:
    """For one writer at a time: a write holds the lock of its knowledge base.

    `taken` are the ids that the knowledge base has. They are left out, and never counted on from: two computers that went on
    from the same one would both give the next.
    """

    def __init__(self, clock: Clock, taken: Container[int] = (), chance: Callable[[int], bytes] = os.urandom) -> None:
        self._clock, self._taken, self._chance = clock, taken, chance
        self._last = -1

    def next(self) -> int:
        fresh = tsid.made(self._clock.now(), int.from_bytes(self._chance(4), "big") % tsid.TAILS)
        # In a millisecond that has given one already, or after a clock went back, the next number: a new draw would soon meet an old one.
        value = fresh if fresh >> tsid.TAIL_BITS > self._last >> tsid.TAIL_BITS else self._last + 1
        while value in self._taken:
            value += 1
        if not tsid.FIRST <= value <= tsid.LARGEST:
            raise ValueError("no id can be given: the clock of this computer is wrong")
        self._last = value
        return value
