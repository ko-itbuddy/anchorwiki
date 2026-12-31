"""Gives new ids to the rows of one knowledge base."""

from __future__ import annotations

import os
from collections.abc import Callable, Container, Sequence

from gungye_wiki.domain import tsid
from gungye_wiki.ports.protocols import Clock


class RowIds:
    """For one writer at a time: a write holds the lock of its knowledge base.

    `taken` are the ids that the knowledge base has. They are left out, and `new` never counts on from them: two computers that
    went on from the same one would both give the next.
    """

    def __init__(self, clock: Clock, taken: Container[int] = (), chance: Callable[[int], bytes] = os.urandom) -> None:
        self._clock, self._taken, self._chance = clock, taken, chance
        self._last = -1
        self._given: set[int] = set()

    def new(self) -> int:
        fresh = tsid.made(self._clock.now(), int.from_bytes(self._chance(4), "big") % tsid.TAILS)
        # In a millisecond that has given one already, or after a clock went back, the next number: a new draw would soon meet an old one.
        value = fresh if fresh >> tsid.TAIL_BITS > self._last >> tsid.TAIL_BITS else self._last + 1
        while value in self._taken:
            value += 1
        if not tsid.FIRST <= value <= tsid.LARGEST:
            raise ValueError("no id can be given: the clock of this computer is wrong")
        self._last = value
        return value

    def from_key(self, table: str, key: Sequence[str | int]) -> int:
        """Only for a row that has no id yet: called again with the same key, it gives another one."""
        turn = 0
        while (value := tsid.from_key(table, key, turn)) in self._taken or value in self._given:
            turn += 1
        self._given.add(value)
        return value
