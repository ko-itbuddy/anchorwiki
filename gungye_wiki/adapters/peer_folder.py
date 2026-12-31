"""Another KB of the user's list, read as files in its folder.

It may have come from anyone. So nothing is written, locked or finished there, no program is started,
no link is followed, sizes have a limit, and a message never repeats what a file holds or where it lies:
an answer that quotes it may go to other people.
"""

from __future__ import annotations

import json
import os
import stat
import tomllib
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from functools import cache
from os.path import isdir  # those of Path stop with an error below a closed folder
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.codec.deletions import TABLE as DELETIONS, nodes_of
from gungye_wiki.adapters.codec.on_disk import leads_away
from gungye_wiki.adapters.codec.settled import Moment, Unsettled, settled
from gungye_wiki.adapters.codec.sqldump import rows_in
from gungye_wiki.adapters.codec.with_git import merge_is_open
from gungye_wiki.adapters.peers import read_list
from gungye_wiki.adapters.seen_kbs import seen
from gungye_wiki.domain.disclosure import STAND_IN, Peer
from gungye_wiki.domain.model import DUMP_FORMATS, OLD_FORMATS, Rows
from gungye_wiki.domain.peer_items import BOOKKEEPING, PeerReading, items_of
from gungye_wiki.domain.peers import Identity, ListedKB, identity_of, identity_problems
from gungye_wiki.domain.removal import Deletions, Move, NewId, follow, in_order, take_out
from gungye_wiki.domain.row_time import as_text, newest_of
from gungye_wiki.domain.table_files import by_table, fault, name_of, path_of, table_of

TABLES = ("node", "evidence", "review", "source")  # what an item is made of, and where its evidence lies
TIMES = "row_time"
_ITEMS = TABLES[:3]
MAX_SETTINGS = 64 * 1024
MAX_DUMPS = 256 * 1024 * 1024  # all files that are read of one KB
EMPTY = "its dumps are empty: no item is recorded there"
_TRIES, _PAUSE = 5, 0.1
_NEWER = "it was written by a newer version of Gungye Wiki; update this one"
_OLDER = "it has an older format; whoever keeps it runs scripts/migrate.py --format"


class _NotRead(Exception):
    """The reason, in words of this program only."""


class _Passing(_NotRead):
    """One that a write brings about for a moment."""


def place_of(kb_id: str) -> ListedKB | str:
    """Where a KB lies on this machine and whether the user trusts it, or why that is not known.

    Every reader of another KB asks here and nowhere else, by the id. The user's list goes first. Without it
    one copy that was seen here is read as data, with an empty name; among several nobody can tell the right one.
    """
    try:
        listed = read_list()
    except ValueError:
        return "your list of knowledge bases cannot be used; run: uv run scripts/peers.py list"
    if entry := next((kb for kb in listed if kb.id == kb_id), None):
        return entry
    copies = [kb for kb in seen() if kb.id == kb_id]
    if len(copies) == 1:
        return ListedKB("", copies[0].path, kb_id)
    if copies:
        return f"{len(copies)} copies of it are on this computer and none is on your list; see them: uv run scripts/peers.py list --copies"
    return "it is not on your list of knowledge bases on this machine"


class PeerFolders:
    """Each KB is read once, so that everything one command says of it is of the same moment."""

    def __init__(self) -> None:
        self._read: dict[str, PeerReading] = {}

    def read(self, kb_id: str) -> PeerReading:
        if kb_id not in self._read:
            place = place_of(kb_id)
            self._read[kb_id] = PeerReading(Peer("", kb_id, problem=place)) if isinstance(place, str) else read_folder(place)
        return self._read[kb_id]


def read_folder(entry: ListedKB) -> PeerReading:
    who = Identity()
    try:
        kb = Path(entry.path).resolve()
        if not isdir(kb):
            raise _NotRead("its folder is not there")
        who, form = _settings(kb, entry)
        tables = _tables(kb, form)
        times = tables.pop(TIMES, [])
        deletions = Deletions(tables.pop(DELETIONS, []))
        # As in that KB itself: nobody sees what a merge brought back beside its deletion.
        rows = take_out(Rows({table: tables[table] for table in TABLES}), deletions.keys())[0]
        items, whole = items_of(rows)
        whole = whole and bool(items)  # without any, only what is said to be deleted is known to be gone
        peer = Peer(entry.name, entry.id, who.visibility, path=entry.path, listed=bool(entry.name))
        now = as_text(datetime.now(timezone.utc))
        return PeerReading(peer, items, {str(s["name"]): s for s in rows.table("source")}, min(max(newest_of(times), deletions.newest()), now), now,
                           whole, deletions, _moved_ids(kb))
    except _NotRead as exc:
        problem = str(exc)
    except Exception as exc:  # noqa: BLE001  # whatever a file made go wrong, it was not read; its words stay out
        problem = f"its files cannot be used ({type(exc).__name__})"
    return PeerReading(Peer(entry.name, entry.id, who.visibility, problem, entry.path, bool(entry.name)))


