"""The connection of the SQLite store: every read of it comes through here.

A method makes its query of the models in `read_models.py` and hands it to `dicts`, `pairs` or `one`. One that asks more than once does so
inside `with self.reading():`, so that all its queries see one state of the file. Whether there is a file is asked first: connecting makes one.
"""

from __future__ import annotations

import functools
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.read_models import BUILD_INFO, SCHEMA, VIEW, cols, stored_columns
from gungye_wiki.adapters.store.stored_text import unquoted
from gungye_wiki.domain.model import TABLE_SPECS, every_column
from gungye_wiki.domain.relation_values import COLUMN as VALUES

_SPELLING = pw.SqliteDatabase(None)  # of no file: it only puts a query into the words of SQLite
CHUNK_SIZE = 500  # well below SQLite's bind-variable limit (999 on older builds)
IN_BUCKETS: tuple[int, ...] = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512)
_HYDRATED = frozenset({"source", "node", "edge", "evidence", "chunk"})


def pad_in_bucket(values: Sequence[Any], limit: int) -> list[Any]:
    """Pads a non-empty IN list with its last element up to the next power-of-2 bucket <= `limit`."""
    n = len(values)
    if n == 0:
        return []
    for bucket in IN_BUCKETS:
        if n <= bucket <= limit:
            return list(values) if n == bucket else [*values, *([values[-1]] * (bucket - n))]
    return list(values)


@functools.lru_cache(maxsize=512)
def _compiled_select_in(
    table_name: str,
    select_cols: tuple[str, ...],
    key_col: str,
    bucket_size: int,
    extra_eq_col: str | None = None,
    extra_in_col: str | None = None,
    extra_in_size: int = 0,
) -> str:
    """Compiles a SELECT ... WHERE key IN (?, ...) [AND extra = ?] [AND extra_in IN (?, ...)] template once via Peewee."""
    tbl = pw.Table(table_name)
    cols_expr = [pw.Column(tbl, col) for col in select_cols]
    where_expr: Any = pw.Column(tbl, key_col).in_([0] * bucket_size)
    if extra_eq_col is not None:
        where_expr = where_expr & (pw.Column(tbl, extra_eq_col) == 0)
    if extra_in_col is not None and extra_in_size > 0:
        where_expr = where_expr & pw.Column(tbl, extra_in_col).in_([0] * extra_in_size)
    query = tbl.select(*cols_expr).where(where_expr)
    sql, _ = _SPELLING.get_sql_context().sql(query).query()
    return str(sql)


def ask_in_cached(
    conn: sqlite3.Connection,
    table_name: str,
    select_cols: tuple[str, ...],
    key_col: str,
    values: Iterable[Any],
    *,
    extra_eq: tuple[str, Any] | None = None,
    extra_in: tuple[str, Sequence[Any]] | None = None,
    size: int = CHUNK_SIZE,
) -> list[tuple[Any, ...]]:
    """Executes bucket-padded IN queries using cached Peewee-compiled SQL templates."""
    items = [v for v in values if _bindable(v)]
    if not items:
        return []
    eq_col: str | None = None
    eq_params: list[Any] = []
    if extra_eq is not None:
        eq_col, eq_val = extra_eq
        if not _bindable(eq_val):
            return []
        eq_params = [eq_val]
    extra_col: str | None = None
    padded_extra: list[Any] = []
    if extra_in is not None:
        extra_col, extra_vals = extra_in
        extra_items = [v for v in extra_vals if _bindable(v)]
        if not extra_items:
            return []
        padded_extra = pad_in_bucket(extra_items, chunk_limit(conn, size))
    main_limit = max(1, chunk_limit(conn, size, reserve=len(eq_params) + len(padded_extra) + 20))
    out: list[tuple[Any, ...]] = []
    cursor = conn.cursor()
    cursor.row_factory = None
    for chunk in chunks_of(items, main_limit):
        padded = pad_in_bucket(chunk, main_limit)
        sql = _compiled_select_in(table_name, select_cols, key_col, len(padded), eq_col, extra_col, len(padded_extra))
        params = [*padded, *eq_params, *padded_extra]
        out.extend(cursor.execute(sql, params).fetchall())
    return out


