"""Which file is being read now, for whoever wants to tell that it takes long. Without a watcher nothing is noted."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any, Protocol


class Watcher(Protocol):
    def begins(self, name: str) -> None: ...

    def ends(self) -> None: ...


_watchers: list[Watcher] = []


def watch(watcher: Watcher) -> bool:
    """False when somebody watches already: a command that starts another one tells everything itself."""
    if _watchers:
        return False
    _watchers.append(watcher)
    return True


def unwatch() -> None:
    _watchers.clear()


def one_by_one(items: Iterable[Any], source: str = "") -> Iterator[Any]:
    """The same items: file names, or tuples that begin with one. What the loop does with an item is the reading of that file."""
    for item in items:
        if not _watchers:
            yield item
            continue
        name = str(item[0] if isinstance(item, tuple) else item)
        _watchers[0].begins(f"{source}:{name}" if source else name)
        try:
            yield item
        finally:
            if _watchers:
                _watchers[0].ends()
