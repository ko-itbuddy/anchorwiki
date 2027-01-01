"""Pure-Python canonical single-line SQL dump codec (`dumps/<table>.sql`)."""

from __future__ import annotations

import copy
import re
from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.codec import deletions as deleted
from gungye_wiki.adapters.codec.journal import _is_plain, _journal_dir, _recover
from gungye_wiki.adapters.codec.on_disk import files_in, staged_in
from gungye_wiki.adapters.codec.settled import Moment, Unsettled, settled
from gungye_wiki.adapters.codec.with_git import merge_is_open, refuse_gone
from gungye_wiki.adapters.row_ids import RowIds
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.adapters.store.stamps import blob_of, state_of_blobs
from gungye_wiki.adapters.vcs.inside import refuse_kb_link
from gungye_wiki.domain import former_names, tsid
from gungye_wiki.domain.disclosure import KIND_COLUMNS, RESERVED, Guard, RowKey, needs_newer
from gungye_wiki.domain.joined_lines import LineOrder, each_once
from gungye_wiki.domain.older_readers import OlderReaders
from gungye_wiki.domain.model import (
    DEFAULT_FORMAT,
    TABLE_ORDER,
    DUMP_FORMATS,
    OPTIONAL_COLUMNS,
    DumpFormatError,
    INT_COLUMNS,
    SIDE_SPECS,
    TABLE_SPECS,
    DumpState,
    Rows,
    local_columns,
    row_pk_tuple,
)
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import Refusal, refuse_rows
from gungye_wiki.domain.removal import Content, Deletions, not_deleted
from gungye_wiki.domain.row_uids import COLUMN as UID, assign, drop_old_places, key_of, one_row_each, settle_lines
from gungye_wiki.domain import relation_values
from gungye_wiki.domain.passage_time import DATES_OF_PASSAGES
from gungye_wiki.domain.row_time import as_text, by_key, line_problem, stamp
from gungye_wiki.domain.stale_note import Seen, note_lines, note_number, note_problem, noticed, notes_after
from gungye_wiki.domain.table_files import NO_LINE, NotWhole, by_table, digits_of, fault, path_of, refuse_faults, table_of
from gungye_wiki.domain.table_parts import file_of_row, in_order
from gungye_wiki.domain.who_wrote import SESSIONS, agreed, who_of
from gungye_wiki.ports.protocols import Attach, Clock, RowsFirst

_INSERT_RE = re.compile(
    r'^INSERT INTO "([a-z_]+)" \(([^)]+)\) VALUES \((.*)\);$'
)


# A line of `row_time` as a write makes most of them: read at once, for there is one for every row.
_TIME_LINE = re.compile(
    r"""INSERT INTO "row_time" \(%s\) VALUES \('((?:[^']|'')+)'%s\);"""
    % (", ".join(f'"{c}"' for c in SIDE_SPECS["row_time"][0]), r", (?:NULL|'([^']*)')" * 3)
)
_STRING_RE = re.compile(r"'([^']*(?:''[^']*)*)'(?!')")


def _encode_value(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, int):
        return str(val)
    text = str(val)
    if "\n" not in text and "\r" not in text:
        return "'" + text.replace("'", "''") + "'"
    parts: list[str] = []
    buf: list[str] = []
    for ch in text:
        if ch == "\n":
            if buf:
                parts.append("'" + "".join(buf).replace("'", "''") + "'")
                buf = []
            parts.append("char(10)")
        elif ch == "\r":
            if buf:
                parts.append("'" + "".join(buf).replace("'", "''") + "'")
                buf = []
            parts.append("char(13)")
        else:
            buf.append(ch)
    if buf or not parts:
        parts.append("'" + "".join(buf).replace("'", "''") + "'")
    return " || ".join(parts)


