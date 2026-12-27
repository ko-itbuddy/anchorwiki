"""What checking the view has found, read for the rows in hand and never as a whole."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from typing import Any, NoReturn, Protocol


class KeepsFindings(Protocol):
    def write_findings(self, found: Iterable[tuple[str, str, Any]]) -> None: ...
    def findings(self, kind: str, keys: Collection[str] | None = None) -> dict[str, Any]: ...


def _no_walk() -> NoReturn:
    raise TypeError("a question reads the findings of its own rows; ask for keys, or call every()")


class Found(Mapping[str, Any]):
    """The findings of one kind by key, each read when it is asked for the first time."""

    def __init__(self, store: KeepsFindings, kind: str) -> None:
        self._store, self._kind = store, kind
        self._read: dict[str, Any] = {}
        self._asked: set[str] = set()
        self._all = False

    def read(self, keys: Iterable[str]) -> None:
        """Reads many at once, before they are asked for one by one."""
        if new := set(keys) - self._asked:
            if not self._all:
                self._read |= self._store.findings(self._kind, new)
            self._asked |= new

    def every(self) -> dict[str, Any]:
        """All of this kind, for a question that is itself about all of them."""
        if not self._all:
            self._read, self._all = self._store.findings(self._kind), True
        return dict(self._read)

    def __getitem__(self, key: str) -> Any:
        self.read((key,))
        return self._read[key]

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        self.read((key,))
        return key in self._read

    def __iter__(self) -> Iterator[str]:
        _no_walk()

    def __len__(self) -> int:
        _no_walk()

    def __bool__(self) -> bool:
        _no_walk()


class Made(Mapping[Any, Any]):
    """A mapping whose values are worked out when asked for: `make(key)`, None = there is none.

    `ahead(keys)` reads at once what `make` needs for them."""

    def __init__(self, make: Callable[[Any], Any], ahead: Callable[[list[Any]], None] | None = None) -> None:
        self._make, self._ahead = make, ahead
        self._known: dict[Any, Any] = {}

    def read(self, keys: Iterable[Any]) -> None:
        """Reads for many at once, before they are asked for one by one."""
        if self._ahead and (new := [key for key in keys if key not in self._known]):
            self._ahead(new)

    def __getitem__(self, key: Any) -> Any:
        if key not in self._known:
            self._known[key] = self._make(key)
        if self._known[key] is None:
            raise KeyError(key)
        return self._known[key]

    def __iter__(self) -> Iterator[Any]:
        _no_walk()

    def __len__(self) -> int:
        _no_walk()

    def __bool__(self) -> bool:
        _no_walk()


def read_ahead(of: object, keys: Iterable[Any]) -> None:
    """Reads these at once where `of` can be told to; a plain set or dict holds them all."""
    if read := getattr(of, "read", None):
        read(keys)
