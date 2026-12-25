"""The lines of `dumps/<table>.sql`: SQLite writes the values, a small reader takes them out again.

The lines come from other people by git. Nothing that stands in a file is ever run: the values are read by hand, SQLite writes
the line for them, and a line is taken only if it is that one, letter by letter. So there is one way to write a row, and whatever
else a statement can say (`OR REPLACE`, a second row, a comment, a SELECT) is no line.
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing, suppress
from dataclasses import dataclass
from typing import Any, NamedTuple

from kagkit.adapters.codec import deletions
from kagkit.domain import tsid
from kagkit.domain.disclosure import needs_newer
from kagkit.domain.model import DUMP_FORMATS, INT_COLUMNS, OPTIONAL_COLUMNS, SIDE_SPECS, TABLE_SPECS, DumpFormatError, local_columns, row_pk_tuple
from kagkit.domain.relation_values import MOVE, NO_VALUES, NOT_HERE, VALUES_OF_RELATIONS
from kagkit.domain.row_time import line_problem
from kagkit.domain.row_uids import COLUMN as UID, settle_lines
from kagkit.domain.stale_note import note_problem
from kagkit.domain.table_files import NO_LINE, path_of

Row = dict[str, Any]
WITH_TEXT = "sqldump-4"  # the format whose lines hold every column, the text of a passage too
# The columns of a line of `WITH_TEXT`: all but `row_time` end with the number of the row. `columns_of` has those of the other formats.
COLUMNS: dict[str, tuple[str, ...]] = {
    table: ({**TABLE_SPECS, **SIDE_SPECS}[table][0] + (() if table == "row_time" else (UID,))) for table in DUMP_FORMATS[WITH_TEXT]
}
_NO_NUMBER = f"the line has no number ({UID}): a merge or a hand put it there"
NO_TEXT = "the text of the passage is missing"
HOLDS_TEXT = "the line holds the text of a passage, which this format keeps out of the files: an older program or a hand put it there"
_LINE_ENDS = {"char(10)": "\n", "char(13)": "\r"}


class Taken(NamedTuple):
    """A line that was read. `uid`: the number of the row; None in `row_time`, whose lines have none."""

    line: int
    row: Row
    uid: int | None


class Changed(NamedTuple):
    new: list[tuple[int, str]]  # with the number of the line in the file
    gone: list[str]


@dataclass(frozen=True)
class File:
    """`uids` stand beside the rows of a table of TABLE_SPECS and are empty for the others."""

    rows: list[Row]
    uids: list[int]
    errors: list[str]


def columns_of(table: str, dump_format: str = WITH_TEXT, row: Mapping[str, Any] | None = None) -> tuple[str, ...]:
    """The columns of a line, or of the line of this row: an optional column stands there only when the row has it."""
    if table not in COLUMNS:
        raise ValueError(f"unknown dump table file: {path_of(table)} (written by a newer version? update AnchorWiki; the file stays as it is)")
    left_out = local_columns(dump_format, table)
    held = [c for c in OPTIONAL_COLUMNS.get(table, ()) if row and row.get(c) is not None]
    if held and dump_format not in VALUES_OF_RELATIONS:
        raise ValueError(MOVE)
    return tuple(c for c in (*COLUMNS[table][:-1], *held, *COLUMNS[table][-1:]) if c not in left_out)


def _head(table: str, columns: Sequence[str]) -> str:
    return f'INSERT INTO "{table}" ({", ".join(f"{chr(34)}{c}{chr(34)}" for c in columns)}) VALUES ('


def _on_one_line(quoted: str) -> str:
    """A line end inside a value stands as `char(10)`, so that every row is one line."""
    if "\n" not in quoted and "\r" not in quoted:
        return quoted
    parts: list[str] = []
    for n, line in enumerate(quoted[1:-1].split("\n")):
        parts += ["char(10)"] * bool(n)
        for m, piece in enumerate(line.split("\r")):
            parts += ["char(13)"] * bool(m) + ["'".join(("", piece, ""))] * bool(piece)
    return " || ".join(parts)


class _Writer:
    """Writes the line of a row for one table."""

    def __init__(self, conn: sqlite3.Connection, table: str, columns: tuple[str, ...]) -> None:
        self._conn, self._table, self.columns = conn, table, columns
        self._head = _head(table, self.columns)
        # By hand: it reads no table, and each value is named three times by its number, where Peewee would hand it over three times.
        # quote() ends a text at its first NUL without a word, replace() does not.
        said = (f"CASE typeof(?{n}) WHEN 'text' THEN '''' || replace(?{n}, '''', '''''') || '''' ELSE quote(?{n}) END"
                for n in range(1, len(self.columns) + 1))
        self._ask = f"SELECT {', '.join(said)}"

    def line(self, values: Sequence[Any]) -> str:
        for column, value in zip(self.columns, values, strict=True):
            if value is not None and not isinstance(value, int if column in INT_COLUMNS else str):
                raise ValueError(f"{column} is not a {'number' if column in INT_COLUMNS else 'text'}")
            if value is None and (self._table, column) == ("chunk", "text"):  # NULL in the database means that this computer does not have it
                raise ValueError(NO_TEXT)
        try:
            quoted = self._conn.execute(self._ask, values).fetchone()
        except OverflowError:
            raise ValueError("a number is larger than SQLite can hold") from None
        return f"{self._head}{', '.join(map(_on_one_line, quoted))});"


class _Writers:
    """One for each way in which the lines of a table can look: with and without the optional columns."""

    def __init__(self, conn: sqlite3.Connection, table: str, dump_format: str) -> None:
        self._conn, self._table, self._format = conn, table, dump_format
        self.plain = _Writer(conn, table, columns_of(table, dump_format))
        self._made = {self.plain.columns: self.plain}

    def of_row(self, row: Mapping[str, Any]) -> _Writer:
        columns = columns_of(self._table, self._format, row) if self._table in OPTIONAL_COLUMNS else self.plain.columns
        if columns not in self._made:
            self._made[columns] = _Writer(self._conn, self._table, columns)
        return self._made[columns]

    def of_line(self, line: str) -> _Writer:
        every = dict.fromkeys(OPTIONAL_COLUMNS.get(self._table, ()), "")
        if not every or line.startswith(_head(self._table, self.plain.columns)):
            return self.plain
        if not any(line.startswith(_head(self._table, columns_of(self._table, form, every))) for form in VALUES_OF_RELATIONS):
            return self.plain  # says what is wrong with it
        if self._format not in VALUES_OF_RELATIONS:
            raise ValueError(NOT_HERE)
        return self.of_row(every)


def _end_of_text(text: str, start: int) -> int:
    """Where the quote is that closes the one at `start`; two of them are one quote of the text."""
    end = text.find("'", start + 1)
    while end >= 0 and text.startswith("''", end):
        end = text.find("'", end + 2)
    if end < 0:
        raise ValueError(NO_LINE)
    return end


def _text(said: str, at: int) -> tuple[str, int]:
    """The text that begins at `at`, and where it ends."""
    parts: list[str] = []
    while True:
        if said.startswith("'", at):
            end = _end_of_text(said, at)
            parts.append(said[at + 1:end].replace("''", "'"))
            at = end + 1
        elif (line_end := _LINE_ENDS.get(said[at:at + 8])) is not None:
            parts.append(line_end)
            at += 8
        else:
            raise ValueError(NO_LINE)
        if not said.startswith(" || ", at):
            return "".join(parts), at
        at += 4


def _values(said: str) -> list[Any]:
    """The values between the brackets, in one pass."""
    values: list[Any] = []
    at = 0
    while True:
        value: Any
        if said.startswith("NULL", at):
            value, at = None, at + 4
        elif said.startswith(("'", "char("), at):
            value, at = _text(said, at)
        else:
            end = said.find(",", at)
            raw = said[at:end if end >= 0 else len(said)]
            digits = raw.removeprefix("-")
            if not (digits.isascii() and digits.isdigit() and len(digits) < 20):  # SQLite holds numbers of 19 digits
                raise ValueError(NO_LINE)
            value, at = int(raw), at + len(raw)
        values.append(value)
        if at == len(said):
            return values
        if not said.startswith(", ", at):
            raise ValueError(NO_LINE)
        at += 2


def _said(table: str, line: str, columns: tuple[str, ...]) -> list[Any]:
    """The values of a line, or ValueError with the reason. No reason repeats what stands in the line."""
    if not line:
        raise ValueError("blank line not allowed in dump")
    if not line.endswith(");"):
        raise ValueError(NO_LINE)
    if not line.startswith(head := _head(table, columns)):
        if any(line.startswith(f'INSERT INTO "{other}" (') for other in COLUMNS if other != table):
            raise ValueError(f"the row is not one of table {table!r}")
        if not line.startswith(f'INSERT INTO "{table}" ('):
            raise ValueError(NO_LINE)
        if columns[-1] == UID and line.startswith(_head(table, columns[:-1])):
            raise ValueError(_NO_NUMBER)
        if columns != COLUMNS[table] and line.startswith(_head(table, COLUMNS[table])):
            raise ValueError(HOLDS_TEXT)
        raise ValueError(f"the columns are not {', '.join(columns)}")
    values = _values(line[len(head):-2])
    if len(values) != len(columns):
        raise ValueError(f"column/value count mismatch in {table}: {len(columns)} vs {len(values)}")
    return values


def _number(said: Any) -> int:
    if said is None:
        raise ValueError(_NO_NUMBER)
    with suppress(ValueError):
        return tsid.from_text(said)
    raise ValueError(f"{UID} is no number of 13 letters")


def _taken(table: str, number: int, line: str, writers: _Writers) -> Taken:
    writer = writers.of_line(line)
    values = _said(table, line, writer.columns)
    if writer.line(values) != line:
        raise ValueError(NO_LINE)
    held = dict(zip(writer.columns, values, strict=True))
    row = {c: held.get(c) for c in COLUMNS[table]}  # None: the file does not say it
    for column in (c for c in OPTIONAL_COLUMNS.get(table, ()) if c in held):
        if held[column] in (None, "", "{}"):
            raise ValueError(NO_VALUES)
        row[column] = held[column]
    if table == "row_time":
        said, uid = None, None
    else:
        said = row.pop(UID)
        uid = _number(said)
    if problem := _problem(table, row):
        raise ValueError(problem)
    if table == deletions.TABLE:
        row[UID] = said  # a line of a deletion is carried on whole
    return Taken(number, row, uid)


def _problem(table: str, row: Row) -> str:
    """Why these values are no row of the table ("" = they are one)."""
    if table in TABLE_SPECS:
        return f"{' and '.join(TABLE_SPECS[table][1])} must not be empty" if None in row_pk_tuple(table, row) else ""
    own = {"note": note_problem, deletions.TABLE: deletions.line_problem}.get(table, lambda _: "")
    return line_problem(table, row) or own(row)


def take(table: str, lines: Iterable[tuple[int, str]], refused: list[str] | None = None, dump_format: str = WITH_TEXT) -> Iterator[Taken]:
    """The rows of these lines, each with its number in the file. DumpFormatError names the file and the line of the first that is
    none; with `refused` its reason goes there and the next one is read.

    Two lines can have one key: `read` settles those of a whole file. Who takes only the new lines of `changed` has to look
    whether the key is there already and its line not among those that are gone."""
    columns_of(table)
    with closing(sqlite3.connect(":memory:")) as conn:
        writers = _Writers(conn, table, dump_format)
        for number, line in lines:
            try:
                taken = _taken(table, number, line, writers)
            except ValueError as exc:
                reason = f"{path_of(table)}:{number}: {exc}"
                if refused is None:
                    raise DumpFormatError(reason) from None
                refused.append(reason)
                continue
            if needs_newer(table, taken.row):
                raise ValueError(
                    f"{path_of(table)} holds a link to another knowledge base, which needs a newer version of AnchorWiki. "
                    "Nothing was changed; update AnchorWiki, then run this again")
            yield taken


def lines_in(table: str, data: bytes) -> list[str]:
    """The lines of a file. A form feed, U+2028 and the like belong to the stored text; a CR does not stand in a file of ours."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        number = data.count(b"\n", 0, exc.start) + 1
        raise DumpFormatError(f"{path_of(table)}:{number}: line is not UTF-8") from None
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return lines if lines[-1] else lines[:-1]