def _parse_values_expr(expr: str) -> list[Any]:
    """Parse a comma-separated VALUES expression supporting NULL, ints, strings, char(10)/char(13), ||."""
    values: list[Any] = []
    n = len(expr)
    i = 0

    def skip_ws() -> None:
        nonlocal i
        while i < n and expr[i] in " \t":
            i += 1

    while i < n:
        skip_ws()
        if i >= n:
            break
        # Parse one value (possibly concatenated with `||`).
        if expr.startswith("NULL", i) and (i + 4 == n or expr[i + 4] in ", \t"):
            values.append(None)
            i += 4
            skip_ws()
        elif expr[i] == "'" or expr.startswith("char(", i):
            chunks: list[str] = []
            while True:
                skip_ws()
                if i < n and expr[i] == "'":
                    literal = _STRING_RE.match(expr, i)
                    if literal is None:
                        raise ValueError("unterminated SQL string literal")
                    chunks.append(literal.group(1).replace("''", "'"))
                    i = literal.end()
                elif expr.startswith("char(10)", i):
                    chunks.append("\n")
                    i += len("char(10)")
                elif expr.startswith("char(13)", i):
                    chunks.append("\r")
                    i += len("char(13)")
                else:
                    raise ValueError(f"unexpected token in string concatenation at {i}")
                skip_ws()
                if expr.startswith("||", i):
                    i += 2
                    continue
                break
            values.append("".join(chunks))
        else:
            start = i
            while i < n and expr[i] not in ", \t":
                i += 1
            raw = expr[start:i]
            if re.match(r"^-?\d+$", raw):
                values.append(int(raw))
            else:
                raise ValueError(f"unexpected SQL literal at {start}")
            skip_ws()
        if i < n:
            if expr[i] == ",":
                i += 1
            else:
                raise ValueError(f"expected ',' at {i}")
    return values


def parse_line(line: str, expected_table: str) -> dict[str, Any]:
    """The row a line says. One write reads each line several times; the same text always says the same row."""
    return dict(_parsed_line(line, expected_table))


@lru_cache(maxsize=1 << 17)
def _parsed_line(line: str, expected_table: str) -> dict[str, Any]:
    m = _INSERT_RE.match(line)
    if not m:
        raise ValueError(NO_LINE)
    table, cols_raw, vals_raw = m.group(1), m.group(2), m.group(3)
    if table != expected_table:
        raise ValueError(f"the row is not one of table {expected_table!r}")
    cols = [c.strip().strip('"') for c in cols_raw.split(",")]
    vals = _parse_values_expr(vals_raw)
    if len(cols) != len(vals):
        raise ValueError(f"column/value count mismatch in {table}: {len(cols)} vs {len(vals)}")
    row: dict[str, Any] = {}
    for col, val in zip(cols, vals):
        if col in INT_COLUMNS and val is not None:
            try:
                val = int(val)
            except ValueError:
                raise ValueError(f"{col} is not a number") from None
        row[col] = val
    return row


_LOOKS = 40


def _lines(text: str) -> list[str]:
    """Split on newline only: form feed, U+2028 and friends belong to the stored text."""
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def _read_dump(path: Path) -> bytes:
    """A link could show a file of the user as if it were part of the KB."""
    from gungye_wiki.adapters.codec.compression import read_dump

    return read_dump(path)


def _new_or_changed(stored: Rows, rows: Rows) -> frozenset[RowKey]:
    found: set[RowKey] = set()
    for table in TABLE_ORDER:
        had = {row_pk_tuple(table, r): r for r in stored.table(table)}
        found |= {(table, pk) for r in rows.table(table) if had.get(pk := row_pk_tuple(table, r)) != r}
    return frozenset(found)


def _files(base: Path) -> dict[str, bytes]:
    return {name: _read_dump(path) for name, path in files_in(base).items()}


def _fingerprint(files: dict[str, bytes], tables: tuple[str, ...], dump_format: str) -> str:
    """What the living database says of the same files (`stamps.state_of`)."""
    if dump_format == "sqldump-6":  # a file for each type of item and relation beside those of the tables
        from gungye_wiki.adapters.codec import sqldump6

        return state_of_blobs({name: blob_of(data) for name, data in files.items() if sqldump6.is_sqldump6_table(table_of(name))})
    return state_of_blobs({name: blob_of(data) for name, data in files.items() if table_of(name) in tables})


def _parse_time(line: str) -> dict[str, Any]:
    m = _TIME_LINE.fullmatch(line)
    if m is None:
        return parse_line(line, "row_time")
    key, created, updated, said = m.groups()
    return {"row_key": key.replace("''", "'"), "created_at": created, "updated_at": updated, "said": said}


