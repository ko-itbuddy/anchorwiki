"""A look at some tables alone, in a database that is made in memory from their files: where another file is broken, so that a person can
still be told what to repair, and before anybody accepted the pack of the wiki. The rules of a row belong to all tables together, so a row
that breaks one here is given as it is.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

from kagkit.adapters.codec import deletions
from kagkit.adapters.codec.sqldump import _parse_files, state_in
from kagkit.adapters.codec.with_git import refuse_gone
from kagkit.adapters.store.dump_lines import COLUMNS
from kagkit.adapters.store.import_files import FileImport
from kagkit.adapters.store.in_memory import InMemory
from kagkit.adapters.store.look import LivingUnit, look
from kagkit.adapters.store.stamps import look as look_at, migrations
from kagkit.domain.model import DumpState, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_uids import key_of
from kagkit.domain.table_files import table_of
from kagkit.ports.protocols import Clock

KNOWN = tuple(COLUMNS)


def _state(folder: Path, files: dict[str, bytes], tables: tuple[str, ...], dump_format: str) -> DumpState:
    """Where a line of a deletion may hide one of the rows, as after two branches were joined, all files are read. It never hides a source."""
    if any(data for name, data in files.items() if table_of(name) == deletions.TABLE) and set(tables) != {"source"}:
        return state_in(folder, files, KNOWN, dump_format)
    # A table this program does not know must not go unnoticed; its content is not needed.
    read = (*tables, deletions.TABLE)
    wanted = {name: data if table_of(name) in read else b"" for name, data in files.items() if table_of(name) in read or table_of(name) not in KNOWN}
    numbers: dict[str, list[int]] = {}
    found = _parse_files(wanted, KNOWN, strict=True, uids=numbers, dump_format=dump_format)[0]
    uids = {key_of(table, row): uid for table, items in numbers.items() for row, uid in zip(found[table], items, strict=True)}
    lines = found.pop(deletions.TABLE, ())
    rows, hidden = deletions.without_deleted(folder, Rows(found), lines)
    return DumpState(rows, "", [], uids=uids, **hidden)


@contextmanager
def look_at_some(
    folder: Path, reading: Callable[[], AbstractContextManager[Any]], pack: Pack, clock: Clock, tables: tuple[str, ...],
    dump_format: str,
) -> Iterator[LivingUnit]:
    """`reading`: holds the files as one write left them. A folder that is not there has no rows."""
    database = InMemory(pack)
    if folder.is_dir():
        with reading():
            found = look_at(folder, {}, lambda: 0, migrations(folder))
            files = {name: data for name, data in found.contents.items() if not name.endswith(".json")}
            refuse_gone(folder, KNOWN, files)
    else:
        refuse_gone(folder, KNOWN)
        found, files = look_at(folder, {}, lambda: 0), {}
    way = FileImport(database, folder, reading, dump_format)
    with way.become(_state(folder, files, tables, dump_format), lambda db: way.say(db, found.stamps, "1"), True):
        pass
    with look(database.reading(), folder, clock, tables, dump_format) as unit:
        yield unit
