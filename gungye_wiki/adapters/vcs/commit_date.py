"""The date of a commit in the one form that everything after it can read.

Git keeps whatever a tool wrote. Old tools wrote time zones that no clock has, such as +5117.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

_PRINTED = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)([+-])(\d+):(\d+)")
# For a year no calendar here has. A date in the future is shown as unknown.
_NEVER = datetime(9999, 12, 31, tzinfo=timezone.utc).isoformat()


def from_seconds(seconds: int, zone: str) -> str:
    """As `git blame --porcelain` tells it; `zone` is +0900."""
    try:
        offset = timedelta(hours=int(zone[1:-2]), minutes=int(zone[-2:]))
        try:
            place = timezone(-offset if zone[0] == "-" else offset)
        except ValueError:
            place = timezone.utc
        return datetime.fromtimestamp(seconds, place).isoformat()
    except (ValueError, OverflowError, OSError):
        return _NEVER


def from_printed(at: str) -> str:
    """As `%cI` prints it."""
    try:
        datetime.fromisoformat(at)
        return at
    except ValueError:
        pass
    try:
        if (found := _PRINTED.fullmatch(at)) is None:
            return _NEVER
        offset = timedelta(hours=int(found[3]), minutes=int(found[4]))
        there = datetime.fromisoformat(found[1]).replace(tzinfo=timezone.utc)
        return (there + offset if found[2] == "-" else there - offset).isoformat()
    except (ValueError, OverflowError):
        return _NEVER
