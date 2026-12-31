"""The SQL files of a wiki by themselves: SQLite takes their rows into a new database, and what it writes from there is what the files hold.

A merge joins lines and knows no rows. Two branches that are whole can join into files that name a row which one of them took out.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from itertools import zip_longest
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.codec.deletions import TABLE as DELETED
from gungye_wiki.adapters.codec.journal import _replace
from gungye_wiki.adapters.codec.lines import row_of_line
from gungye_wiki.adapters.codec.sqldump import _encoded, _files, _lines, _read_dump
from gungye_wiki.adapters.store.dump_lines import columns_of, file_of
from gungye_wiki.domain.faults import ChangedMeanwhile
from gungye_wiki.domain.joined_lines import OUT_OF_ORDER
from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS, row_pk_tuple
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.table_files import by_table, digits_of, name_of, path_of, table_of

_NO_ROWS = "empty input"  # a wiki that has just been made
_MERGE_DROP_HINT = "if a git merge dropped a detail file, run: uv run scripts/migrate.py --merge --kb <dir>"


def merge_hint_for(reason: str, dump_format: str, kb_quoted: str = "<dir>") -> str:
    """Returns the merge repair hint only when a refusal looks like a dropped detail row."""
    if dump_format == sqldump6.FORMAT and "missing required field" in reason:
        return f"; {_MERGE_DROP_HINT.replace('<dir>', kb_quoted)}"
    return ""


def line_of_key(dump_dir: Path, path: str, key: str, dump_format: str) -> str:
    """Returns `path:line` for `key` inside `dump_dir`, or `path` if not found."""
    name = name_of(path)
    if name is None:
        return path
    target = dump_dir / path_of(name)
    if not target.is_file():
        return path
    table = table_of(name)
    for number, line in enumerate(_lines(_read_dump(target).decode("utf-8")), start=1):
        try:
            row = row_of_line(line, table, dump_format)
            if "|".join(map(str, row_pk_tuple(table, row))) == key:
                return f"{path}:{number}"
        except (ValueError, KeyError):
            continue
    return path


def faults_of_files(codec: Any, dumps: Path, dump_format: str) -> list[str]:
    """What is wrong, each with the file and the line. `codec`: one whose database lies in memory alone, so nothing of before is in it."""
    files = {name: data.replace(b"\r\n", b"\n") if os.linesep == "\r\n" else data for name, data in _files(dumps).items()}  # git on Windows may change them
    try:
        with codec.look(str(dumps)) as unit:
            found = [said for said in unit.format_errors() if said != _NO_ROWS]
            numbers: dict[str, dict[str, int]] = {}
            found += [f"{_line_of(files, numbers, path, key, dump_format)}: {key}: {why}{merge_hint_for(why, dump_format)}" for path, key, why in unit.refused()]
            return found or _written_otherwise(files, unit, dump_format)
    except ValueError as exc:  # a line that is no row, or a file that is not whole: the reader names the place
        return [str(exc)]


@contextmanager
def files_apart(files: Mapping[str, bytes], kb_dir: Path) -> Iterator[Path]:
    """These files in a folder that this makes and takes away, as those of the wiki in `kb_dir` would stand there."""
    with tempfile.TemporaryDirectory(prefix="gungye-wiki-merge-") as folder:
        dumps = Path(folder).resolve() / "kb" / "dumps"
        dumps.mkdir(parents=True)
        for name, data in files.items():
            (dumps / path_of(name)).parent.mkdir(exist_ok=True)
            (dumps / path_of(name)).write_bytes(data)
        for moved in kb_dir.glob("id-migration-*.json"):  # the deletions are read by them
            shutil.copyfile(moved, dumps.parent / moved.name)
        yield dumps


def put_in_order(codec: Any, alone: Any, dumps: Path, dump_format: str) -> tuple[list[str], str]:
    """Writes the files whose lines a merge has joined out of order, if nothing else is wrong with any file. No line is changed, added or left out.

    Returns (the files that were written, why none was although lines are out of order). `codec`: the one of the wiki, with its lock.
    `alone`: as for `faults_of_files`."""
    with codec.locked(str(dumps)):
        there = _files(dumps)
        try:
            ordered = {name: data for name in there if (data := _in_order(name, there[name], dump_format)) is not None}
        except ValueError as exc:
            return [], str(exc)
        if dump_format == sqldump6.FORMAT:
            ordered |= _details_in_order(alone, {**there, **ordered}, dumps.parent)
        if not ordered:
            return [], ""
        with files_apart({**there, **ordered}, dumps.parent) as folder:
            if faults := faults_of_files(alone, folder, dump_format):
                return [], faults[0]

        def look_again(_: Path) -> None:
            if _files(dumps) != there:
                raise ChangedMeanwhile(f"the files in {dumps} changed while this was written; nothing was written, run this again")

        files = {path_of(name): data for name, data in ordered.items()}
        _replace(dumps, codec.tables, files, look_again)
        return sorted(files), ""


def _details_in_order(alone: Any, files: dict[str, bytes], kb_dir: Path) -> dict[str, bytes]:
    """`sqldump-6`: the files whose order follows other files, as that of the attributes follows their rows: those that hold the lines
    that SQLite writes, in another order. Where the rows cannot be read, none: `faults_of_files` names why."""
    with files_apart(files, kb_dir) as folder:
        try:
            with alone.look(str(folder)) as unit:
                written = sqldump6.laid_out_files(unit.written_whole(), files.keys())
        except ValueError:
            return {}
    found = {}
    for name, data in files.items():
        if name not in written or table_of(name) in TABLE_SPECS or sqldump6.is_union_table(table_of(name)):
            continue
        there, made = _lines(data.decode("utf-8")), _lines(written[name].decode("utf-8"))
        if there != made and Counter(there) == Counter(made):
            found[name] = written[name]
    return found


def _in_order(name: str, data: bytes, dump_format: str) -> bytes | None:
    """The file with its lines in the order of their keys; None where they are, or where order says nothing. ValueError: a line is no row."""
    table = table_of(name)
    if table in SIDE_SPECS or not data.endswith(b"\n") or (dump_format == sqldump6.FORMAT and table not in TABLE_SPECS):
        return None
    keys = []
    for number, line in enumerate(lines := _lines(data.decode("utf-8")), start=1):
        try:
            keys.append(row_pk_tuple(table, row_of_line(line, table, dump_format)))
        except ValueError as exc:
            raise ValueError(f"{path_of(name)}:{number}: {exc}") from exc
    order = sorted(range(len(lines)), key=keys.__getitem__)
    return None if order == list(range(len(lines))) else file_of(lines[at] for at in order)


def _line_of(files: dict[str, bytes], numbers: dict[str, dict[str, int]], path: str, key: str, dump_format: str) -> str:
    """The file and the line of the row with this key. `numbers`: the lines of each file that was looked into, read once."""
    name = name_of(path)
    if name not in files:
        return path
    if name not in numbers:
        table, found = table_of(name), numbers.setdefault(name, {})
        for number, line in enumerate(_lines(files[name].decode("utf-8")), start=1):
            found.setdefault("|".join(map(str, row_pk_tuple(table, row_of_line(line, table, dump_format)))), number)
    return f"{path}:{numbers[name][key]}" if key in numbers[name] else path


def _written_otherwise(files: dict[str, bytes], unit: Any, dump_format: str) -> list[str]:
    """The first line of each file that is not as the database writes it."""
    written = sqldump6.laid_out_files(unit.written_whole(), files.keys()) if dump_format == sqldump6.FORMAT else _written_by_table(files, unit, dump_format)
    found = []
    for name in sorted({*files, *written}):
        table, data = table_of(name), files.get(name, b"")
        if table == DELETED or (dump_format == sqldump6.FORMAT and table.startswith(f"{DELETED}_")):
            lines = _deletion_lines(data, table, dump_format)
        else:
            lines = _lines(written.get(name, b"").decode("utf-8"))
        if data != file_of(lines) and (at := _first_other(table, data, lines, dump_format)):
            found.append(f"{path_of(name)}:{at}")
    return found


def _written_by_table(files: dict[str, bytes], unit: Any, dump_format: str) -> dict[str, bytes]:
    """The formats before `sqldump-6`: name -> what SQLite writes for it, asked table by table."""
    return {
        name: file_of(lines)
        for table, names in by_table(files).items() if table != DELETED
        for name, lines in unit.written(table, digits_of(names[0])).items() if name in files
    }


def _deletion_lines(data: bytes, table: str, dump_format: str) -> list[str]:
    """The database keeps no text of what is deleted: each line is read and written by itself."""
    there = _lines(data.decode("utf-8"))
    if dump_format == sqldump6.FORMAT:
        return [sqldump6.as_written(line, table) for line in there]
    return _encoded(table, columns_of(table, dump_format), [row_of_line(line, table, dump_format) for line in there])


def _first_other(table: str, data: bytes, lines: list[str], dump_format: str) -> str:
    """The number of the line and what is wrong there; "" where git has only joined the lines of two sides in another order."""
    there = data.decode("utf-8").split("\n")
    if there[-1] == "":
        there.pop()
    any_order = table in SIDE_SPECS or (dump_format == sqldump6.FORMAT and sqldump6.is_union_table(table))
    if Counter(there) == Counter(lines):
        if any_order:
            return ""
        if there != lines and dump_format == sqldump6.FORMAT:
            return f"{next(n for n, (has, made) in enumerate(zip(there, lines), start=1) if has != made)}: {OUT_OF_ORDER}"
    for number, (has, written) in enumerate(zip_longest(there, lines), start=1):
        if has != written:
            return f"{number}: {_named(table, has, dump_format)} is not as SQLite writes it from the same rows; a merge or a hand changed the file"
    return f"{len(there)}: the end of the file is not as SQLite writes it"


def _named(table: str, line: str | None, dump_format: str) -> str:
    if line is None:
        return "the end of the file"
    try:
        row = row_of_line(line, table, dump_format)
        return format_row_key(table, row_pk_tuple(table, row)) if table in TABLE_SPECS else "this line"
    except ValueError:
        return "this line"