def _encoded(table: str, columns: tuple[str, ...], items: list[dict[str, Any]]) -> list[str]:
    def head(columns: tuple[str, ...]) -> str:
        return f'INSERT INTO "{table}" ({", ".join(f"{chr(34)}{c}{chr(34)}" for c in columns)}) VALUES ('

    if more := OPTIONAL_COLUMNS.get(table):  # before the last one, the number of the row, and only where the row has it
        each = [(*columns[:-1], *(c for c in more if r.get(c) is not None), columns[-1]) for r in items]
        return [f"{head(own)}{', '.join(_encode_value(r[c]) for c in own)});" for own, r in zip(each, items, strict=True)]
    plain = head(columns)
    return [f"{plain}{', '.join(_encode_value(r[c]) for c in columns)});" for r in items]


_MARK = f"'{RESERVED}"  # the line of such a row holds it in any case


def refuse_newer(table: str, row: dict[str, Any]) -> None:
    if needs_newer(table, row):
        raise ValueError(
            f"{path_of(table)} holds a link to another knowledge base, which needs a newer version of Gungye Wiki. "
            "Nothing was changed; update Gungye Wiki, then run this again"
        )


def _refuse_newer_rows(files: dict[str, bytes]) -> None:
    from gungye_wiki.adapters.codec import sqldump6

    is_six = sqldump6.has_sqldump6_files(files)
    parse = sqldump6.parse_insert if is_six else parse_line
    for name in (n for n, data in files.items() if table_of(n) in KIND_COLUMNS and _MARK.encode("ascii") in data):
        tbl = table_of(name)
        for line in _lines(files[name].decode("utf-8", errors="replace")):
            if _MARK in line and _INSERT_RE.match(line):
                refuse_newer(tbl, parse(line, tbl))


def _number(said: Any) -> int:
    """The `uid` of a line. The text is not repeated: what stands there need not be a number."""
    if said is None:
        raise ValueError(f"the line has no number ({UID}): a merge or a hand put it there")
    if isinstance(said, str):
        with suppress(ValueError):
            return tsid.from_text(said)
    raise ValueError(f"{UID} is no number of 13 letters")


def _each_once_numbered(name: str, rows: list[dict[str, Any]], numbers: dict[int, int]) -> list[dict[str, Any]]:
    """The lines of a file whose rows have numbers, after git has joined two branches: every row once.

    `numbers`: id() of a row -> its number; the numbers of the rows that are returned are added to it."""
    once, uids = settle_lines(table_of(name), rows, [numbers[id(row)] for row in rows], name)
    numbers.update((id(row), uid) for row, uid in zip(once, uids, strict=True))
    return once


def _look_at_text(row: dict[str, Any], local: tuple[str, ...]) -> None:
    """`local`: the columns that the format keeps out of the files. They are None in the row then."""
    from gungye_wiki.adapters.store.dump_lines import HOLDS_TEXT, NO_TEXT

    if not local and row.get("text", "") is None:
        raise ValueError(NO_TEXT)
    if not local and "text" not in row:
        raise ValueError(f"{NO_TEXT}, as in the files of a newer format. If a move was stopped, this finishes it: "
                         "uv run scripts/migrate.py --format --kb <dir>")
    if any(column in row for column in local):
        raise ValueError(HOLDS_TEXT)
    row.update(dict.fromkeys(local))


