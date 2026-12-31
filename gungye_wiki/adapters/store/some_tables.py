"""A look at some tables alone, in a database that is made in memory from their files: where another file is broken, so that a person can
still be told what to repair, and before anybody accepted the pack of the wiki. The rules of a row belong to all tables together, so a row
that breaks one here is given as it is.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.codec import deletions
from gungye_wiki.adapters.codec.sqldump import _parse_files, state_in
from gungye_wiki.adapters.codec.with_git import refuse_gone
from gungye_wiki.adapters.store.dump_lines import COLUMNS
from gungye_wiki.adapters.store.import_files import FileImport
from gungye_wiki.adapters.store.in_memory import InMemory
from gungye_wiki.adapters.store.look import LivingUnit, look
from gungye_wiki.adapters.store.stamps import look as look_at, migrations
from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_uids import key_of
from gungye_wiki.domain.table_files import table_of
from gungye_wiki.ports.protocols import Clock

KNOWN = tuple(COLUMNS)


def _v6_wanted(files: dict[str, bytes], tables: tuple[str, ...]) -> dict[str, bytes]:
    from gungye_wiki.adapters.codec import sqldump6

    wanted_tbls: set[str] = set(tables)
    if "source" in wanted_tbls:
        wanted_tbls.add("source_setting")
    if "node" in wanted_tbls:
        wanted_tbls.add("node_attr_extra")
    if "edge" in wanted_tbls:
        wanted_tbls.add("edge_attr_extra")
    for parent in ("evidence", "chunk"):
        if parent in wanted_tbls:
            wanted_tbls.update({f"{parent}_locator", f"{parent}_locator_extra", f"{parent}_anchor", f"{parent}_anchor_extra"})
    include_del = set(tables) != {"source"}
    if include_del:
        wanted_tbls.add(deletions.TABLE)
    out: dict[str, bytes] = {}
    for name, data in files.items():
        tbl = table_of(name)
        is_wanted = (
            tbl in wanted_tbls
            or ("node" in tables and sqldump6.is_node_subtype(tbl))
            or ("edge" in tables and sqldump6.is_edge_subtype(tbl))
            or (include_del and tbl.startswith("deleted_row_"))
        )
        if is_wanted:
            out[name] = data
        elif not sqldump6.is_sqldump6_table(tbl):
            out[name] = b""
    return out


def _state(folder: Path, files: dict[str, bytes], tables: tuple[str, ...], dump_format: str) -> DumpState:
    """Where a line of a deletion may hide one of the rows, as after two branches were joined, all files are read. It never hides a source."""
    if any(data for name, data in files.items() if table_of(name) == deletions.TABLE) and set(tables) != {"source"}:
        return state_in(folder, files, KNOWN, dump_format)
    if dump_format == "sqldump-6":
        wanted = _v6_wanted(files, tables)
    else:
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
