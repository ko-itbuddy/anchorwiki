"""Pure-Python canonical single-line SQL dump codec (`dumps/<table>.sql`)."""

from __future__ import annotations

import copy
import hashlib
import os
import re
import shutil
import time
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from kagkit.adapters.clock import SystemClock
from kagkit.adapters.codec import deletions as deleted, units
from kagkit.adapters.row_ids import RowIds
from kagkit.adapters.state_lock import state_lock
from kagkit.adapters.vcs.inside import refuse_kb_link
from kagkit.adapters.vcs.state_folder import refuse_unknown_journal
from kagkit.domain import former_names, tsid
from kagkit.domain.disclosure import KIND_COLUMNS, RESERVED, Guard, RowKey, needs_newer
from kagkit.domain.joined_lines import each_once
from kagkit.domain.model import (
    TABLE_ORDER,
    DUMP_FORMATS,
    DumpFormatError,
    INT_COLUMNS,
    SIDE_SPECS,
    TABLE_SPECS,
    DumpState,
    Rows,
    row_pk_tuple,
)
from kagkit.domain.record_date import RecordDate, RowTimes, all_times, record_dates
from kagkit.domain.redaction import Refusal, refuse_rows
from kagkit.domain.removal import Content, Deletions
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.row_uids import COLUMN as UID, assign, drop_old_places, key_of, one_row_each, settle_lines
from kagkit.domain.row_time import SINCE, as_text, by_key, line_problem, lines_from_history, stamp
from kagkit.domain.stale_note import Seen, note_lines, note_problem, noticed, notes_after
from kagkit.domain.validator import check_referential_integrity
from kagkit.ports.protocols import Attach, Clock, RowsFirst
from kagkit.ports.rows import Change, Look

_INSERT_RE = re.compile(
    r'^INSERT INTO "([a-z_]+)" \(([^)]+)\) VALUES \((.*)\);$'
)


# A line of `row_time` as `write` makes most of them: read at once, for there is one for every row.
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
        raise ValueError("line is not canonical single-line INSERT")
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


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


_LOOKS = 40


def _journal_dir(base: Path) -> Path:
    return base.parent / ".state" / "dumps-journal"


def _recover(base: Path, tables: tuple[str, ...], *, own: bool = False) -> None:
    """Finish a committed write, or throw away one that never committed. Caller holds the lock.

    `own` is for the write that this process has just staged; any other has to be from this machine."""
    dump_files = {f"{table}.sql" for table in tables}
    journal = _journal_dir(base)
    if not journal.is_dir():
        return
    commit = journal / "COMMIT"
    names = commit.read_text(encoding="utf-8").split() if _is_plain(commit) else []
    # All of it is looked at before anything moves: a KB from someone else can bring a journal.
    found = list(journal.iterdir())
    if not (
        all(_is_plain(path) for path in found)
        and {path.name for path in found} <= dump_files | {"COMMIT", "COMMIT.tmp"}
        and dump_files.issuperset(names)
    ):
        raise ValueError(
            f"{journal} is not what this program writes (a name that is no dump file, or a link); "
            "nothing was moved. If you do not know where it comes from, delete that folder"
        )
    if names and not own:
        refuse_unknown_journal(base.parent)
    for name in names:
        if (journal / name).is_file():
            os.replace(journal / name, base / name)
    shutil.rmtree(journal)


def _lines(text: str) -> list[str]:
    """Split on newline only: form feed, U+2028 and friends belong to the stored text."""
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