@dataclass(frozen=True)
class _Reading:
    """How the lines are read. `apart` and `forget` are for the files of another KB: a number is taken out where there is one, and dropped."""

    strict: bool
    apart: bool
    forget: bool
    numbered: bool
    dump_format: str
    errors: list[str]

    def refuse(self, said: str, cause: ValueError | None = None) -> None:
        if self.strict:
            raise DumpFormatError(said) from cause
        self.errors.append(said)

    def row(self, name: str, line: str) -> tuple[dict[str, Any], int | None]:
        """The row of one line and its number, or ValueError."""
        table = table_of(name)
        if not line:
            raise ValueError("blank line not allowed in dump")
        row = _parse_time(line) if table == "row_time" else parse_line(line, table)
        said, number = None, None
        if table != "row_time" and (self.apart or self.forget or self.numbered):
            said = row.pop(UID, None)
            number = None if self.apart or self.forget else _number(said)
        if table == "chunk" and not (self.apart or self.forget):
            _look_at_text(row, local_columns(self.dump_format, table))
        if table == "edge" and relation_values.COLUMN in row and not (self.apart or self.forget):
            if self.dump_format not in relation_values.VALUES_OF_RELATIONS:
                raise ValueError(relation_values.NOT_HERE)
            if row[relation_values.COLUMN] in (None, "", "{}"):
                raise ValueError(relation_values.NO_VALUES)
        own = {"note": note_problem, deleted.TABLE: deleted.line_problem}.get(table, lambda _: "")
        if table in SIDE_SPECS and (problem := line_problem(table, row) or own(row)):
            raise ValueError(problem)
        if not self.apart and (place := file_of_row(table, row, digits_of(name))) != name:
            raise ValueError(f"the row belongs in {path_of(place)}: a merge or a hand put it here")
        if number is not None and table == deleted.TABLE:
            row[UID] = said
        return row, number

    def file(self, name: str, data: bytes) -> tuple[list[dict[str, Any]], dict[int, int]]:
        """The rows of one file, and id() of a row -> its number: a row keeps it when the lines are put in order."""
        table = table_of(name)
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        if text and not text.endswith("\n"):
            self.errors.append(f"{path_of(name)}: missing trailing newline")
        rows: list[dict[str, Any]] = []
        numbers: dict[int, int] = {}
        order, unsorted = LineOrder(table), False
        for lineno, line in enumerate(_lines(text), start=1):
            try:
                row, number = self.row(name, line)
            except ValueError as exc:
                self.refuse(f"{path_of(name)}:{lineno}: {exc}", exc)
                continue
            if number is not None and table in TABLE_SPECS:
                numbers[id(row)] = number
            if not self.apart:
                refuse_newer(table, row)
            rows.append(row)
            if table in SIDE_SPECS:
                continue  # git may have joined the lines of two sides
            if said := order.fault(rows):
                self.errors.append(f"{path_of(name)}:{lineno}: {said}")
                unsorted = True
        if self.strict and unsorted and not self.apart:  # sorted lines cannot hold a row twice
            try:
                rows = _each_once_numbered(name, rows, numbers) if self.numbered else each_once(table, rows, name)
            except ValueError as exc:
                raise DumpFormatError(str(exc)) from exc
        return rows, numbers


