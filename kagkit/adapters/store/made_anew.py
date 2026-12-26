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

from kagkit.adapters.codec.deletions import TABLE as DELETED
from kagkit.adapters.codec.journal import _replace
from kagkit.adapters.codec.sqldump import _encoded, _files, _lines, parse_line
from kagkit.adapters.store.dump_lines import columns_of, file_of
from kagkit.domain.faults import ChangedMeanwhile
from kagkit.domain.model import SIDE_SPECS, row_pk_tuple
from kagkit.domain.row_hash import format_row_key
from kagkit.domain.table_files import by_table, digits_of, name_of, path_of, table_of

_NO_ROWS = "empty input"  # a wiki that has just been made


def faults_of_files(codec: Any, dumps: Path, dump_format: str) -> list[str]:
    """What is wrong, each with the file and the line. `codec`: one whose database lies in memory alone, so nothing of before is in it."""
    files = {name: data.replace(b"\r\n", b"\n") if os.linesep == "\r\n" else data for name, data in _files(dumps).items()}  # git on Windows may change them
    try:
        with codec.look(str(dumps)) as unit:
            found = [said for said in unit.format_errors() if said != _NO_ROWS]
            found += [f"{_line_of(files, path, key)}: {key}: {why}" for path, key, why in unit.refused()]
            return found or _written_otherwise(files, unit, dump_format)
    except ValueError as exc:  # a line that is no row, or a file that is not whole: the reader names the place
        return [str(exc)]


@contextmanager
def files_apart(files: Mapping[str, bytes], kb_dir: Path) -> Iterator[Path]:
    """These files in a folder that this makes and takes away, as those of the wiki in `kb_dir` would stand there."""
    with tempfile.TemporaryDirectory(prefix="anchorwiki-merge-") as folder:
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
            ordered = {name: data for name in there if (data := _in_order(name, there[name])) is not None}
        except ValueError as exc:
            return [], str(exc)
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


def _in_order(name: str, data: bytes) -> bytes | None:
    """The file with its lines in the order of their keys; None where they are, or where order says nothing. ValueError: a line is no row."""
    table = table_of(name)
    if table in SIDE_SPECS or not data.endswith(b"\n"):
        return None
    keys = []
    for number, line in enumerate(lines := _lines(data.decode("utf-8")), start=1):
        try:
            keys.append(row_pk_tuple(table, parse_line(line, table)))
        except ValueError as exc:
            raise ValueError(f"{path_of(name)}:{number}: {exc}") from exc
    order = sorted(range(len(lines)), key=keys.__getitem__)
    return None if order == list(range(len(lines))) else file_of(lines[at] for at in order)


def _line_of(files: dict[str, bytes], path: str, key: str) -> str:
    name = name_of(path)
    if name in files:
        table = table_of(name)
        for number, line in enumerate(_lines(files[name].decode("utf-8")), start=1):
            if "|".join(map(str, row_pk_tuple(table, parse_line(line, table)))) == key:
                return f"{path}:{number}"
    return path


def _written_otherwise(files: dict[str, bytes], unit: Any, dump_format: str) -> list[str]:
    """The first line of each file that is not as the database writes it."""
    found = []
    for table, names in by_table(files).items():
        if table != DELETED:
            written = unit.written(table, digits_of(names[0]))
        else:  # the database keeps no text of what is deleted: each line is read and written by itself
            columns = columns_of(table, dump_format)
            written = {name: _encoded(table, columns, [parse_line(line, table) for line in _lines(files[name].decode("utf-8"))]) for name in names}
        for name in names:
            lines = written.get(name, [])
            if files[name] != file_of(lines) and (at := _first_other(table, files[name], lines)):
                found.append(f"{path_of(name)}:{at}")
    return found


def _first_other(table: str, data: bytes, lines: list[str]) -> str:
    """The number of the line and what is wrong there; "" where git has only joined the lines of two sides in another order."""
    there = data.decode("utf-8").split("\n")
    if there[-1] == "":
        there.pop()
    if table in SIDE_SPECS and Counter(there) == Counter(lines):
        return ""
    for number, (has, written) in enumerate(zip_longest(there, lines), start=1):
        if has != written:
            return f"{number}: {_named(table, has)} is not as SQLite writes it from the same rows; a merge or a hand changed the file"
    return f"{len(there)}: the end of the file is not as SQLite writes it"


def _named(table: str, line: str | None) -> str:
    if line is None:
        return "the end of the file"
    try:
        row = parse_line(line, table)
        return format_row_key(table, row_pk_tuple(table, row)) if table not in SIDE_SPECS else "this line"
    except ValueError:
        return "this line"
