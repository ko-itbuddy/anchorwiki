"""What every unit of the port `rows` promises, wherever its rows come from: what it may be asked, and which of them may be open at once."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from gungye_wiki.domain.faults import ChangedMeanwhile
from gungye_wiki.domain.model import INT_COLUMNS, JSON_COLUMNS, TABLE_SPECS, normalize_row
from gungye_wiki.ports.rows import FINDABLE, Key, Row

# The knowledge bases that this thread has a `look` or a `change` open on. Other threads hold units of their own.
_OPEN = threading.local()


def _open(kind: str) -> list[Path]:
    return _OPEN.__dict__.setdefault(kind, [])


def checked(table: str, row: Row) -> Row:
    """The row in canonical form. ValueError names a column that is missing, unknown or of a wrong type."""
    new = normalize_row(table, row)
    for column, value in new.items():
        if column not in INT_COLUMNS and column not in JSON_COLUMNS and value is not None and not isinstance(value, str):
            raise ValueError(f"table {table}.{column} must be a text, got {type(value).__name__}")
    return new


def is_changing(dump_dir: str) -> bool:
    """Whether this thread has a `change` of this knowledge base open."""
    return Path(dump_dir).resolve() in _open("changes")


def refuse_other(made_from: str, now: str) -> None:
    if made_from != now:
        raise ChangedMeanwhile("the files of the knowledge base changed while this ran, as a pull or a merge does; its rows were not written, run this again")


class Asked:
    """What a unit refuses to be asked, wherever its rows come from."""

    def __init__(self, only: tuple[str, ...]) -> None:
        if unknown := sorted(set(only) - set(TABLE_SPECS)):
            raise ValueError(f"unknown table: {', '.join(unknown)}")
        self._only = only

    def _named(self, table: str) -> None:
        if table not in TABLE_SPECS or (self._only and table not in self._only):
            raise ValueError(f"table {table!r} is not among those that were asked for")

    def _is_key(self, table: str, key: Key) -> None:
        self._named(table)
        if len(key) != len(TABLE_SPECS[table][1]):
            raise ValueError(f"a key of {table} has {len(TABLE_SPECS[table][1])} parts")

    def _wanted(self, table: str, where: dict[str, Any]) -> dict[str, set[Any]]:
        """Column -> the values that a row may have there."""
        self._named(table)
        if wrong := sorted(set(where) - set(FINDABLE[table])):
            raise ValueError(f"{table} has no index on {', '.join(wrong)}")
        return {c: {v} if isinstance(v, (str, int)) or v is None else set(v) for c, v in where.items()}

    def _whole(self) -> None:
        if self._only:
            raise ValueError("only some tables were asked for")


class Ending:
    """A unit of work takes nothing more once it was kept or left."""

    _over = False

    def end(self) -> None:
        self._over = True

    def _going_on(self) -> None:
        if self._over:
            raise RuntimeError("this unit of work has ended: what it is given now would be lost")


@contextmanager
def looking(dump_dir: str) -> Iterator[None]:
    """No `change` of this knowledge base can begin in the block."""
    looks, base = _open("looks"), Path(dump_dir).resolve()
    looks.append(base)
    try:
        yield
    finally:
        looks.remove(base)


@contextmanager
def changing(codec: Any, dump_dir: str) -> Iterator[None]:
    """The one unit of work of this knowledge base, alone with it."""
    changes, base = _open("changes"), Path(dump_dir).resolve()
    if base in changes:
        raise RuntimeError("a unit of work is open already: hand it on")
    if base in _open("looks"):
        raise RuntimeError("a look at this knowledge base is open: end it before a change")
    with codec.locked(dump_dir):
        changes.append(base)
        try:
            yield
        finally:
            changes.remove(base)
