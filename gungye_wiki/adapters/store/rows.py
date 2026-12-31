"""Rows into the tables and out of them, many at once, as Peewee writes the statements.

Who opens the unit of work says `db.atomic()`, once: inside another one it is a savepoint, and beside many rows that costs seconds.
The database is handed on: binding a model to it would change the class for every other database that is open."""

from __future__ import annotations

import functools
import sqlite3
from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import reduce
from operator import and_, or_
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.built_tables import BUILD_INFO

BATCH = 1000
Line = Sequence[Any]  # one value for each column of a table, in its order


def know_small_letters(conn: sqlite3.Connection) -> None:
    """`lower` in the rules of the tables means the small letters of every script; SQLite itself knows those of A to Z only."""
    conn.create_function("lower", 1, lambda value: value.lower() if isinstance(value, str) else value, deterministic=True)


class Writing(pw.SqliteDatabase):
    """The writing side of a connection that is open. What SQLite refuses keeps the error that SQLite gave, with its number and name,
    and no statement passes the logger of Peewee, which would show values of rows."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._given = conn
        know_small_letters(conn)
        super().__init__(":memory:", autoconnect=False)
        self.connect()

    def _connect(self) -> sqlite3.Connection:
        return self._given

    def execute_sql(self, sql: str, params: Sequence[Any] | None = None) -> sqlite3.Cursor:
        return self._given.execute(sql, params or ())

    def begin(self, lock_type: str = "IMMEDIATE") -> None:
        self.execute_sql(f"BEGIN {lock_type}")

    def commit(self) -> None:
        self.execute_sql("COMMIT")

    def rollback(self) -> None:
        if self._given.in_transaction:  # SQLite ends it by itself when the disk is full
            self.execute_sql("ROLLBACK")


def make_tables(db: Writing, models: Iterable[type[pw.Model]]) -> None:
    """The tables and their indexes in a database that has none of them."""
    model: Any
    for model in models:  # `model.create_table` wants a model that belongs to one database
        type(model._schema)(model, db).create_all(safe=False)


def batch(db: Writing, width: int) -> int:
    """An SQLite that was built for few values in one statement takes fewer rows of this width at once."""
    return max(1, min(BATCH, db._given.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) // width))


_SQL_GEN_DB = pw.SqliteDatabase(None)


def _said(db: Writing, query: pw.Node) -> str:
    return str(db.get_sql_context().sql(query).query()[0])


@functools.lru_cache(maxsize=512)
def _insert_sql(model: type[pw.Model], size: int) -> str:
    columns = model._meta.sorted_fields
    query = model.insert_many([[None] * len(columns)] * size, fields=columns)
    return str(_SQL_GEN_DB.get_sql_context().sql(query).query()[0])


@functools.lru_cache(maxsize=512)
def _upsert_sql(model: type[pw.Model], size: int) -> str:
    fields = model._meta.sorted_fields
    others = [f for f in fields if not f.primary_key]
    differs = reduce(or_, (~(f >> getattr(pw.EXCLUDED, f.column_name)) for f in others))
    query = model.insert_many([[None] * len(fields)] * size, fields=fields).on_conflict(
        conflict_target=[model._meta.primary_key],
        preserve=others,
        where=differs,
    )
    return str(_SQL_GEN_DB.get_sql_context().sql(query).query()[0])


def _many(db: Writing, model: type[pw.Model], lines: Iterable[Line], columns: Sequence[Any], more: Callable[[Any], Any] = lambda q: q) -> None:
    """The statement is made once for each size of batch, and SQLite gets the values as they are: a field of Peewee makes 2 of 2.5 and
    `True` of a truth value, and a table that is STRICT would never see what it has to refuse."""
    made: dict[int, str] = {}
    for some in pw.chunked(lines, batch(db, len(columns))):
        if (size := len(some)) not in made:
            made[size] = _said(db, more(model.insert_many([[None] * len(columns)] * size, fields=columns)))
        db.execute_sql(made[size], [value for line in some for value in line])


def add(db: Writing, model: type[pw.Model], lines: Iterable[Line]) -> None:
    """New lines. One that is refused takes back its batch."""
    width = len(model._meta.sorted_fields)
    for some in pw.chunked(lines, batch(db, width)):
        db.execute_sql(_insert_sql(model, len(some)), [value for line in some for value in line])


def put(db: Writing, model: type[pw.Model], lines: Iterable[Line]) -> None:
    """New and changed lines, by their primary key; one that says the same is not written. A stored row goes by its number: its natural
    key holds the numbers of other rows, and those may change while the names stay. So a row that has another name or another number
    now has to be taken out before."""
    width = len(model._meta.sorted_fields)
    for some in pw.chunked(lines, batch(db, width)):
        db.execute_sql(_upsert_sql(model, len(some)), [value for line in some for value in line])


def note(db: Writing, said: Mapping[str, str]) -> None:
    put(db, BUILD_INFO, said.items())


def take(db: Writing, model: type[pw.Model], keys: Iterable[Any], column: str = "") -> None:
    """Takes out by the primary key or by another column."""
    by: Any = getattr(model, column) if column else model._meta.primary_key
    for some in pw.chunked(sorted(keys), batch(db, 1)):
        model.delete().where(by.in_(some)).execute(db)


def take_lines(db: Writing, model: type[pw.Model], lines: Iterable[Line]) -> None:
    """Takes out lines that are known as a whole."""
    fields: Any = model._meta.sorted_fields
    db._given.executemany(_said(db, model.delete().where(reduce(and_, (f == 0 for f in fields)))), lines)


def forget(db: Writing, model: type[pw.Model], lines: Iterable[Line]) -> None:
    """Out of a search index, which needs exactly the text that was put in: the row number and the texts."""
    columns = [pw.Entity(model._meta.table_name), *model._meta.sorted_fields]
    _many(db, model, (("delete", *line) for line in lines), columns)


def optimize(db: Writing, model: type[pw.Model]) -> None:
    """The search index forgets the words of lines that are gone."""
    _many(db, model, [("optimize",)], [pw.Entity(model._meta.table_name)])