def read(table: str, data: bytes, strict: bool = True, dump_format: str = WITH_TEXT) -> File:
    """The rows of a whole file. `strict` stops at a line that is none; else it stands in `errors` and is left out.

    Lines out of order, as after git has joined two branches, are an error that stops nobody: a row that stands there twice
    is taken once, and who writes the file puts them in order. Two lines that say different things of one row stop the reading."""
    errors: list[str] = []
    if data and not data.endswith((b"\n", b"\r")):
        errors.append(f"{path_of(table)}: missing trailing newline")
    rows: list[Row] = []
    uids: list[int] = []
    previous: tuple[Any, ...] | None = None
    unsorted = False
    for number, row, uid in take(table, enumerate(lines_in(table, data), 1), None if strict else errors, dump_format):
        rows.append(row)
        if table in SIDE_SPECS or uid is None:
            continue
        uids.append(uid)
        key = row_pk_tuple(table, row)
        if previous is not None and key <= previous:
            errors.append(f"{path_of(table)}:{number}: rows not strictly sorted by PK; the next command that writes puts them in order")
            unsorted = True
        previous = key
    if strict and unsorted:
        try:
            rows, uids = settle_lines(table, rows, uids)
        except ValueError as exc:
            raise DumpFormatError(str(exc)) from exc
    return File(rows, uids, errors)


def lines_of(table: str, rows: Iterable[Mapping[str, Any]], dump_format: str = WITH_TEXT) -> list[str]:
    """The lines of these rows, in their order. A row brings all of `columns_of`, its number as `tsid.to_text` gives it.

    ValueError for a value that the column cannot hold: read again, it would be another one."""
    with closing(sqlite3.connect(":memory:")) as conn:
        writers = _Writers(conn, table, dump_format)
        found = []
        for row in rows:
            try:
                writer = writers.of_row(row)
                found.append(writer.line([row[c] for c in writer.columns]))
            except ValueError as exc:
                raise ValueError(f"{table}: {exc}") from None
        return found


def file_of(lines: Iterable[str]) -> bytes:
    return "".join(f"{line}\n" for line in lines).encode("utf-8")


def changed(lines_of_file: Iterable[str], lines_of_database: Iterable[str]) -> Changed:
    """What the file has and the database has not, and the other way round. Only the new lines have to be read.

    A line that stands there once more than in the database is new. The order of the lines is not looked at."""
    left = Counter(lines_of_database)
    new = []
    for number, line in enumerate(lines_of_file, 1):
        if left[line] > 0:
            left[line] -= 1
        else:
            new.append((number, line))
    return Changed(new, list(left.elements()))