def _is_plain(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


def _read_dump(path: Path) -> bytes:
    """A link could show a file of the user as if it were part of the KB."""
    if path.is_symlink():
        raise ValueError(f"{path.name} is a link; a dump must be a file of its own")
    return path.read_bytes()


def _new_or_changed(stored: Rows, rows: Rows) -> frozenset[RowKey]:
    found: set[RowKey] = set()
    for table in TABLE_ORDER:
        had = {row_pk_tuple(table, r): r for r in stored.table(table)}
        found |= {(table, pk) for r in rows.table(table) if had.get(pk := row_pk_tuple(table, r)) != r}
    return frozenset(found)


def _files(base: Path) -> dict[str, bytes]:
    return {path.stem: _read_dump(path) for path in sorted(base.glob("*.sql")) if path.is_file()}


def _fingerprint(files: dict[str, bytes], tables: tuple[str, ...]) -> str:
    h = hashlib.sha256()
    h.update(b"sqldump\n")
    for table in tables:
        if table == former_names.TABLE and not files.get(table):
            continue  # a wiki without former names is the same wiki with or without a file for them
        h.update(table.encode("utf-8"))
        h.update(b"\0")
        h.update(files.get(table, b"").replace(b"\r\n", b"\n"))
        h.update(b"\0")
    return h.hexdigest()


def _parse_time(line: str) -> dict[str, Any]:
    m = _TIME_LINE.fullmatch(line)
    if m is None:
        return parse_line(line, "row_time")
    key, created, updated, said = m.groups()
    return {"row_key": key.replace("''", "'"), "created_at": created, "updated_at": updated, "said": said}


_FIRST_VALUE = re.compile(rb"^INSERT INTO \"[a-z_]+\" \([^)\n]*\) VALUES \('((?:[^'\n]|'')*)'.*$", re.M)


def _lines_of(data: bytes, first_values: Collection[str]) -> bytes:
    """The lines whose first value is one of these: parsing a large file for a few rows takes long."""
    wanted = {v.replace("'", "''").encode("utf-8") for v in first_values}
    return b"\n".join(m[0] for m in _FIRST_VALUE.finditer(data.replace(b"\r\n", b"\n")) if m[1] in wanted)


def _encoded(table: str, columns: tuple[str, ...], items: list[dict[str, Any]]) -> list[str]:
    head = f'INSERT INTO "{table}" ({", ".join(f"{chr(34)}{c}{chr(34)}" for c in columns)}) VALUES ('
    return [f"{head}{', '.join(_encode_value(r[c]) for c in columns)});" for r in items]


def _lines_file(table: str, items: list[dict[str, Any]], *more: str) -> bytes:
    """`more`: columns after those of the table."""
    return "".join(f"{line}\n" for line in _encoded(table, (*SIDE_SPECS[table][0], *more), items)).encode("utf-8")


def _times_file(times: Mapping[str, dict[str, Any]]) -> bytes:
    return _lines_file("row_time", [times[key] for key in sorted(times)])


_MARK = f"'{RESERVED}"  # the line of such a row holds it in any case


def _refuse_newer(table: str, row: dict[str, Any]) -> None:
    if needs_newer(table, row):
        raise ValueError(
            f"{table}.sql holds a link to another knowledge base, which needs a newer version of AnchorWiki. "
            "Nothing was changed; update AnchorWiki, then run this again"
        )


def _refuse_newer_rows(files: dict[str, bytes]) -> None:
    for table in (t for t in KIND_COLUMNS if _MARK.encode("ascii") in files.get(t, b"")):
        for line in _lines(files[table].decode("utf-8", errors="replace")):
            if _MARK in line and _INSERT_RE.match(line):
                _refuse_newer(table, parse_line(line, table))


def _number(said: Any) -> int:
    """The `uid` of a line. The text is not repeated: what stands there need not be a number."""
    if said is None:
        raise ValueError(f"the line has no number ({UID}): a merge or a hand put it there")
    if isinstance(said, str):
        with suppress(ValueError):
            return tsid.from_text(said)
    raise ValueError(f"{UID} is no number of 13 letters")


def _each_once_numbered(table: str, rows: list[dict[str, Any]], numbers: dict[int, int]) -> list[dict[str, Any]]:
    """The lines of a file whose rows have numbers, after git has joined two branches: every row once.

    `numbers`: id() of a row -> its number; the numbers of the rows that are returned are added to it."""
    once, uids = settle_lines(table, rows, [numbers[id(row)] for row in rows])
    numbers.update((id(row), uid) for row, uid in zip(once, uids, strict=True))
    return once


def _parse_files(
    files: dict[str, bytes], known: tuple[str, ...], *, strict: bool, apart: bool = False,
    uids: dict[str, list[int]] | None = None, forget: bool = False,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """Rows per table and the format errors. `strict` raises on a line that is not a row.

    `uids`: the format gives each line a number, which is taken out of the row and put here: for each table of TABLE_SPECS a list
    beside its rows. A line of `deleted_row` keeps its own, for it is carried on as it is. `apart` and `forget` are for the files
    of another KB: a number is taken out where there is one, and dropped.
    """
    tables: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    for table, data in files.items():
        if table not in known:
            errors.append(f"unknown dump table file: {table}.sql")
            if strict:
                if table in SIDE_SPECS:
                    raise ValueError(
                        f"{errors[-1]}: it belongs to the format sqldump-3 and kb.toml names an older one. Take kb.toml from git, "
                        "or, when the move to that format was undone, take this file away"
                    )
                raise ValueError(f"{errors[-1]} (written by a newer version? update AnchorWiki; the file stays as it is)")
            continue
        text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
        if text and not text.endswith("\n"):
            errors.append(f"{table}.sql: missing trailing newline")
        rows = tables[table] = []
        numbers: dict[int, int] = {}  # id() of a row -> its number: a row keeps it when the lines are put in order
        previous: tuple[Any, ...] | None = None
        unsorted = False
        for lineno, line in enumerate(_lines(text), start=1):
            try:
                if not line:
                    raise ValueError("blank line not allowed in dump")
                row = _parse_time(line) if table == "row_time" else parse_line(line, table)
                said, number = None, None
                if table != "row_time" and (apart or forget or uids is not None):
                    said = row.pop(UID, None)
                    number = None if apart or forget else _number(said)
                own = {"note": note_problem, deleted.TABLE: deleted.line_problem}.get(table, lambda _: "")
                if table in SIDE_SPECS and (problem := line_problem(table, row) or own(row)):
                    raise ValueError(problem)
                if number is not None and table == deleted.TABLE:
                    row[UID] = said
                elif number is not None and table in TABLE_SPECS:
                    numbers[id(row)] = number
            except ValueError as exc:
                if strict:
                    raise DumpFormatError(f"{table}.sql:{lineno}: {exc}") from exc
                errors.append(f"{table}.sql:{lineno}: {exc}")
                continue
            if not apart:
                _refuse_newer(table, row)
            rows.append(row)
            if table in SIDE_SPECS:
                continue  # git may have joined the lines of two sides
            key = row_pk_tuple(table, row)
            if previous is not None and key <= previous:
                errors.append(f"{table}.sql:{lineno}: rows not strictly sorted by PK; the next command that writes puts them in order")
                unsorted = True
            previous = key
        if strict and unsorted and not apart:  # sorted lines cannot hold a row twice
            try:
                tables[table] = each_once(table, rows) if uids is None else _each_once_numbered(table, rows, numbers)
            except ValueError as exc:
                raise DumpFormatError(str(exc)) from exc
        if uids is not None and table in TABLE_SPECS:
            uids[table] = [numbers[id(row)] for row in tables[table]]
    if strict and uids is not None and not apart:  # two rows can have one number also where every line is in its place
        errors += drop_old_places(tables, uids) + one_row_each(tables, uids)  # this order: one that goes takes no number
    return tables, errors if any(rows for table, rows in tables.items() if table not in SIDE_SPECS) else ["empty input"]


def _parse_apart(files: dict[str, bytes]) -> dict[str, list[dict[str, Any]]]:
    """The rows of another KB, whatever its format is."""
    tables = _parse_files(files, (*TABLE_SPECS, *SIDE_SPECS), strict=True, apart=True)[0]
    known = {table: rows for table, rows in tables.items() if table not in SIDE_SPECS}
    for _, held in Deletions(tables.get(deleted.TABLE, ())).held():  # what it deleted it still does not want to be told
        for table, rows in held.items():
            known.setdefault(table, []).extend(rows)
    return known


def _waiting(journal: Path) -> dict[str, bytes]:
    """The files of a committed write that are not in place yet. Without the lock they can go while they are read."""
    for _ in range(_LOOKS):
        try:
            return _files(journal) if _is_plain(journal / "COMMIT") and not journal.is_symlink() else {}
        except FileNotFoundError:
            time.sleep(0.05)
    raise ValueError(f"another session is writing into {journal.parent.parent}; run this again")


@dataclass(frozen=True)
class Apart:
    """The files of a KB that is not the one in use, all read once: the mark names just the rows that are taken from them.

    A committed write that waits to be moved into place is read as well, so a table can hold the
    old and the new version of a row.
    """

    base: dict[str, bytes]
    waiting: dict[str, bytes]

    def mark(self) -> str:
        told = hashlib.sha256()
        for part in (self.waiting, self.base):
            for table, data in part.items():
                told.update(f"{table}\0{hashlib.sha256(data).hexdigest()}\0".encode())
            told.update(b"\0")
        return told.hexdigest()

    def rows(self, *only: str) -> dict[str, list[dict[str, Any]]]:
        """The rows of all tables, or of these: what was deleted from them is among them."""
        def wanted(files: dict[str, bytes]) -> dict[str, bytes]:
            return {t: data for t, data in files.items() if t in (*only, deleted.TABLE)} if only else files

        tables = _parse_apart(wanted(self.base))
        for table, rows in _parse_apart(wanted(self.waiting)).items():
            tables.setdefault(table, []).extend(rows)
        return tables


def files_apart(kb_dir: Path) -> Apart:
    """Without a trace in that KB: no lock, nothing finished."""
    for name in ("dumps", ".state"):
        refuse_kb_link(kb_dir, name)
    base = kb_dir / "dumps"
    if not base.is_dir():
        raise ValueError(f"{base} is not there")
    # What waits comes first: a file that moves into place in between is then read there.
    waiting = _waiting(_journal_dir(base))
    return Apart(_files(base), waiting)


def read_apart(kb_dir: Path) -> dict[str, list[dict[str, Any]]]:
    return files_apart(kb_dir).rows()


def rows_in(files: dict[str, bytes], known: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
    """The rows of another KB that these files hold, without their numbers, or ValueError for anything a write of this program
    would not have left."""
    tables, errors = _parse_files(files, known, strict=True, forget=True)  # the formats that `known` can be of differ in numbers
    if errors:
        raise ValueError(errors[0])
    return tables


Known = tuple[Rows, dict[Any, int], RowTimes]  # rows, their numbers, their times


def _tells_all(base: Path, files: dict[str, bytes]) -> bool:
    """Whether the fingerprint of these files names one state of the rows, and no row is left out of the database.

    Links to other KBs are left out of it, and which ids a deletion hides can also stand in a file beside the dumps."""
    if any(_MARK.encode("ascii") in files.get(table, b"") for table in KIND_COLUMNS):
        return False
    return not files.get(deleted.TABLE) or next(base.resolve().parent.glob("id-migration-*.json"), None) is None


class SqlDumpCodec:
    name = "sqldump"

    def __init__(
        self, dump_format: str = "sqldump-4", guard: Guard | None = None, clock: Clock | None = None,
        first: RowsFirst | None = None, attach: Attach | None = None,
    ) -> None:
        """`guard` names the rows that would tell of another KB what this one may not say; `clock` gives the
        times of the rows, which only a write sets. `first` takes the rows of a write into the database before the files are
        written, and refuses those that break a rule. `attach` adds the rows that follow from others, such as keywords."""
        self._first, self._attach = first, attach
        self.tables = DUMP_FORMATS[dump_format]
        self._clock = clock or SystemClock()
        self._guard = guard

    def checked_by(self, first: RowsFirst | None) -> SqlDumpCodec:
        """This codec for rows that keep the rules of another pack than the one it was made for."""
        other = copy.copy(self)
        other._first = first
        return other

    @contextmanager
    def locked(self, dump_dir: str) -> Iterator[None]:
        """Alone with the dumps for one read-modify-write (reentrant per thread)."""
        base = Path(dump_dir).resolve()
        with state_lock(base.parent) as taken:
            if taken:
                _recover(base, self.tables)
            yield

    @contextmanager
    def _reading(self, dump_dir: str) -> Iterator[None]:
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
            with self._reading(dump_dir):
                files = _files(Path(dump_dir))
            _refuse_newer_rows(files)

    def steps(self, dump_dir: str) -> dict[str, str]:
        """Number and hash of each change of the pack that is in the dumps. Raises ValueError where a later version wrote.

        For who looks at a KB and must leave nothing behind: it takes no lock, because that makes a file.
        """
        files = _files(Path(dump_dir))
        if unknown := sorted(set(files) - set(self.tables)):
            raise ValueError(f"unknown dump table file: {', '.join(unknown)}")
        _refuse_newer_rows(files)
        table = "schema_migration"
        rows = [parse_line(line, table) for line in _lines(files.get(table, b"").decode("utf-8")) if line]
        return {str(r["version"]): str(r["sha256"]) for r in rows}

    def read(self, dump_dir: str) -> Rows:
        return self.load(dump_dir).rows

    def load(self, dump_dir: str, known: Callable[[str], Known | None] | None = None) -> DumpState:
        """`known`: the rows of the state with this fingerprint, from a place that has them already, None where there is none.
        Then the lines of the rows are not parsed, and of the deletions, the format errors and `times` nothing is said."""
        base = Path(dump_dir)
        if not base.is_dir():
            return DumpState(Rows.empty(), _fingerprint({}, self.tables), ["empty input"], deletions=Deletions([]))
        with self._reading(dump_dir):
            files = _files(base)
        if known is not None and _tells_all(base, files) and (held := known(_fingerprint(files, self.tables))) is not None:
            side = {table: data if table == "note" else b"" for table, data in files.items()}
            told = noticed(_parse_files(side, self.tables, strict=True, uids={})[0].get("note", ()))
            return DumpState(held[0], _fingerprint(files, self.tables), [], notes=told, uids=held[1], dates=held[2])
        numbers: dict[str, list[int]] = {}
        tables, errors = _parse_files(files, self.tables, strict=True, uids=numbers)
        uids = {key_of(table, row): uid for table, items in numbers.items() for row, uid in zip(tables[table], items, strict=True)}
        times, notes, lines = by_key(tables.pop("row_time", ())), noticed(tables.pop("note", ())), tables.pop(deleted.TABLE, ())
        rows, hidden = deleted.without_deleted(base, Rows(tables), lines)
        return DumpState(rows, _fingerprint(files, self.tables), errors, times, notes, uids=uids, **hidden)

    def read_table(self, dump_dir: str, table: str) -> list[dict[str, Any]]:
        path = Path(dump_dir) / f"{table}.sql"
        if not Path(dump_dir).is_dir():
            return []
        with self._reading(dump_dir):
            files = {table: _read_dump(path)} if path.is_file() else {}
            # Their content is not needed, but a table this program does not know must not go unnoticed.
            files |= {p.stem: b"" for p in Path(dump_dir).glob("*.sql") if p.stem not in self.tables}
        return Rows(_parse_files(files, self.tables, strict=True, uids={})[0]).table(table)

    def part(self, dump_dir: str, tables: Collection[str]) -> DumpState:
        """The rows of these tables alone, from one state of the files, with the fingerprint of the whole state.

        Where a line of a deletion may hide a row, as after two branches were joined, this is `load`.
        """
        base = Path(dump_dir)
        if not base.is_dir():
            return self.load(dump_dir)
        with self._reading(dump_dir):
            files = _files(base)
            if files.get(deleted.TABLE):
                return self.load(dump_dir)
        # A table this program does not know must not go unnoticed; its content is not needed.
        wanted = {t: data if t in tables else b"" for t, data in files.items() if t in tables or t not in self.tables}
        rows = Rows(_parse_files(wanted, self.tables, strict=True, uids={})[0])
        return DumpState(rows, _fingerprint(files, self.tables), [], deletions=Deletions([]))

    def look(self, dump_dir: str, *tables: str) -> AbstractContextManager[Look]:
        return units.look(self, dump_dir, tables)

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        return units.change(self, dump_dir)

    def record_dates(self, dump_dir: str, keys: Collection[str], now: datetime) -> dict[str, RecordDate]:
        """Row key -> since when the row exists and says what it says. Reads the lines of these rows alone."""
        wanted: dict[str, set[str]] = {"row_time": {*keys, SINCE}, "evidence": set(keys)}
        for key in keys:
            table, pk = parse_row_key(key)
            wanted.setdefault(table, set()).add(pk[0])
        with self._reading(dump_dir):
            found = {
                table: _lines_of(_read_dump(path), values)
                for table, values in wanted.items() if (path := Path(dump_dir) / f"{table}.sql").is_file()
            }
        tables = _parse_files(found, self.tables, strict=True, uids={})[0]
        times = by_key(tables.pop("row_time", ()))
        return record_dates(keys, Rows(tables), times, now)

    def notes(self, dump_dir: str) -> dict[str, str]:
        """Cited text (`stale_note.subject_of`) -> when its change was first noticed."""
        path = Path(dump_dir) / "note.sql"
        if not path.is_file():
            return {}
        with self._reading(dump_dir):
            return noticed(_parse_files({"note": _read_dump(path)}, self.tables, strict=True, uids={})[0].get("note", ()))

    def parse_table(self, table: str, text: str) -> list[dict[str, Any]]:
        """Rows of one table file's content, such as an earlier version from git."""
        rows = [parse_line(line, table) for line in _lines(text) if line]
        if table != deleted.TABLE:  # a line of a deletion is compared whole with what `load` gives, its number included
            for row in rows:
                row.pop(UID, None)
        return rows

    def write(
        self, dump_dir: str, rows: Rows, by_hand: Collection[RowKey] = (), moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None, deletions: Deletions | None = None,
        seen: Seen = Seen(), whole: bool = False,
    ) -> tuple[Refusal, ...]:
        """Validate, then atomically replace only the table files whose content changed.

        Every dump write passes here: rows bringing in a sensitive value, or telling of another KB
        what this one may not say, are left out and returned. `by_hand` are rows that a person or
        a model wrote, whatever origin they give. `moved`: the key of a row -> the keys it had before;
        `restored`: the key of a row that comes back -> when it was created and last changed;
        `seen`: which cited texts were compared with their originals just now;
        `deletions`: the lines as `removal_uc` alone changes them, else the stored ones stay;
        `whole`: one refused row stops the whole write, for the call of a person or a model.
        """
        with self.locked(dump_dir):
            state = self.load(dump_dir)
            if deletions is None:
                deletions = self.settled(state)
            if self._attach is not None:  # before the deletions are looked at: what a person deleted is not attached again
                rows = self._attach(state.rows, rows, _new_or_changed(state.rows, rows))
            rows, refused = self.screen(deleted.not_deleted(rows, deletions, by_hand), state.rows, by_hand)
            if refused and whole:
                return refused
            if former_names.TABLE in self.tables:  # after the screen: only the nodes that are written have former names
                rows = former_names.settled(rows, moved or {})
            deletions = deletions.gone_with(state.rows, rows, as_text(self._clock.now()))
            self._write_locked(Path(dump_dir), rows, state, moved, restored, deletions, seen)
        return refused

    def settled(self, state: DumpState, more: Mapping[str, Content] | None = None) -> Deletions:
        """The deletions with what a merge has brought beside them, as the next write leaves them."""
        return deleted.moved_in(state, self._clock, more)

    def screen(self, rows: Rows, stored: Rows, by_hand: Collection[RowKey] = ()) -> tuple[Rows, tuple[Refusal, ...]]:
        """What `write` would keep of `rows`, and what it would refuse."""
        return refuse_rows(rows, stored, self._guard(rows, stored, by_hand) if self._guard else None)

    def _write_locked(
        self, base: Path, rows: Rows, state: DumpState | None = None, moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None, deletions: Deletions | None = None,
        seen: Seen = Seen(),
    ) -> None:
        state = state or self.load(str(base))
        deletions = deletions if deletions is not None else self.settled(state)
        if foreign := [t for t, count in rows.counts().items() if count and t not in self.tables]:
            raise ValueError(f"the format of this KB has no table for {', '.join(foreign)}; nothing was written")
        base.mkdir(parents=True, exist_ok=True)
        held = [(t, row, tsid.from_text(uid) if uid else None) for t, row, uid in state.deletions.numbered()]
        ids = RowIds(self._clock, {*state.uids.values(), *(uid for _, _, uid in held if uid is not None)})
        uids = assign(rows, state.rows, state.uids, ids, moved, held)
        deletions = deletions.with_uids(
            lambda table, row: None if (uid := state.uids.get(key_of(table, row))) is None else tsid.to_text(uid))
        contents: dict[str, bytes] = {}
        for table in (t for t in self.tables if t not in SIDE_SPECS):
            cols, _ = TABLE_SPECS[table]
            items = sorted(rows.table(table), key=lambda r: row_pk_tuple(table, r))
            cols, items = (*cols, UID), [{**r, UID: tsid.to_text(uids[key_of(table, r)])} for r in items]
            lines = _encoded(table, cols, items)
            content = ("\n".join(lines) + "\n") if lines else ""
            for line, row in zip(_lines(content), items, strict=True):
                _refuse_newer(table, row)
                parsed = parse_line(line, table)
                if any(isinstance(row[c], str) and parsed[c] != row[c] for c in cols):
                    raise ValueError(f"{table}: row does not survive a dump round trip")
            contents[table] = content.encode("utf-8")

        # `first` finds these too, and every other fault.
        if self._first is None:
            before = set(check_referential_integrity(state.rows))
            if broken := [e for e in check_referential_integrity(rows) if e not in before]:
                raise ValueError(f"refusing to write inconsistent dumps: {'; '.join(broken[:3])}")

        def differs(table: str) -> bool:
            path = base / f"{table}.sql"
            if not path.is_file():  # no file of former names until there is one: a branch that renames nothing adds none
                return table != former_names.TABLE or bool(contents[table])
            return path.read_bytes().replace(b"\r\n", b"\n") != contents[table]

        changed = {f"{table}.sql": data for table, data in contents.items() if differs(table)}
        if deletions.lines() != state.deletions.lines():  # a line without a number is new
            gone = [{**line, UID: line.get(UID) or tsid.to_text(ids.new())} for line in deletions.lines()]
            changed[f"{deleted.TABLE}.sql"] = _lines_file(deleted.TABLE, gone, UID)
        notes = notes_after(state.notes, state.rows, rows, seen, self._clock.now())
        if notes != state.notes:  # the key of a note never changes, so its number is worked out each time
            said = [{**n, UID: tsid.to_text(tsid.from_key("note", (n["kind"], n["subject"])))} for n in note_lines(notes)]
            changed["note.sql"] = _lines_file("note", said, UID)
        if not changed:
            return  # also when lines of times wait to be settled: only a write that says something new does that
        lines_of_times = stamp(state.rows, rows, state.times, self._clock.now(), moved, restored)
        contents["row_time"] = _times_file(lines_of_times)
        if differs("row_time"):
            changed["row_time.sql"] = contents["row_time"]
        if self._first is None:
            self._replace(base, changed)
            return
        dates = all_times(rows, by_key(lines_of_times.values()))
        files = _files(base) | {name.removesuffix(".sql"): data for name, data in changed.items()}
        self._first(state.rows, rows, uids, dates, _fingerprint(files, self.tables), lambda: self._replace(base, changed))

    def begin_times(self, dump_dir: str, known: Mapping[str, tuple[str | None, str | None]] | None) -> None:
        """Gives the rows without times those that the history tells (None = nobody read it)."""
        with self.locked(dump_dir):
            state = self.load(dump_dir)
            if SINCE in state.times:
                raise ValueError("this KB has times already")
            self._replace(Path(dump_dir), {"row_time.sql": _times_file(lines_from_history(state.rows, state.times, known))})

    def _replace(self, base: Path, changed: Mapping[str, bytes], check: Callable[[Path], None] | None = None) -> None:
        # All-or-nothing: stage every file, commit with one rename, then move them into place.
        # A crash before COMMIT keeps the old set; after it, the next lock finishes the new set.
        journal = _journal_dir(base.resolve())
        journal.mkdir(parents=True)
        for name, data in changed.items():
            _fsync_write(journal / name, data)
        if check:  # sees the staged files; when it raises, none of them is taken
            try:
                check(journal)
            except BaseException:
                shutil.rmtree(journal)
                raise
        _fsync_write(journal / "COMMIT.tmp", "\n".join(changed).encode("utf-8"))
        os.replace(journal / "COMMIT.tmp", journal / "COMMIT")
        _recover(base.resolve(), self.tables, own=True)

    def check_format(self, dump_dir: str) -> list[str]:
        base = Path(dump_dir)
        return _parse_files(_files(base), self.tables, strict=False, uids={})[1] if base.is_dir() else ["empty input"]

    def fingerprint(self, dump_dir: str) -> str:
        base = Path(dump_dir)
        if not base.is_dir():
            return _fingerprint({}, self.tables)
        with self._reading(dump_dir):
            return _fingerprint(_files(base), self.tables)
