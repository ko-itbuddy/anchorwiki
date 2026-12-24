"""The port `rows` served from the SQL files: the whole knowledge base is read when a unit opens."""

from __future__ import annotations

import threading
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from kagkit.adapters.codec.journal import with_ids
from kagkit.domain.faults import ChangedMeanwhile
from kagkit.domain.model import INT_COLUMNS, JSON_COLUMNS, TABLE_ORDER, TABLE_SPECS, Rows, normalize_row, row_pk_tuple
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Deletions
from kagkit.domain.stored_tables import with_parents
from kagkit.ports.rows import FINDABLE, Key, Row, Tried, Why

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


class FileUnit(Asked):
    def __init__(self, codec: Any, dump_dir: str, only: tuple[str, ...]) -> None:
        super().__init__(only)
        self._codec, self._dir = codec, dump_dir
        self._state = codec.part(dump_dir, only) if only else codec.load(dump_dir)
        self._rows: Rows = self._state.rows

    def _table(self, table: str) -> list[Row]:
        self._named(table)
        return self._rows.table(table)

    def get(self, table: str, key: Key) -> Row | None:
        self._is_key(table, key)
        found = self._rows.get(table, key)
        return dict(found) if found else None

    def find(self, table: str, **where: Any) -> list[Row]:
        wanted = self._wanted(table, where)
        found = [dict(r) for r in self._rows.table(table) if all(r[c] in values for c, values in wanted.items())]
        return sorted(found, key=lambda r: row_pk_tuple(table, r))

    def about(self, keys: Collection[tuple[str, Key]]) -> Rows:
        return with_parents(self.everything(), keys).copy()

    def everything(self) -> Rows:
        self._whole()
        return self._rows

    def deletions(self) -> Deletions:
        return self._codec.settled(self._state)

    def mark(self) -> str:
        return str(self._state.fingerprint)

    def times(self, keys: Collection[str] | None = None) -> dict[str, list[Row]]:
        self._whole()
        lines = self._state.times
        wanted = lines if keys is None else [key for key in set(keys) if key in lines]
        return {key: [dict(line) for line in lines[key]] for key in wanted}

    def refused(self) -> list[tuple[str, str, str]]:
        return []  # files alone have no rules

    def missing_texts(self) -> list[Row]:
        return [dict(row) for row in self._table("chunk") if row["text"] is None]

    def texts_tried(self) -> list[Tried]:
        return []  # files alone remember nothing of this computer

    def notes(self) -> dict[str, str]:
        self._whole()
        return dict(self._state.notes)

    def uids(self) -> dict[tuple[str, Key], int]:
        self._whole()
        return dict(self._state.uids)

    def format_errors(self) -> list[str]:
        self._whole()
        return list(self._state.format_errors)


class FileChange(Ending, FileUnit):
    def __init__(self, codec: Any, dump_dir: str) -> None:
        super().__init__(codec, dump_dir, ())
        self._rows = self._rows.copy()

    def put(self, table: str, rows: Iterable[Row]) -> None:
        self._going_on()
        held = {row_pk_tuple(table, r): r for r in self._table(table)}
        for row in rows:
            new = checked(table, row)
            held[row_pk_tuple(table, new)] = new
        self._replace(table, [held[key] for key in sorted(held)])

    def take(self, table: str, keys: Iterable[Key]) -> None:
        self._going_on()
        gone = set(keys)
        self._replace(table, [r for r in self._table(table) if row_pk_tuple(table, r) not in gone])

    def _replace(self, table: str, items: list[Row]) -> None:
        """New `Rows`, so that what `everything` has handed out stays as it was. `items` are canonical and in order."""
        self._rows = Rows.in_order({t: items if t == table else self._rows.table(t) for t in TABLE_ORDER})

    def become(self, rows: Rows, *, of: str) -> None:
        self._going_on()
        refuse_other(of, self.mark())
        self._rows = rows.copy()

    def keep(self, why: Why = Why()) -> tuple[Refusal, ...]:
        self._going_on()
        self.end()
        self._codec.look_at_new(self._state.rows, self._rows)
        with with_ids(Path(self._dir), why.ids):
            return tuple(self._codec.write(
                self._dir, self._rows, by_hand=why.by_hand, moved=why.moved, restored=why.restored, deletions=why.deletions,
                seen=why.seen, whole=why.whole))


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
def look(codec: Any, dump_dir: str, tables: tuple[str, ...]) -> Iterator[FileUnit]:
    unit = FileUnit(codec, dump_dir, tables)
    with looking(dump_dir):
        yield unit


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


@contextmanager
def change(codec: Any, dump_dir: str) -> Iterator[FileChange]:
    with changing(codec, dump_dir):
        unit = FileChange(codec, dump_dir)
        try:
            yield unit
        finally:
            unit.end()
