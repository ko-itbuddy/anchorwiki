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


# Below it stand the ids made from a key, from it on those made from the time. Never change it: every computer and branch has to
# make the same id from the same key.
FIRST = made(datetime(2026, 12, 1, tzinfo=timezone.utc), 0)


def from_key(table: str, key: Sequence[str | int], turn: int = 0) -> int:
    """The first id of a row that a program draws, or that was stored before rows had one: the same on every computer and branch.

    `turn` counts on when another row has this id: one that had the key before and was renamed keeps it for life, and in rare
    cases two keys meet (1 in 3,000 million among 25,000 rows)."""
    told = json.dumps([table, list(key), turn], ensure_ascii=True, separators=(",", ":"))
    return int.from_bytes(hashlib.sha256(told.encode()).digest(), "big") % FIRST


def time_of(value: int) -> datetime | None:
    """When the id was made; None for one that was made from a key."""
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
