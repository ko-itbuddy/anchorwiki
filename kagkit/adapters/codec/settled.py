"""What is read of a wiki without its lock. A write puts its files in place one after another, so a file can be missing for a moment,
and a table that is divided anew is there twice until the old files are gone. Everyone who reads so asks here whether that counts."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Generic, NamedTuple, TypeVar

Seen = TypeVar("Seen")
Found = TypeVar("Found")
_SURE = 3  # looks that find the same fault in the same files: Windows refuses for a moment a file that is just being deleted


class Moment(NamedTuple, Generic[Seen]):
    waits: bool  # a committed write is not in place yet
    files: Seen  # anything that is equal only while the same files are there


class Unsettled(Exception):
    """In no look were the files those of one moment. `waits`: a committed write waited in the last one."""

    def __init__(self, waits: bool) -> None:
        super().__init__("the files changed in every look")
        self.waits = waits


def settled(
    moment: Callable[[], Moment[Seen]], read: Callable[[Moment[Seen]], Found], passing: tuple[type[Exception], ...], *, looks: int, pause: float,
) -> Found:
    """What `read` gives, when the moment is the same before and after it. `passing`: what `moment` and `read` raise where something is missing
    or there twice. It is raised only when it stays while no committed write waits and the files are the same; else this looks again."""
    calm, last = 0, False
    for number in range(looks):
        if number:
            time.sleep(pause)
        before, found = _look(moment, passing), None
        if isinstance(before, Moment):
            now = before
            found = _look(lambda: (read(now),), passing)
        after = _look(moment, passing)
        last = isinstance(after, Moment) and after.waits
        if isinstance(found, tuple) and after == before:
            return found[0]
        fault = before if isinstance(before, Exception) else found if isinstance(found, Exception) else None
        still = isinstance(after, Exception) if isinstance(before, Exception) else after == before and not last
        calm = calm + 1 if fault and still else 0
        if fault and calm == _SURE:
            raise fault
    raise Unsettled(last)


def _look(act: Callable[[], Found], passing: tuple[type[Exception], ...]) -> Found | Exception:
    try:
        return act()
    except passing as exc:
        return exc
