"""Pure-Python canonical single-line SQL dump codec (`dumps/<table>.sql`)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from kagkit.domain.model import (
    INT_COLUMNS,
    TABLE_ORDER,
    TABLE_SPECS,
    Rows,
    row_pk_tuple,
)
from kagkit.domain.redaction import Refusal, refuse_rows
from kagkit.domain.validator import check_referential_integrity

_INSERT_RE = re.compile(
    r'^INSERT INTO "([a-z_]+)" \(([^)]+)\) VALUES \((.*)\);$'
)


def _encode_value(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "1" if val else "0"
    if isinstance(val, int):
        return str(val)
    text = str(val)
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
                    i += 1
                    chars: list[str] = []
                    closed = False
                    while i < n:
                        ch = expr[i]
                        if ch == "'":
                            if i + 1 < n and expr[i + 1] == "'":
                                chars.append("'")
                                i += 2
                            else:
                                i += 1
                                closed = True
                                break
                        else:
                            chars.append(ch)
                            i += 1
                    if not closed:
                        raise ValueError("unterminated SQL string literal")
                    chunks.append("".join(chars))
                elif expr.startswith("char(10)", i):
                    chunks.append("\n")
                    i += len("char(10)")
                elif expr.startswith("char(13)", i):
                    chunks.append("\r")
                    i += len("char(13)")
                else:
                    raise ValueError(f"unexpected token in string concatenation at {i}: {expr[i:i+20]!r}")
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
                raise ValueError(f"unexpected SQL literal: {raw!r}")
            skip_ws()
        if i < n:
            if expr[i] == ",":
                i += 1
            else:
                raise ValueError(f"expected ',' at {i}: {expr[i:i+20]!r}")
    return values


def _parse_line(line: str, expected_table: str) -> dict[str, Any]:
    m = _INSERT_RE.match(line)
    if not m:
        raise ValueError(f"line is not canonical single-line INSERT: {line[:80]!r}")
    table, cols_raw, vals_raw = m.group(1), m.group(2), m.group(3)
    if table != expected_table:
        raise ValueError(f"row table {table!r} does not match file {expected_table!r}.sql")
    cols = [c.strip().strip('"') for c in cols_raw.split(",")]
    vals = _parse_values_expr(vals_raw)
    if len(cols) != len(vals):
        raise ValueError(f"column/value count mismatch in {table}: {len(cols)} vs {len(vals)}")
    row: dict[str, Any] = {}
    for col, val in zip(cols, vals):
        if col in INT_COLUMNS and val is not None:
            val = int(val)
        row[col] = val
    return row


_HELD = threading.local()


def _lock_file(handle: Any) -> None:
    if os.name == "nt":
        import msvcrt

        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _journal_dir(base: Path) -> Path:
    return base.parent / ".state" / "dumps-journal"


def _recover(base: Path) -> None:
    """Finish a committed write, or throw away one that never committed. Caller holds the lock."""
    journal = _journal_dir(base)
    if not journal.is_dir():
        return
    commit = journal / "COMMIT"
    if commit.is_file():
        for name in commit.read_text(encoding="utf-8").split():
            if (journal / name).is_file():
                os.replace(journal / name, base / name)
    shutil.rmtree(journal)


def _lines(text: str) -> list[str]:
    """Split on newline only: form feed, U+2028 and friends belong to the stored text."""
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    return [line.removesuffix("\r") for line in lines]


class SqlDumpCodec:
    name = "sqldump"

    @contextmanager
    def locked(self, dump_dir: str) -> Iterator[None]:
        """Exclusive lock for one read-modify-write of the dumps (reentrant per thread)."""
        path = Path(dump_dir).resolve().parent / ".state" / "dumps.lock"
        held: set[Path] = _HELD.__dict__.setdefault("paths", set())
        if path in held:
            yield
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+b") as handle:  # closing the handle releases the lock
            _lock_file(handle)
            held.add(path)
            try:
                _recover(Path(dump_dir).resolve())
                yield
            finally:
                held.discard(path)

    def read(self, dump_dir: str) -> Rows:
        if not Path(dump_dir).is_dir():
            return Rows.empty()
        with self.locked(dump_dir):
            return self._read_locked(Path(dump_dir))

    def _read_locked(self, base: Path) -> Rows:
        tables: dict[str, list[dict[str, Any]]] = {}
        for table in TABLE_ORDER:
            path = base / f"{table}.sql"
            if not path.is_file():
                tables[table] = []
                continue
            rows_list: list[dict[str, Any]] = []
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(_lines(text), start=1):
                if not line:
                    raise ValueError(f"{path.name}:{lineno}: blank line not allowed in dump")
                rows_list.append(_parse_line(line, table))
            tables[table] = rows_list
        return Rows(tables)

    def parse_table(self, table: str, text: str) -> list[dict[str, Any]]:
        """Rows of one table file's content, such as an earlier version from git."""
        return [_parse_line(line, table) for line in _lines(text) if line]

    def write(self, dump_dir: str, rows: Rows) -> tuple[Refusal, ...]:
        """Validate, then atomically replace only the table files whose content changed.

        Every dump write passes here: rows bringing in a sensitive value are left out and returned.
        """
        with self.locked(dump_dir):
            rows, refused = refuse_rows(rows, self.read(dump_dir))
            self._write_locked(Path(dump_dir), rows)
        return refused

    def _write_locked(self, base: Path, rows: Rows) -> None:
        base.mkdir(parents=True, exist_ok=True)
        contents: dict[str, bytes] = {}
        for table in TABLE_ORDER:
            cols, _ = TABLE_SPECS[table]
            items = sorted(rows.table(table), key=lambda r: row_pk_tuple(table, r))
            col_list = ", ".join(f'"{c}"' for c in cols)
            lines = [
                f'INSERT INTO "{table}" ({col_list}) VALUES ({", ".join(_encode_value(r[c]) for c in cols)});'
                for r in items
            ]
            content = ("\n".join(lines) + "\n") if lines else ""
            for line, row in zip(_lines(content), items, strict=True):
                parsed = _parse_line(line, table)
                if any(isinstance(row[c], str) and parsed[c] != row[c] for c in cols):
                    raise ValueError(f"{table}: row does not survive a dump round trip")
            contents[table] = content.encode("utf-8")

        try:
            before = set(check_referential_integrity(self.read(str(base))))
        except ValueError:
            before = set()
        broken = [e for e in check_referential_integrity(rows) if e not in before]
        if broken:
            raise ValueError(f"refusing to write inconsistent dumps: {'; '.join(broken[:3])}")

        changed = {
            f"{table}.sql": data
            for table, data in contents.items()
            if not (base / f"{table}.sql").is_file()
            or (base / f"{table}.sql").read_bytes().replace(b"\r\n", b"\n") != data
        }
        if not changed:
            return
        # All-or-nothing: stage every file, commit with one rename, then move them into place.
        # A crash before COMMIT keeps the old set; after it, the next lock finishes the new set.
        journal = _journal_dir(base.resolve())
        journal.mkdir(parents=True)
        for name, data in changed.items():
            _fsync_write(journal / name, data)
        _fsync_write(journal / "COMMIT.tmp", "\n".join(changed).encode("utf-8"))
        os.replace(journal / "COMMIT.tmp", journal / "COMMIT")
        _recover(base.resolve())

    def check_format(self, dump_dir: str) -> list[str]:
        base = Path(dump_dir)
        if not base.is_dir():
            return ["empty input"]
        errors: list[str] = []
        total_rows = 0
        sql_files = sorted(base.glob("*.sql"))
        if not sql_files:
            return ["empty input"]
        for path in sql_files:
            table = path.stem
            if table not in TABLE_SPECS:
                errors.append(f"unknown dump table file: {path.name}")
                continue
            text = path.read_text(encoding="utf-8")
            if text and not text.endswith("\n"):
                errors.append(f"{path.name}: missing trailing newline")
            lines = text.split("\n")[:-1] if text.endswith("\n") else (text.split("\n") if text else [])
            prev_pk: tuple[Any, ...] | None = None
            for lineno, line in enumerate(lines, start=1):
                if not line:
                    errors.append(f"{path.name}:{lineno}: empty line not allowed")
                    continue
                try:
                    row = _parse_line(line, table)
                except ValueError as exc:
                    errors.append(f"{path.name}:{lineno}: {exc}")
                    continue
                pk = row_pk_tuple(table, row)
                if prev_pk is not None and pk <= prev_pk:
                    errors.append(
                        f"{path.name}:{lineno}: rows not strictly sorted by PK ({pk!r} <= {prev_pk!r})"
                    )
                prev_pk = pk
                total_rows += 1
        if total_rows == 0:
            return ["empty input"]
        return errors

    def fingerprint(self, dump_dir: str) -> str:
        if not Path(dump_dir).is_dir():
            return self._fingerprint_locked(Path(dump_dir))
        with self.locked(dump_dir):
            return self._fingerprint_locked(Path(dump_dir))

    def _fingerprint_locked(self, base: Path) -> str:
        h = hashlib.sha256()
        h.update(b"sqldump\n")
        for table in TABLE_ORDER:
            p = base / f"{table}.sql"
            h.update(table.encode("utf-8"))
            h.update(b"\0")
            if p.is_file():
                h.update(p.read_bytes().replace(b"\r\n", b"\n"))
            h.update(b"\0")
        return h.hexdigest()