def _moved_ids(kb: Path) -> NewId:
    """Old id -> the one of now. The tables may be large, so they are read when an item is missing, once."""

    @cache
    def ids() -> NewId | str:
        try:
            left, moves = MAX_DUMPS, []
            for name in sorted(p.name for p in _listed(kb) if p.name.startswith("id-migration-") and p.suffix == ".json"):
                data = _bytes_of(kb, name, left)
                left -= len(data)
                table = json.loads(data)
                moves.append(Move(name, nodes_of(table), frozenset(table.get("after", ()))))
            return follow(in_order(moves), ())
        except Exception:  # noqa: BLE001  # as in `read_folder`
            return "it is not there under this id, and the file that says which ids moved there cannot be used"

    def new(item_id: str) -> str:
        if isinstance(found := ids(), str):
            raise ValueError(found)
        return found(item_id)

    return new


def _settings(kb: Path, entry: ListedKB) -> tuple[Identity, str]:
    """Who it is, and its format."""
    try:
        data = tomllib.loads(_bytes_of(kb, "kb.toml", MAX_SETTINGS).decode("utf-8"))
    except (ValueError, RecursionError):
        raise _NotRead("its kb.toml is not valid") from None
    if identity_problems(data.get("kb")):
        raise _NotRead("its kb.toml does not say properly who it is")
    who = identity_of(data.get("kb"))
    if who.id != entry.id:
        raise _NotRead("another KB lies in its folder now (the id differs)")
    codec = data.get("codec", "sqldump")
    if isinstance(codec, str) and codec in OLD_FORMATS:
        raise _NotRead(_OLDER)
    if not isinstance(codec, str) or codec not in DUMP_FORMATS:
        raise _NotRead(_NEWER)
    return who, codec


def count_folder(entry: ListedKB) -> tuple[int, str]:
    """Count live peer items by reading only `node` and `deleted_row` dumps. Returns `(count, problem)`."""
    try:
        kb = Path(entry.path).resolve()
        if not isdir(kb):
            raise _NotRead("its folder is not there")
        _, form = _settings(kb, entry)
        known = DUMP_FORMATS[form]
        wanted = ("node", DELETIONS) if DELETIONS in known else ("node",)
        files = _settled(kb, known, form, wanted)
        has_nodes = any(data.strip() for name, data in files.items() if table_of(name) == "node")
        if not has_nodes:
            if not any(data.strip() for data in files.values()):
                raise _NotRead(EMPTY)
            return 0, ""
        try:
            tables = rows_in(files, known, form)
        except ValueError as exc:
            raise _NotRead(f"its dumps are not what Gungye Wiki writes: {exc}") from None
        deletions = Deletions(tables.pop(DELETIONS, []))
        rows = take_out(Rows({"node": tables.get("node", [])}), deletions.keys())[0]
        count = sum(
            1 for row in rows.table("node")
            if row["type"] not in BOOKKEEPING and not str(row["id"]).startswith(STAND_IN)
        )
        return count, ""
    except _NotRead as exc:
        return 0, str(exc)
    except Exception as exc:  # noqa: BLE001  # match read_folder: never leak file contents
        return 0, f"its files cannot be used ({type(exc).__name__})"


def _tables(kb: Path, form: str) -> dict[str, list[dict[str, Any]]]:
    known = DUMP_FORMATS[form]
    files = _settled(kb, known, form)
    if not any(data for name, data in files.items() if table_of(name) in (*_ITEMS, DELETIONS)):
        raise _NotRead(EMPTY)
    try:
        return rows_in(files, known, form)
    except ValueError as exc:  # names a table and a line, never what stands there
        raise _NotRead(f"its dumps are not what Gungye Wiki writes: {exc}") from None


def detail_files_for(there: Mapping[str, list[str]], tables: Sequence[str], form: str) -> list[str]:
    """Format-specific companion dump file names read alongside `tables`."""
    if form != "sqldump-6":
        return []
    from gungye_wiki.adapters.codec.sqldump6 import is_edge_subtype, is_node_subtype

    extra: list[str] = []
    fixed = {
        "source": ("source_setting",),
        "node": (
            "node_attr_extra",
            "node_function_signature",
            "node_function_param",
            "node_gap_candidate",
            "node_table_key",
            "node_table_key_column",
            "node_source_index_entry",
        ),
        "edge": ("edge_attr_extra",),
        "evidence": ("evidence_locator", "evidence_locator_extra", "evidence_anchor", "evidence_anchor_extra"),
        "chunk": ("chunk_locator", "chunk_locator_extra", "chunk_anchor", "chunk_anchor_extra"),
        DELETIONS: (
            f"{DELETIONS}_move",
            f"{DELETIONS}_item",
            f"{DELETIONS}_field",
            f"{DELETIONS}_filled",
            f"{DELETIONS}_migration",
        ),
    }
    for table in tables:
        for child in fixed.get(table, ()):
            extra.extend(there.get(child, ()))
        if table == "node":
            for child_tbl, names in there.items():
                if is_node_subtype(child_tbl):
                    extra.extend(names)
        elif table == "edge":
            for child_tbl, names in there.items():
                if is_edge_subtype(child_tbl):
                    extra.extend(names)
    return extra


