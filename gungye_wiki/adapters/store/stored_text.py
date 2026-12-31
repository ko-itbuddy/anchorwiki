"""A stored text that is not UTF-8. The error of SQLite quotes it whole, and it may be a text of a private service."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

_SAID = "Could not decode to UTF-8"  # how the module `sqlite3` begins that error


@contextmanager
def unquoted(path: Path) -> Iterator[None]:
    """That error leaves this block naming the table and the key of the row, without the text."""
    try:
        yield
    except sqlite3.OperationalError as exc:
        if not str(exc).startswith(_SAID):
            raise
        # It stays as the context of the new one, and its frames hold a question that was not read to its end, which keeps the file
        # open after `close`: Windows then neither renames nor removes it.
        exc.__traceback__ = None
        raise sqlite3.OperationalError(f"a stored text is not UTF-8{_holder(path)}") from None


def _holder(path: Path) -> str:
    """`: table T, column=value` of the first row with such a text. The file is read through, only after that error."""
    from gungye_wiki.adapters.store.opened import things  # that module asks this one
    from gungye_wiki.adapters.store.read_models import SCHEMA

    try:
        with closing(sqlite3.connect(path)) as conn:
            for table in things(conn, "table", ~SCHEMA.sql.startswith("CREATE VIRTUAL")):
                if found := _in_table(conn, table):
                    return f": table {table}, {found}"
    except sqlite3.Error:
        pass  # the first error is the one to tell
    return ""


def _in_table(conn: sqlite3.Connection, table: str) -> str:
    """The key of the first row of this table that holds such a text, or nothing."""
    import peewee as pw  # with what follows: only after that error

    from gungye_wiki.adapters.store.opened import ask

    columns = conn.execute(f"PRAGMA table_info({_quoted(table)})").fetchall()
    names = [str(c[1]) for c in columns]
    keys = [str(c[1]) for c in sorted(columns, key=lambda c: int(c[5])) if c[5]] or ["rowid"]
    if "id" in names and "id" not in keys:
        keys.append("id")
    # A text comes as its bytes, so that reading it cannot fail here.
    def as_bytes(column: Any, *other: Any) -> Any:
        return pw.Case(pw.fn.typeof(column), [("text", column.cast("BLOB"))], *other)

    held = pw.Table(table)
    of_keys, of_all = ([pw.Column(held, name) for name in some] for some in (keys, names))
    for row in ask(conn, held.select(*(as_bytes(c, c) for c in of_keys), *map(as_bytes, of_all))):
        if any(value is not None and _read(value) is None for value in row[len(keys):]):
            return ", ".join(f"{key}={_shown(value)}" for key, value in zip(keys, row))
    return ""


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _read(value: bytes) -> str | None:
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _shown(value: object) -> str:
    if not isinstance(value, bytes):
        return repr(value)
    text = _read(value)
    return "(not UTF-8 itself)" if text is None else repr(text)