def _parse_files(
    files: dict[str, bytes], known: tuple[str, ...], *, strict: bool, apart: bool = False,
    uids: dict[str, list[int]] | None = None, forget: bool = False, dump_format: str = DEFAULT_FORMAT, merging: bool = False,
    kb_dir: Path | None = None,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Rows per table and the format errors. `strict` raises on a line that is not a row, and on a table that is not whole.

    `uids`: the format gives each line a number, which is taken out of the row and put here: for each table of TABLE_SPECS a list
    beside its rows. A line of `deleted_row` keeps its own, for it is carried on as it is. `apart` and `forget`: see `_Reading`; what is
    apart can be in the middle of a write, so its files need not fit together.
    """
    if dump_format == "sqldump-6":
        from gungye_wiki.adapters.codec import sqldump6

        return sqldump6.parse_files(files, strict=strict, apart=apart, forget=forget, uids=uids, kb_dir=kb_dir)
    if strict and not (apart or forget):
        from gungye_wiki.adapters.codec import sqldump6

        if sqldump6.has_sqldump6_files(files):
            raise ValueError(
                f"the files are in sqldump-6, a newer format than {dump_format} in kb.toml. "
                "If a move was stopped, this finishes it: uv run scripts/migrate.py --format --kb <dir>"
            )
    tables: dict[str, list[dict[str, Any]]] = {}
    reading = _Reading(strict, apart, forget, uids is not None, dump_format, errors := [])
    for table, names in by_table(files).items():
        if table not in known:
            errors.append(f"unknown dump table file: {path_of(names[0])}")
            if strict:
                if table in SIDE_SPECS:
                    raise ValueError(
                        f"{errors[-1]}: it belongs to the format sqldump-3 and kb.toml names an older one. Take kb.toml from git, "
                        "or, when the move to that format was undone, take this file away"
                    )
                raise ValueError(f"{errors[-1]} (written by a newer version? update Gungye Wiki; the file stays as it is)")
            continue
        if not apart and (problem := fault(table, names, dump_format, merging=merging)):
            reading.refuse(problem)
        numbers: dict[int, int] = {}
        rows = tables[table] = []
        for name in names:
            some, own = reading.file(name, files[name])
            rows += some
            numbers |= own
        if len(names) > 1 and not apart:
            rows.sort(key=lambda row: in_order(table, row))
        if uids is not None and table in TABLE_SPECS:
            uids[table] = [numbers[id(row)] for row in rows]
    if strict and uids is not None and not apart:  # two rows can have one number also where every line is in its place
        errors += drop_old_places(tables, uids) + one_row_each(tables, uids)  # this order: one that goes takes no number
    return tables, errors if any(rows for table, rows in tables.items() if table not in SIDE_SPECS) else ["empty input"]


def _table_of_file(name: str) -> str:
    """The table whose rows a file holds a part of. `sqldump-6` keeps the values of a row in more files than one,
    `node_function` and `evidence_anchor` among them; the names of the tables themselves come first: `chunk_node` is no part of `chunk`."""
    table = table_of(name)
    if table in TABLE_SPECS:
        return table
    return next((whole for whole in (deleted.TABLE, *TABLE_SPECS) if table.startswith(f"{whole}_")), table)


def _parse_apart(files: dict[str, bytes], six: bool) -> dict[str, list[dict[str, Any]]]:
    """The rows of another KB, whatever its format is. `six`: all its files are those of `sqldump-6`."""
    from gungye_wiki.adapters.codec import sqldump6

    if six:
        tables = sqldump6.parse_files(files, strict=True, apart=True)[0]
    else:
        tables = _parse_files(files, (*TABLE_SPECS, *SIDE_SPECS), strict=True, apart=True, dump_format="sqldump-5")[0]
    known = {table: rows for table, rows in tables.items() if table not in SIDE_SPECS}
    for _, held in Deletions(tables.get(deleted.TABLE, ())).held():  # what it deleted it still does not want to be told
        for table, rows in held.items():
            known.setdefault(table, []).extend(rows)
    return known


def _waiting(journal: Path) -> dict[str, bytes]:
    """The files of a committed write that are not in place yet. Without the lock they can go while they are read."""
    return {name: _read_dump(path) for name, path in staged_in(journal).items() if path.is_file()}


def _without_lock(base: Path, dump_format: str = "") -> Apart:
    """The files of one moment, and those of a committed write that still wait then."""
    journal = _journal_dir(base)

    def moment() -> Moment[list[str]]:
        return Moment(_is_plain(journal / "COMMIT") and not is_link(journal), list(files_in(base)))

    def read(now: Moment[list[str]]) -> Apart:
        # What waits comes first: a file that moves into place in between is then read there.
        waiting = _waiting(journal) if now.waits else {}
        files = _files(base)
        if not now.waits:  # else the files are those of before and of after the write
            refuse_faults(files, dump_format, merging=merge_is_open(base))
        return Apart(files, waiting)

    try:
        return settled(moment, read, (FileNotFoundError, PermissionError, NotWhole), looks=_LOOKS, pause=0.05)
    except Unsettled:
        raise ValueError(f"another session is writing into {base.parent}; run this again") from None


@dataclass(frozen=True)
class Beside:
    """What a write leaves beside the rows. `gone`: the lines of `deleted_row`, None where they are those of before."""

    uids: dict[Any, int]
    gone: list[dict[str, Any]] | None
    notes: dict[str, str]
    times: dict[str, dict[str, Any]]


def side_rows(beside: Beside, state: DumpState) -> dict[str, list[tuple[dict[str, Any], str]]]:
    """The rows of deletions and notes with their lines, where this write changes them."""
    rows = {}
    if beside.gone is not None:
        rows[deleted.TABLE] = beside.gone
    if beside.notes != state.notes:
        rows["note"] = [{**n, UID: tsid.to_text(note_number(n))} for n in note_lines(beside.notes)]
    return {table: list(zip(items, _encoded(table, (*SIDE_SPECS[table][0], UID), items), strict=True)) for table, items in rows.items()}


@dataclass(frozen=True)
class Apart:
    """The files of a KB that is not the one in use, all read once: the mark names just the rows that are taken from them.

    A committed write that waits to be moved into place is read as well, so a table can hold the
    old and the new version of a row.
    """

    base: dict[str, bytes]
    waiting: dict[str, bytes]
    _six: list[bool] = field(default_factory=list, repr=False, compare=False, hash=False)

    def _is_six(self) -> bool:
        if not self._six:
            from gungye_wiki.adapters.codec import sqldump6

            self._six.append(any(sqldump6.has_sqldump6_files(files) for files in (self.base, self.waiting)))
        return self._six[0]

    def mark(self) -> str:
        """The fingerprint of the files, and of those that wait where there are any."""
        return " ".join(state_of_blobs({table: blob_of(data) for table, data in part.items()}) for part in (self.base, self.waiting) if part or part is self.base)

    def rows(self, *only: str) -> dict[str, list[dict[str, Any]]]:
        """The rows of all tables, or of these: what was deleted from them is among them."""
        def wanted(files: dict[str, bytes]) -> dict[str, bytes]:
            return {name: data for name, data in files.items() if _table_of_file(name) in (*only, deleted.TABLE)} if only else files

        # told by all files: those of one table need not show which format they are of
        six = self._is_six()
        tables = _parse_apart(wanted(self.base), six)
        for table, rows in _parse_apart(wanted(self.waiting), six).items():
            tables.setdefault(table, []).extend(rows)
        return tables


def files_apart(kb_dir: Path) -> Apart:
    """Without a trace in that KB: no lock, nothing finished."""
    for name in ("dumps", ".state"):
        refuse_kb_link(kb_dir, name)
    base = kb_dir / "dumps"
    if not base.is_dir():
        raise ValueError(f"{base} is not there")
    return _without_lock(base)


def rows_in(files: dict[str, bytes], known: tuple[str, ...], dump_format: str = DEFAULT_FORMAT) -> dict[str, list[dict[str, Any]]]:
    """The rows of another KB that these files hold, without their numbers, or ValueError for anything a write of this program
    would not have left."""
    tables, errors = _parse_files(files, known, strict=True, forget=True, dump_format=dump_format)  # the formats that `known` can be of differ in numbers
    if errors:
        raise ValueError(errors[0])
    return tables


def state_in(base: Path, files: dict[str, bytes], known: tuple[str, ...], dump_format: str = DEFAULT_FORMAT) -> DumpState:
    """What all files of the folder `base` say together, read under one lock. A row that a deletion hides stands beside the others."""
    from gungye_wiki.adapters.codec.compression import decode

    if dump_format == "sqldump-6":
        files = {name: decode(data, name) for name, data in files.items()}
    numbers: dict[str, list[int]] = {}
    tables, errors = _parse_files(
        files, known, strict=True, uids=numbers, dump_format=dump_format, merging=merge_is_open(base), kb_dir=base.resolve().parent,
    )
    uids = {key_of(table, row): uid for table, items in numbers.items() for row, uid in zip(tables[table], items, strict=True)}
    times, notes, lines = by_key(tables.pop("row_time", ())), noticed(tables.pop("note", ())), tables.pop(deleted.TABLE, ())
    rows, hidden = deleted.without_deleted(base, Rows(tables), lines)
    return DumpState(rows, _fingerprint(files, known, dump_format), errors, times, notes, uids=uids, **hidden)


class SqlDumpCodec:
    name = "sqldump"
    document_cache = None
    document_pack: Pack | None = None
    restore_documents = None

    def indexed_local_documents(self, rows: Rows) -> set[str]:
        return set()

    def __init__(
        self, dump_format: str = DEFAULT_FORMAT, guard: Guard | None = None, clock: Clock | None = None,
        first: RowsFirst | None = None, attach: Attach | None = None, session: str = "", older: OlderReaders | None = None,
    ) -> None:
        """`guard` names the rows that would tell of another KB what this one may not say; `clock` gives the
        times of the rows, which only a write sets. `first` refuses rows that break a rule before the files are written. `attach` adds the rows that follow from others, such as keywords.
        `session`: the AI session that this program runs in, as `who_wrote.sealed` gives it.
        `older`: stops a write that older versions could not read; None where that is allowed."""
        self._first, self._attach, self.older_readers = first, attach, older
        self.tables, self.dump_format = DUMP_FORMATS[dump_format], dump_format
        self._clock = clock or SystemClock()
        self._guard = guard
        self._session = session if dump_format in SESSIONS else ""
        self.masked: dict[RowKey, Refusal] = {}  # rows that a write of this program wrote without a value: told, never a refusal

    @property
    def attaches(self) -> bool:
        """Whether rows are added that follow from others, whatever stands around the changed ones."""
        return self._attach is not None

    def checked_by(self, first: RowsFirst | None) -> SqlDumpCodec:
        """This codec for rows that keep the rules of another pack than the one it was made for."""
        other = copy.copy(self)
        other._first = first
        return other

    @contextmanager
    def locked(self, dump_dir: str) -> Iterator[bool]:
        """Alone with the dumps for one read-modify-write (reentrant per thread). Whether this call took the lock."""
        base = Path(dump_dir).resolve()
        with state_lock(base.parent) as taken:
            if taken:
                _recover(base, self.tables)
            yield taken

    @contextmanager
    def reading(self, dump_dir: str) -> Iterator[None]:
        """The dumps as one write left them. Readers do not wait for each other."""
        base = Path(dump_dir).resolve()
        with state_lock(base.parent, shared=True):
            # Nobody writes now, so a journal here is one of a command that was cut off.
            if not _journal_dir(base).is_dir():
                yield
                return
        with self.locked(dump_dir):
            yield

    def refuse_newer(self, dump_dir: str) -> None:
        """Raise ValueError for rows that only a later version understands, before a command does anything.

        Only lines that can be one are parsed, so that it costs no second reading of a large KB.
        """
        if Path(dump_dir).is_dir():
            with self.reading(dump_dir):
                files = _files(Path(dump_dir))
            _refuse_newer_rows(files)

    def steps(self, dump_dir: str) -> dict[str, str]:
        """Number and hash of each change of the pack that is in the dumps. Raises ValueError where a later version wrote.

        For who looks at a KB and must leave nothing behind: it takes no lock, because that makes a file.
        """
        files = _without_lock(Path(dump_dir), self.dump_format).base
        if self.dump_format == "sqldump-6":
            from gungye_wiki.adapters.codec import sqldump6

            if unknown := sorted(t for t in map(table_of, files) if not sqldump6.is_sqldump6_table(t)):
                raise ValueError(f"unknown dump table file: {', '.join(unknown)}")
        elif unknown := sorted(set(map(table_of, files)) - set(self.tables)):
            raise ValueError(f"unknown dump table file: {', '.join(unknown)}")
        _refuse_newer_rows(files)
        table = "schema_migration"
        rows = [parse_line(line, table) for name, data in files.items() if table_of(name) == table for line in _lines(data.decode("utf-8")) if line]
        return {str(r["version"]): str(r["sha256"]) for r in rows}

    def parse_table(self, table: str, text: str) -> list[dict[str, Any]]:
        """Rows of one table file's content, such as an earlier version from git."""
        rows = [parse_line(line, table) for line in _lines(text) if line]
        if table != deleted.TABLE:  # a line of a deletion is compared whole with what `state_in` gives, its number included
            for row in rows:
                row.pop(UID, None)
        return rows

    def ruled(
        self, state: DumpState, rows: Rows, by_hand: Collection[RowKey] = (), moved: Mapping[str, Collection[str]] | None = None,
        deletions: Deletions | None = None, kept: dict[RowKey, Refusal] | None = None,
    ) -> tuple[Rows, tuple[Refusal, ...], Deletions]:
        """(the rows as the rules of a write leave them, what they refuse, the deletions then). `kept`: as `refuse_rows` takes it."""
        if self.dump_format not in relation_values.VALUES_OF_RELATIONS and any(relation_values.COLUMN in edge for edge in rows.table("edge")):
            raise ValueError(relation_values.MOVE)
        if deletions is None:
            deletions = self.settled(state)
        if self._attach is not None:  # before the deletions are looked at: what a person deleted is not attached again
            rows = self._attach(state.rows, rows, _new_or_changed(state.rows, rows))
        rows, refused = self.screen(not_deleted(rows, deletions, by_hand), state.rows, by_hand, kept)
        if former_names.TABLE in self.tables:  # after the screen: only the nodes that are written have former names
            rows = former_names.settled(rows, moved or {})
        return rows, refused, deletions.gone_with(state.rows, rows, as_text(self._clock.now()))  # a row that goes is kept in a line

    def beside(
        self, state: DumpState, rows: Rows, deletions: Deletions, moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None, seen: Seen = Seen(),
    ) -> Beside:
        """The numbers of the rows that `ruled` gave, and all that is told of them elsewhere."""
        if foreign := [t for t, count in rows.counts().items() if count and t not in self.tables]:
            raise ValueError(f"the format of this KB has no table for {', '.join(foreign)}; nothing was written")
        held = [(t, row, tsid.from_text(uid) if uid else None) for t, row, uid in state.deletions.numbered()]
        ids = RowIds(self._clock, {*state.uids.values(), *(uid for _, _, uid in held if uid is not None)})
        uids = assign(rows, state.rows, state.uids, ids, moved, held)
        if self.dump_format in SESSIONS:
            deletions = deletions.with_who(state.deletions, lambda key: agreed(who_of(line["said"]) for line in state.times.get(key, ())))
        lines = deletions.with_uids(
            lambda table, row: None if (uid := state.uids.get(key_of(table, row))) is None else tsid.to_text(uid)).lines()
        now = self._clock.now()
        return Beside(
            uids,
            None if lines == state.deletions.lines() else [{**line, UID: line.get(UID) or tsid.to_text(ids.new())} for line in lines],  # a line without a number is new
            notes_after(state.notes, state.rows, rows, seen, now), stamp(state.rows, rows, state.times, now, moved, restored, passages=self.dump_format in DATES_OF_PASSAGES,
                                                                           session=self._session, back=state.deletions.who_wrote(restored or ())))

    def look_at_new(self, stored: Rows, rows: Rows) -> None:
        """RowsRefused when a new or changed row is wrong by itself; nothing is asked where the codec has no rules."""
        if self._first is not None:
            self._first.look(stored, rows)

    def refuse_new_faults(self, stored: Rows, rows: Rows) -> None:
        """RowsRefused: a fault that the stored rows do not have. One of before stops no write: it may be the one that repairs another."""
        if self._first is not None:
            self._first(stored, rows)

    def settled(self, state: DumpState, more: Mapping[str, Content] | None = None) -> Deletions:
        """The deletions with what a merge has brought beside them, as the next write leaves them."""
        return deleted.moved_in(state, self._clock, more)

    def screen(
        self, rows: Rows, stored: Rows, by_hand: Collection[RowKey] = (), kept: dict[RowKey, Refusal] | None = None,
    ) -> tuple[Rows, tuple[Refusal, ...]]:
        """What a write would keep of `rows`, and what it would refuse."""
        return refuse_rows(rows, stored, self._guard(rows, stored, by_hand) if self._guard else None, kept)

    def check_format(self, dump_dir: str) -> list[str]:
        base = Path(dump_dir)
        return (
            _parse_files(
                _files(base), self.tables, strict=False, uids={}, dump_format=self.dump_format,
                merging=merge_is_open(base), kb_dir=base.resolve().parent,
            )[1]
            if base.is_dir() else ["empty input"]
        )

    def fingerprint(self, dump_dir: str) -> str:
        base = Path(dump_dir)
        if not base.is_dir():
            refuse_gone(base, self.tables)
            return _fingerprint({}, self.tables, self.dump_format)
        with self.reading(dump_dir):
            files = _files(base)
            refuse_gone(base, self.tables, files)
            return _fingerprint(files, self.tables, self.dump_format)