def _settled(kb: Path, known: tuple[str, ...], form: str, only: tuple[str, ...] | None = None) -> dict[str, bytes]:
    """The files of one moment. A write replaces them one after another."""
    dumps = _folder_of(kb, "dumps")
    tables = list(only) if only is not None else [*TABLES, *(table for table in (TIMES, DELETIONS) if table in known)]
    is_v6 = form == "sqldump-6"
    if is_v6:
        from gungye_wiki.adapters.codec.sqldump6 import is_sqldump6_table

    def moment() -> Moment[tuple[dict[str, list[str]], list[str], list[tuple[int, int, int] | None]]]:
        there = by_table(_names(dumps, known))
        wanted = [name for table in tables for name in there.get(table, [table])]
        wanted.extend(detail_files_for(there, tables, form))
        return Moment(_write_waits(kb), (there, wanted, _marks(dumps, wanted)))

    def read(now: Moment[tuple[dict[str, list[str]], list[str], list[tuple[int, int, int] | None]]]) -> dict[str, bytes]:
        there, wanted, _ = now.files
        if any(table not in known and not (is_v6 and is_sqldump6_table(table)) for table in there):
            raise _NotRead(_NEWER)
        if now.waits:
            raise _Passing
        files, left = {}, MAX_DUMPS
        for name in wanted:
            if name == DELETIONS and not os.path.lexists(dumps / path_of(name)):
                continue  # the first deletion makes it
            files[name] = _bytes_of(dumps, path_of(name), left)
            left -= len(files[name])
        merging = merge_is_open(dumps)
        if problem := next((said for table in tables if (said := fault(table, there.get(table, ()), merging=merging))), ""):
            raise _Passing(f"its dumps are not what Gungye Wiki writes: {problem}")
        return files

    try:
        return settled(moment, read, (_Passing,), looks=_TRIES, pause=_PAUSE)
    except Unsettled as exc:
        raise _NotRead(
            "a write there is not finished; the next command in that KB finishes it" if exc.waits else "it is being written at this moment"
        ) from None


def _write_waits(kb: Path) -> bool:
    return os.path.lexists(_folder_of(kb, ".state", needed=False) / "dumps-journal" / "COMMIT")


def _listed(folder: Path) -> list[Path]:
    try:
        return list(folder.iterdir())
    except (FileNotFoundError, PermissionError) as exc:
        raise _Passing(f"its folder {folder.name} cannot be read ({type(exc).__name__})") from None
    except OSError as exc:
        raise _NotRead(f"its folder {folder.name} cannot be read ({type(exc).__name__})") from None


def _names(dumps: Path, known: tuple[str, ...]) -> list[str]:
    """The names of all files with rows. A folder of parts that is a link is refused; another one is none of ours."""
    paths = [path.name for path in _listed(dumps)]
    for folder in sorted(name for name in paths if name_of(name) is None and isdir(dumps / name)):
        if folder in known or not leads_away(dumps / folder):
            paths += [f"{folder}/{path.name}" for path in _listed(_folder_of(dumps, folder))]
    return sorted(name for path in paths if (name := name_of(path)) is not None)


def _marks(folder: Path, names: list[str]) -> list[tuple[int, int, int] | None]:
    """Changes when one of the files is replaced or written."""
    found: list[tuple[int, int, int] | None] = []
    for name in names:
        try:
            now = os.lstat(folder / path_of(name))
            found.append((now.st_ino, now.st_size, now.st_mtime_ns))
        except OSError:
            found.append(None)
    return found


def _folder_of(kb: Path, name: str, needed: bool = True) -> Path:
    folder = kb / name
    if leads_away(folder):
        raise _NotRead(f"its folder {name} is a link, and links are not followed in a KB of someone else")
    if needed and not isdir(folder):
        raise _Passing(f"its folder {name} is not there")
    return folder


def _bytes_of(folder: Path, name: str, limit: int) -> bytes:
    path = folder / name
    if path.is_symlink():
        raise _NotRead(f"its {name} is a link, and links are not followed in a KB of someone else")
    # Without waiting: what lies there may be a pipe that nobody writes to.
    flags = os.O_RDONLY | sum(getattr(os, flag, 0) for flag in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY", "O_CLOEXEC"))
    try:
        if isdir(path):
            raise _NotRead(f"its {name} is not a file")
        with os.fdopen(os.open(path, flags), "rb") as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise _NotRead(f"its {name} is not a file")
            data = file.read(limit + 1)
    except FileNotFoundError:
        raise _Passing(f"its {name} is not there") from None
    except PermissionError as exc:
        raise _Passing(f"its {name} cannot be read ({type(exc).__name__})") from None
    except OSError as exc:
        raise _NotRead(f"its {name} cannot be read ({type(exc).__name__})") from None
    if len(data) > limit:
        raise _NotRead(f"its {name} is larger than this program reads of another KB")
    return data
