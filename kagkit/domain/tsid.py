"""The id of a row (a TSID): 64 bits, unique in one knowledge base, given once and never changed.

42 bits hold the milliseconds since 2020, 22 bits tell apart what was made in the same one. The first bit stays 0, because
an INTEGER of SQLite has a sign: that lasts until 2089. As text an id has 13 letters of Crockford's base 32 (no I, L, O, U):
programs that read numbers as fractions lose digits of one this long. Numbers and texts have the same order.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

TAIL_BITS = 22
TAILS = 1 << TAIL_BITS
LARGEST = (1 << 63) - 1
_START = datetime(2020, 1, 1, tzinfo=timezone.utc)
_MILLISECOND = timedelta(milliseconds=1)
_LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_TEXT = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{12}")
_LOOKS_LIKE = str.maketrans("OIL", "011")
_FOR_INT = str.maketrans(_LETTERS, "0123456789abcdefghijklmnopqrstuv")  # the digits that int() knows


def made(when: datetime, tail: int) -> int:
    value = ((when - _START) // _MILLISECOND << TAIL_BITS) + tail
    if not 0 <= tail < TAILS or not 0 <= value <= LARGEST:
        raise ValueError(f"no id can be made of {when.isoformat()} and {tail}: the time lies outside 2020 to 2089, or the tail outside its {TAIL_BITS} bits")
    return value


# No id was given before this moment. Never change it: every computer that moves an older knowledge base has to give the same ids.
FIRST = made(datetime(2026, 12, 1, tzinfo=timezone.utc), 0)


def of_older_row(table: str, key: Sequence[str | int]) -> int:
    """The id of a row that was stored before rows had one: the same on every computer and branch, and below all new ones.

    It says nothing about a time. Two of 25,000 rows meet with a chance of 1 in 3,000 million; whoever stores them has to look."""
    told = json.dumps([table, list(key)], ensure_ascii=True, separators=(",", ":"))
    return int.from_bytes(hashlib.sha256(told.encode()).digest(), "big") % FIRST


def time_of(value: int) -> datetime | None:
    """When the id was made; None for the one of an older row."""
    return None if value < FIRST else _START + (value >> TAIL_BITS) * _MILLISECOND


def to_text(value: int) -> str:
    if not 0 <= value <= LARGEST:
        raise ValueError(f"{value} is no id")
    return "".join(_LETTERS[value >> shift & 31] for shift in range(60, -1, -5))


def from_text(text: str) -> int:
    """Small letters are read too, and O, I and L as the digits they look like."""
    plain = text.upper().translate(_LOOKS_LIKE)
    if len(text) != 13 or not _TEXT.fullmatch(plain):
        raise ValueError(f"{text!r} is no id: it has 13 letters and digits, begins with 0 to 7, and has no U")
    return int(plain.translate(_FOR_INT), 32)