def dicts_in_cached(
    conn: sqlite3.Connection,
    table_name: str,
    select_cols: tuple[str, ...],
    key_col: str,
    values: Iterable[Any],
    *,
    extra_eq: tuple[str, Any] | None = None,
    extra_in: tuple[str, Sequence[Any]] | None = None,
    size: int = CHUNK_SIZE,
) -> list[dict[str, Any]]:
    """Like `ask_in_cached`, returning column dicts via `_held`."""
    rows = ask_in_cached(conn, table_name, select_cols, key_col, values, extra_eq=extra_eq, extra_in=extra_in, size=size)
    return [_held(select_cols, line) for line in rows]


def _bindable(value: Any) -> bool:
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
    return True


def chunks_of(values: Iterable[Any], size: int = CHUNK_SIZE) -> Iterator[list[Any]]:
    """Splits `values` into non-empty lists of at most `size` items for `col.in_(chunk)`."""
    items = [v for v in values if _bindable(v)]
    if not items:
        return
    for chunk in pw.chunked(items, max(1, size)):
        yield list(chunk)


def chunk_limit(conn: sqlite3.Connection, size: int = CHUNK_SIZE, reserve: int = 20) -> int:
    """Safe IN-list chunk size respecting `conn`'s `SQLITE_LIMIT_VARIABLE_NUMBER`."""
    limit = conn.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER)
    allowed = limit - reserve if limit > reserve else limit - 1
    return max(1, min(size, allowed))


def ask_chunked(
    conn: sqlite3.Connection,
    values: Iterable[Any],
    build_query: Callable[[list[Any]], Any],
    size: int = CHUNK_SIZE,
) -> list[tuple[Any, ...]]:
    """Runs `build_query(bucket_padded_chunk)` for each chunk of `values` and concatenates rows."""
    limit = chunk_limit(conn, size)
    out: list[tuple[Any, ...]] = []
    for chunk in chunks_of(values, limit):
        out.extend(ask(conn, build_query(pad_in_bucket(chunk, limit))).fetchall())
    return out


def dicts_chunked(
    conn: sqlite3.Connection,
    values: Iterable[Any],
    build_query: Callable[[list[Any]], Any],
    size: int = CHUNK_SIZE,
) -> list[dict[str, Any]]:
    """Runs `build_query(bucket_padded_chunk)` for each chunk of `values` and returns column dicts."""
    limit = chunk_limit(conn, size)
    out: list[dict[str, Any]] = []
    for chunk in chunks_of(values, limit):
        found = ask(conn, build_query(pad_in_bucket(chunk, limit)))
        names = [column[0] for column in found.description]
        out.extend(_held(names, line) for line in found)
    return out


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


