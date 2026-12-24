"""The ids of rows, in the published form UUIDv7 (RFC 9562): the time in milliseconds first, then 74 other bits.

`uuid.uuid7` came with Python 3.14 and takes no clock from outside, so the bits are put together here, in the same order as there:
48 of time, 42 of a counter, 32 of chance.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone
from uuid import UUID

from kagkit.ports.protocols import Clock

_START = datetime(1970, 1, 1, tzinfo=timezone.utc)
_FREE_BITS = 74
_TAIL_BITS = 32


def _id_of(milliseconds: int, free: int) -> UUID:
    """`free` are the 74 bits beside the time, the version and the variant."""
    if not 0 <= milliseconds < 1 << 48:
        raise ValueError(f"no id can be made of the time {milliseconds}: it lies before 1970 or after the year 10889")
    return UUID(int=milliseconds << 80 | 7 << 76 | free >> 62 << 64 | 0b10 << 62 | free & (1 << 62) - 1)


def _milliseconds(when: datetime) -> int:
    return (when - _START) // timedelta(milliseconds=1)


class RowIds:
    """For one writer at a time: a write holds the lock of its knowledge base."""

    def __init__(self, clock: Clock, chance: Callable[[int], bytes] = os.urandom) -> None:
        self._clock, self._chance = clock, chance
        self._time, self._counter = -1, 0

    def next(self) -> str:
        now = _milliseconds(self._clock.now())
        if now > self._time:
            self._time, self._counter = now, self._drawn(41)  # half of the numbers stay free to count up
        else:  # the same millisecond, or a clock that went back
            self._counter += 1
            if self._counter >> _FREE_BITS - _TAIL_BITS:
                self._time, self._counter = self._time + 1, self._drawn(41)
        return str(_id_of(self._time, self._counter << _TAIL_BITS | self._drawn(_TAIL_BITS)))

    def _drawn(self, bits: int) -> int:
        return int.from_bytes(self._chance(8), "big") >> 64 - bits


def id_of_older_row(wiki: str, table: str, key: Sequence[str | int], created_at: datetime) -> str:
    """The id of a row that was stored before rows had one: the same on every computer, another in every wiki.

    `wiki` is the lasting identity of the knowledge base, `key` the values of the natural key."""
    told = json.dumps([wiki, table, list(key)], ensure_ascii=True, separators=(",", ":"))
    digest = int.from_bytes(hashlib.sha256(told.encode()).digest(), "big")
    return str(_id_of(_milliseconds(created_at), digest >> 256 - _FREE_BITS))


def as_id(text: str) -> str:
    """This id as it is stored. ValueError when it is none."""
    try:
        found = UUID(text)
    except ValueError:
        found = None
    if found is None or found.version != 7 or str(found) != text.lower():
        raise ValueError(f"{text!r} is no id of a row")
    return str(found)
