"""The connection of the SQLite store: every read of it comes through here.

A method makes its query of the models in `read_models.py` and hands it to `dicts`, `pairs` or `one`. One that asks more than once does so
inside `with self.reading():`, so that all its queries see one state of the file. Whether there is a file is asked first: connecting makes one.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import peewee as pw

from kagkit.adapters.store.read_models import BUILD_INFO, SCHEMA, VIEW, cols
from kagkit.adapters.store.stored_text import unquoted
from kagkit.domain.model import TABLE_SPECS, every_column
from kagkit.domain.relation_values import COLUMN as VALUES

_SPELLING = pw.SqliteDatabase(None)  # of no file: it only puts a query into the words of SQLite


def among(values: Collection[Any]) -> Any:
    """For `column.in_(…)`: the values as one bound value, however many they are; a statement holds only so many. SQLite may look them up
    in the order in which they are given, so a set is sorted before."""
    return pw.Select([pw.fn.json_each(json.dumps(list(values)))], [pw.SQL("value")])


def ask(conn: sqlite3.Connection, query: Any) -> sqlite3.Cursor:
    """No statement passes the logger of Peewee, which would show values of rows, and what SQLite gives stays as it is."""
    cursor = conn.cursor()
    cursor.row_factory = None
    return cursor.execute(*_SPELLING.get_sql_context().sql(query).query())


def told(conn: sqlite3.Connection, *names: str) -> list[str | None]:
    """What the database says of itself under these names, None where it says nothing."""
    held = dict(ask(conn, BUILD_INFO.select(BUILD_INFO.key, BUILD_INFO.value).where(BUILD_INFO.key.in_(names))).fetchall())
    return [held.get(name) for name in names]


def things(conn: sqlite3.Connection, kind: str, *more: Any) -> list[str]:
    """The names of all tables, views or triggers of a file, or of those that fit."""
    return [name for (name,) in ask(conn, SCHEMA.select(SCHEMA.name).where(SCHEMA.type == kind, *more))]


def _held(names: Sequence[str], line: Sequence[Any]) -> dict[str, Any]:
    """A row as column -> value. A relation without values has no column for them."""
    row = dict(zip(names, line))
    if "rel" in row and row.get(VALUES) is None:
        row.pop(VALUES, None)
    return row


def numbered(conn: sqlite3.Connection, table: str, *where: Any, in_order: bool = False) -> dict[int, dict[str, Any]]:
    """Number -> row, of all rows of a table or of those that fit. `in_order`: that of the key."""
    view, names, key = VIEW[table], every_column(table), TABLE_SPECS[table][1]
    query = view.select(view.uid, *cols(table)).order_by(*(getattr(view, c) for c in key if in_order))
    return {uid: _held(names, line) for uid, *line in ask(conn, query.where(*where) if where else query)}


class Opened:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self._shared: sqlite3.Connection | None = None

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Every read in this block uses one connection, and so sees one state of the file."""
        if self._shared is not None or not self.db_path.is_file():
            yield
            return
        with unquoted(self.db_path), closing(self._connect()) as conn:
            self._shared = conn
            try:
                yield
            finally:
                self._shared = None

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        with unquoted(self.db_path), closing(self._connect()) as conn:
            yield conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.create_function("holds_text", 2, lambda held, part: str(part).lower() in str(held).lower(), deterministic=True)
        return conn

    def pairs(self, query: Any) -> list[tuple[Any, ...]]:
        """What a query finds, each line as its values."""
        with self._read() as conn:
            return ask(conn, query).fetchall()

    def dicts(self, query: Any) -> list[dict[str, Any]]:
        """What a query finds, each line as column -> value in the order of the query."""
        with self._read() as conn:
            found = ask(conn, query)
            names = [column[0] for column in found.description]
            return [_held(names, line) for line in found]

    def one(self, query: Any) -> Any:
        """The first value of the first line, None without a line."""
        found = self.pairs(query)
        return found[0][0] if found else None

    def info(self, name: str) -> str | None:
        """What the build wrote down about itself."""
        with self._read() as conn:
            return told(conn, name)[0]
