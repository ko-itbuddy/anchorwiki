"""The files of a knowledge base in an older format, for `migrate.py --format` alone: what reads them, keeps them, puts the new ones.

The tables of the older formats are written out here: a table that the program gets later belongs to none of them.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from kagkit.adapters.codec import deletions as deleted
from kagkit.adapters.codec.sqldump import SqlDumpCodec, _encoded, _files, _parse_files, _parse_time, _refuse_newer, parse_line
from kagkit.adapters.vcs.state_folder import STATE, ignored
from kagkit.domain.model import SIDE_SPECS, TABLE_SPECS, DumpLine, normalize_row
from kagkit.domain.row_time import line_problem
from kagkit.domain.row_uids import COLUMN as UID
from kagkit.domain.stale_note import note_problem

_TWELVE: tuple[str, ...] = (
    "source", "node", "edge", "evidence", "chunk", "chunk_node", "concept", "concept_rel", "term", "node_concept", "review", "schema_migration",
)
OLD_TABLES: dict[str, tuple[str, ...]] = {"sqldump-2": _TWELVE, "sqldump-3": (*_TWELVE, "row_time", "note", "deleted_row")}
_NEW_TABLES: tuple[str, ...] = (*_TWELVE, "row_time", "note", "deleted_row")
_ATTRIBUTES = ".gitattributes"

Rows_ = dict[str, list[dict[str, Any]]]


def read_old(files: dict[str, bytes], name: str) -> tuple[Rows_, Rows_]:
    """(rows of the twelve tables, lines of the side tables) of files in the older format `name`, as its commands read them."""
    tables = _parse_files(files, OLD_TABLES[name], strict=True)[0]
    return (
        {table: items for table, items in tables.items() if table not in SIDE_SPECS},
        {table: items for table, items in tables.items() if table in SIDE_SPECS},
    )


def _read_line(table: str, text: str) -> tuple[dict[str, Any], str | None]:
    """The row of one line and the number that it has. ValueError says why, without a word of what stands there."""
    row = _parse_time(text) if table == "row_time" else parse_line(text, table)
    number = None if table == "row_time" else row.pop(UID, None)
    if table in SIDE_SPECS:
        own = {"note": note_problem, deleted.TABLE: deleted.line_problem}.get(table)
        if problem := line_problem(table, row) or (own(row) if own else ""):
            raise ValueError(problem)
    else:
        columns = TABLE_SPECS[table][0]
        if missing := [column for column in columns if column not in row]:
            raise ValueError(f"column {missing[0]} is missing")
        if set(row) - set(columns):
            raise ValueError(f"it has a column that the table {table} does not have")
        normalize_row(table, row)
    _refuse_newer(table, row)
    return row, number


def read_lines(files: Mapping[str, bytes], tables: tuple[str, ...]) -> list[DumpLine]:
    """Every line of these files, each on its own: one that cannot be read does not stop the others."""
    found: list[DumpLine] = []
    for table in (t for t in tables if t in files):
        parts = files[table].replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
        if not parts[-1]:
            parts.pop()
        for number, part in enumerate(parts, start=1):
            try:
                text = part.decode("utf-8")
                if not text:
                    raise ValueError("it is blank")
                found.append(DumpLine(table, number, *_read_line(table, text)))
            except UnicodeDecodeError:
                found.append(DumpLine(table, number, None, problem="its bytes are not UTF-8"))
            except ValueError as exc:
                found.append(DumpLine(table, number, None, problem=str(exc)))
    return found


def _tree(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


class OldWiki:
    """One KB on this disk while it moves. `codec` is the one of the new format."""

    def __init__(self, kb_dir: Path, codec: SqlDumpCodec) -> None:
        self.kb_dir, self.dumps, self._codec = kb_dir, kb_dir / "dumps", codec
        self._kept = kb_dir / STATE / "backup"

    def locked(self) -> Any:
        """Alone with the dumps. A write that was stopped after its COMMIT is finished first."""
        return self._codec.locked(str(self.dumps))

    def strangers(self, old: str) -> list[str]:
        """What lies in dumps/ and is no file of this format: a link or a folder too."""
        if not self.dumps.is_dir():
            return []
        known = {*(f"{table}.sql" for table in OLD_TABLES[old]), _ATTRIBUTES}
        return sorted(path.name for path in self.dumps.iterdir() if path.name not in known or path.is_symlink() or not path.is_file())

    def files(self) -> dict[str, bytes]:
        return _files(self.dumps)

    def lines(self, old: str, files: Mapping[str, bytes]) -> list[DumpLine]:
        return read_lines(files, OLD_TABLES[old])

    def rows(self, old: str, files: dict[str, bytes]) -> Rows_:
        return read_old(files, old)[0]

    def new_rows(self, files: dict[str, bytes]) -> Rows_:
        """The rows as the codec of the new format reads these files."""
        tables = _parse_files(files, _NEW_TABLES, strict=True, uids={})[0]
        return {table: items for table, items in tables.items() if table not in SIDE_SPECS}

    def encode(self, table: str, rows: list[dict[str, Any]]) -> bytes:
        """The file of the new format with these rows, in this order; each has its number under `uid`."""
        columns = SIDE_SPECS[table][0] if table in SIDE_SPECS else TABLE_SPECS[table][0]
        return "".join(f"{line}\n" for line in _encoded(table, (*columns, UID), rows)).encode("utf-8")

    def exchange(self, changed: Mapping[str, bytes], check: Callable[[dict[str, bytes], list[str]], None]) -> None:
        """Stage the files of `changed` (name -> content), hand `check` all of them as they read from the disk, then exchange.

        `check` gets the files as they will be and the names among the staged ones that nobody wrote here. When it raises,
        the staged files are thrown away.
        """
        def looked_at(journal: Path) -> None:
            strange = sorted(path.name for path in journal.iterdir() if path.name not in changed or path.is_symlink())
            staged = {path.stem: path.read_bytes() for path in journal.glob("*.sql") if path.name not in strange}
            check({**self.files(), **staged}, strange)

        self.dumps.mkdir(parents=True, exist_ok=True)
        self._codec._replace(self.dumps, changed, looked_at)

    def back_up(self, old: str, now: datetime) -> Path:
        """A copy of dumps/ and kb.toml below `.state/backup/`, compared byte for byte. One that holds the same is used again.

        ValueError or OSError, with nothing of it left, when it cannot be made. A finished backup is never changed or deleted.
        """
        target = self._kept / f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}-{old}"
        if not ignored(self.kb_dir, target):
            raise ValueError(
                f"git would take in the backup, and its rows may be private. Add the line {STATE}/ to {self.kb_dir / '.gitignore'}, "
                "then run this again"
            )
        original = {"kb.toml": (self.kb_dir / "kb.toml").read_bytes()}
        original |= {f"dumps/{name}": data for name, data in (_tree(self.dumps) if self.dumps.is_dir() else {}).items()}
        self._kept.mkdir(parents=True, exist_ok=True)
        os.chmod(self._kept, 0o700)
        for unfinished in self._kept.glob("*.part"):  # of a run that was broken off: no backup yet
            shutil.rmtree(unfinished)
        for earlier in sorted(self._kept.glob(f"*-{old}*")):
            if earlier.is_dir() and _tree(earlier) == original:
                return earlier
        number = 1
        while target.exists():
            number += 1
            target = target.with_name(f"{target.name.removesuffix(f'-{number - 1}')}-{number}")
        part = target.with_name(f"{target.name}.part")
        try:
            part.mkdir(mode=0o700)
            if self.dumps.is_dir():
                shutil.copytree(self.dumps, part / "dumps")
            shutil.copyfile(self.kb_dir / "kb.toml", part / "kb.toml")
            for path in (part, *part.rglob("*")):
                os.chmod(path, 0o700 if path.is_dir() else 0o600)
            if _tree(part) != original:
                raise ValueError("the backup is not byte for byte what the knowledge base holds; did something write there meanwhile?")
            part.rename(target)
        except BaseException:
            shutil.rmtree(part, ignore_errors=True)
            raise
        return target

    def last_backup(self, old: str) -> tuple[Path, dict[str, bytes]] | None:
        """(folder, its dump files) of the newest backup of this format."""
        found = sorted(path for path in self._kept.glob(f"*-{old}*") if path.is_dir() and path.suffix != ".part")
        return (found[-1], _files(found[-1] / "dumps")) if found else None
