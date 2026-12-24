"""One item can stand for several definitions: methods of one class that differ in their parameters.

The item has the place of the first one, and the calls of all of them end there. Until they are
told apart, an answer says so. It is never stored: rows, their reviews and the dumps stay as they are.
"""

from __future__ import annotations

from collections.abc import Collection

_SHOWN = 10
SEVERAL = "several_definitions"  # the key of the sentence at a row or relation of an answer


def describe_definitions(lines: Collection[int]) -> str:
    """Where every definition of a name starts; "" when there is only one."""
    places = sorted(set(lines))
    if len(places) < 2:
        return ""
    left = len(places) - _SHOWN
    where = ", ".join(map(str, places[:_SHOWN])) + (f" and {left} more" if left > 0 else "")
    return f"{len(places)} definitions of this name in this file: lines {where}; callers of all of them are listed together"