def _ordered(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """Places columns of `row` in canonical `every_column(table)` order, keeping any extra keys (e.g. `score`, `rank`) at the end."""
    out: dict[str, Any] = {}
    for col in every_column(table):
        if col in row:
            out[col] = row[col]
    for col, val in row.items():
        if col not in out:
            out[col] = val
    return out


def numbered(conn: sqlite3.Connection, table: str, *where: Any, in_order: bool = False) -> dict[int, dict[str, Any]]:
    """Number -> row (hydrated with normalized subtype/child data), of all rows of a table or of those that fit."""
    view, names, key = VIEW[table], stored_columns(table), TABLE_SPECS[table][1]
    query = view.select(view.uid, *cols(table)).order_by(*(getattr(view, c) for c in key if in_order))
    out = {uid: _held(names, line) for uid, *line in ask(conn, query.where(*where) if where else query)}
    if out and table in _HYDRATED:
        from gungye_wiki.adapters.store.subtypes import hydrate

        hydrate(conn, table, list(out.items()))
        out = {uid: _ordered(table, row) for uid, row in out.items()}
    return out


class Opened:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self._shared: sqlite3.Connection | None = None
        self._shared_data_version: int | None = None
        self._session_cache: dict[tuple[str, str], dict[Any, Any]] | None = None

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Every read in this block uses one connection, and so sees one state of the file."""
        if self._shared is not None or not self.db_path.is_file():
            yield
            return
        with unquoted(self.db_path), closing(self._connect()) as conn:
            self._shared = conn
            self._shared_data_version = int(conn.execute("PRAGMA data_version").fetchone()[0])
            self._session_cache = {}
            try:
                yield
            finally:
                self._session_cache = None
                self._shared_data_version = None
                self._shared = None

    def _cache_bucket(self, table: str, key_kind: str) -> dict[Any, Any] | None:
        if self._session_cache is None:
            return None
        return self._session_cache.setdefault((table, key_kind), {})

    def _cache_get_many(self, table: str, key_kind: str, keys: Sequence[Any]) -> tuple[dict[Any, dict[str, Any]], list[Any]]:
        bucket = self._cache_bucket(table, key_kind)
        if bucket is None:
            return {}, list(keys)
        hits: dict[Any, dict[str, Any]] = {}
        missing: list[Any] = []
        for k in keys:
            row = bucket.get(k)
            if row is not None:
                hits[k] = dict(row)
            else:
                missing.append(k)
        return hits, missing

    def _cache_put_many(self, table: str, key_kind: str, entries: Iterable[tuple[Any, dict[str, Any]]]) -> None:
        bucket = self._cache_bucket(table, key_kind)
        if bucket is None:
            return
        for k, row in entries:
            bucket[k] = dict(row)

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

    def _chunk_size(self, size: int = CHUNK_SIZE, reserve: int = 20) -> int:
        if self._shared is not None:
            return chunk_limit(self._shared, size, reserve)
        return size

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

    def pairs_chunked(
        self,
        values: Iterable[Any],
        build_query: Callable[[list[Any]], Any],
        size: int = CHUNK_SIZE,
    ) -> list[tuple[Any, ...]]:
        with self._read() as conn:
            return ask_chunked(conn, values, build_query, size)

    def dicts_chunked(
        self,
        values: Iterable[Any],
        build_query: Callable[[list[Any]], Any],
        size: int = CHUNK_SIZE,
    ) -> list[dict[str, Any]]:
        with self._read() as conn:
            return dicts_chunked(conn, values, build_query, size)

    def hydrated_dicts(self, table: str, query: Any, uid_key: str = "uid") -> list[dict[str, Any]]:
        """Runs `query` (must select `uid_key`), hydrates subtype/child fields, and removes `uid_key`."""
        with self._read() as conn:
            found = ask(conn, query)
            names = [column[0] for column in found.description]
            uid_rows = []
            for line in found:
                row = _held(names, line)
                uid = int(row.pop(uid_key))
                uid_rows.append((uid, row))
            if uid_rows and table in _HYDRATED:
                from gungye_wiki.adapters.store.subtypes import hydrate

                hydrate(conn, table, uid_rows)
                return [_ordered(table, row) for _, row in uid_rows]
            return [row for _, row in uid_rows]

    def hydrated_dicts_chunked(
        self,
        table: str,
        values: Iterable[Any],
        build_query: Callable[[list[Any]], Any],
        size: int = CHUNK_SIZE,
        uid_key: str = "uid",
    ) -> list[dict[str, Any]]:
        with self._read() as conn:
            rows = dicts_chunked(conn, values, build_query, size)
            uid_rows = [(int(row.pop(uid_key)), row) for row in rows]
            if uid_rows and table in _HYDRATED:
                from gungye_wiki.adapters.store.subtypes import hydrate

                hydrate(conn, table, uid_rows)
                return [_ordered(table, row) for _, row in uid_rows]
            return [row for _, row in uid_rows]

    def one(self, query: Any) -> Any:
        """The first value of the first line, None without a line."""
        found = self.pairs(query)
        return found[0][0] if found else None

    def info(self, name: str) -> str | None:
        """What the build wrote down about itself."""
        with self._read() as conn:
            return told(conn, name)[0]
