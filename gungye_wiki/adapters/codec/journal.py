"""The journal of a write: the new files are staged beside the dumps, one rename of the COMMIT mark makes them count,
and whoever takes the lock next finishes a write that was stopped or throws away one that never counted."""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path

from gungye_wiki.adapters.state_lock import refuse_lost_lock
from gungye_wiki.adapters.system.open_files import deletes_open_files
from gungye_wiki.adapters.codec.on_disk import refuse_linked
from gungye_wiki.adapters.codec.with_git import refuse_while_git_writes
from gungye_wiki.adapters.vcs.state_folder import refuse_unknown_journal
from gungye_wiki.domain.faults import ChangedMeanwhile
from gungye_wiki.domain.table_files import name_of, name_staged, staged_as, table_of


def _fsync_write(path: Path, data: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _journal_dir(base: Path) -> Path:
    return base.parent / ".state" / "dumps-journal"


def split(base: Path, journal: Path, entries: Iterable[list[str]]) -> tuple[list[str], list[str]]:
    """The files of a committed write that are as it wants them already, and those that still wait: every new one was staged before COMMIT."""
    arrived, waiting = list[str](), list[str]()
    for name, *ids in entries:
        waits = (base / name).is_file() if _goes(ids) else (journal / staged_as(name)).is_file()
        (waiting if waits else arrived).append(name)
    return arrived, waiting


@contextmanager
def with_ids(base: Path, table: tuple[str, str] | None) -> Iterator[None]:
    """A write that moves ids: the table of them, by name and text, stands beside the dumps in the block, and stays if a write is committed
    there or none was needed. The deletions are read by it, so it is there before the write. Until then the journal names it: whoever finds a journal without
    COMMIT takes the table away with it."""
    if table is None:
        yield
        return
    name, data = table[0], table[1].encode("utf-8")
    journal = _journal_dir(base.resolve())
    if not _is_ids(name) or (base.parent / name).is_symlink():
        raise ValueError(f"{name} is no file of moved ids")
    journal.mkdir(parents=True)
    try:
        _fsync_write(journal / _IDS, f"{name} {_blob(data)}".encode())
        _fsync_write(journal / f"{name}.tmp", data)
        os.replace(journal / f"{name}.tmp", base.parent / name)
        yield
    except BaseException as exc:
        if journal.is_dir() and not (journal / "COMMIT").exists():
            _throw_away(base, journal)
        elif isinstance(exc, ChangedMeanwhile):  # the journal went with the folder that somebody deleted
            _take_back(base, name, _blob(data))
        raise
    if journal.is_dir():  # no file says anything else under the new ids
        shutil.rmtree(journal)


def _throw_away(base: Path, journal: Path) -> None:
    """A write that was never committed, with the table of ids that it brought."""
    if _is_plain(journal / _IDS):
        name, _, blob = (journal / _IDS).read_text(encoding="utf-8", errors="replace").partition(" ")
        _take_back(base, name, blob)
    shutil.rmtree(journal)


def _take_back(base: Path, name: str, blob: str) -> None:
    table = base.parent / name
    if _is_ids(name) and _is_plain(table) and _content_id(table) == blob:
        table.unlink()


def _is_ids(name: str) -> bool:
    """Whether a table of moved ids can have this name, which names no other folder."""
    said = name.removeprefix("id-migration-").removesuffix(".json").replace("-", "")
    return name.startswith("id-migration-") and name.endswith(".json") and said.isascii() and said.isalnum()


def _is_plain(path: Path) -> bool:
    return path.is_file() and not path.is_symlink()


_TRIES = 40
_DELETED = "deleted_row"
_IDS = "IDS"  # beside COMMIT: the table of moved ids that belongs to this write
_NONE = "-"  # in COMMIT: there was no file, or there is none after the write


def _goes(ids: list[str]) -> bool:
    """Whether the write takes this file away, as the one file of a table that lies in parts now."""
    return ids[1:] == [_NONE]


def _blob(data: bytes) -> str:
    from gungye_wiki.adapters.store.stamps import blob_of  # here: only a write and the finishing of one need it, and it brings Peewee

    return blob_of(data)


def _content_id(path: Path) -> str:
    from gungye_wiki.adapters.codec.compression import read_dump

    return _blob(read_dump(path)) if path.is_file() else _NONE


def _ways_out(base: Path, journal: Path, entries: list[list[str]]) -> str:
    """What a person can do where the waiting write cannot be finished as it is."""
    arrived, waiting = split(base, journal, entries)
    if not arrived or not waiting:
        return f"to keep the files as they are now, delete the folder {journal}, where the write waits, and make the change again"
    return (f"part of the write has arrived in {base} ({', '.join(arrived)}), the rest is only in {journal} ({', '.join(waiting)}). "
            "First way: put the changed file back as it was when the write was stopped, from git or a copy; the next command then finishes the "
            "write. If you delete that folder instead, the rest is lost, and a row that the write took from one file to another can be gone for good")


def _refuse_changed(base: Path, journal: Path, entries: list[list[str]]) -> None:
    """ValueError where finishing would write over what came since, or would leave a file of the write out.

    Each entry of COMMIT is a name with the content ids before and after; a name alone is of a program before these ids."""
    left = _ways_out(base, journal, entries)
    for name, *ids in entries:
        if not ids:
            continue
        before, after = ids
        now = _content_id(base / name)
        if _goes(ids) or (journal / staged_as(name)).is_file():
            if now not in (before, after):
                raise ValueError(f"{base / name} changed after a write was stopped, so nothing was moved: {left}")
        elif now != after:
            raise ValueError(f"{base / name} is not what the stopped write made and its staged copy is gone, so nothing was moved: {left}")


def _insist(target: Path, act: Callable[[], None]) -> None:
    """Where an open file cannot be replaced or deleted, most programs hold it for a moment only."""
    for left in reversed(range(_TRIES)):
        try:
            return act()
        except PermissionError as exc:
            if not left:
                why = f"you have no right to write into {target.parent}" if deletes_open_files() else "most often because another program holds it open"
                raise ValueError(f"{target} cannot be replaced, {why} ({exc.strerror}); "
                                 "the write is kept and the next command finishes it") from None
            time.sleep(0.05)


def _refuse_places(base: Path, names: Iterable[str]) -> None:
    """ValueError where the folder of a part is a link, or something else than a folder: nothing is written behind it."""
    for folder in {(base / name).parent for name in names} - {base}:
        if os.path.lexists(folder):
            refuse_linked(folder)
            if not folder.is_dir():
                raise ValueError(f"{folder} is in the way: the parts of a table have to lie there")


def _recover(base: Path, tables: tuple[str, ...], *, own: bool = False) -> None:
    """Finish a committed write, or throw away one that never committed. Caller holds the lock.

    `own` is for the write that this process has just staged; any other has to be from this machine."""
    from gungye_wiki.adapters.codec.sqldump6 import is_sqldump6_table

    def ours(name: str | None) -> bool:
        if name is None:
            return False
        tbl = table_of(name)
        return tbl in tables or is_sqldump6_table(tbl)

    journal = _journal_dir(base)
    if not journal.is_dir():
        if own:
            raise FileNotFoundError(journal)
        return
    commit = journal / "COMMIT"
    entries = [line.split() for line in commit.read_text(encoding="utf-8").splitlines() if line.strip()] if _is_plain(commit) else []
    names = [entry[0] for entry in entries]
    # All of it is looked at before anything moves: a KB from someone else can bring a journal.
    found = list(journal.iterdir())
    if not (
        all(_is_plain(path) for path in found)
        and all(path.name in {"COMMIT", "COMMIT.tmp", _IDS} or ours(name_staged(path.name)) or _is_ids(path.name.removesuffix(".tmp")) for path in found)
        and all(ours(name_of(name)) for name in names)
        and all(len(entry) in (1, 3) for entry in entries)
    ):
        raise ValueError(
            f"{journal} is not what this program writes (a name that is no dump file, or a link); "
            "nothing was moved. If you do not know where it comes from, delete that folder"
        )
    if names and not own:
        refuse_unknown_journal(base.parent)
        refuse_while_git_writes(base)
        _refuse_changed(base, journal, entries)
    _refuse_places(base, names)
    for name, *ids in entries:  # in the order of COMMIT
        staged, target = journal / staged_as(name), base / name
        if _goes(ids):
            _insist(target, partial(target.unlink, missing_ok=True))
        elif staged.is_file():
            target.parent.mkdir(exist_ok=True)
            _insist(target, partial(os.replace, staged, target))
        elif own:
            raise FileNotFoundError(staged)
    for folder in {(base / name).parent for name, *ids in entries if _goes(ids)} - {base}:
        with suppress(OSError):  # it holds files that are not ours
            folder.rmdir()
    if names:
        (journal / _IDS).unlink(missing_ok=True)  # the table has arrived with the rows
        shutil.rmtree(journal)
    else:
        _throw_away(base, journal)


def _move_order(name: str, data: bytes | None, restores: bool, has_deleted: bool) -> tuple[bool, int, str]:
    """Crash-safe move order across split `sqldump-6` files.

    Deletes move `deleted_row_field` -> `deleted_row_item` -> `deleted_row` -> other
    `deleted_row_*` (moves/filled/migrations) -> detail -> core, so no prefix leaves a
    `deleted_row_item` without fields or a migration/move line without its `deleted_row`.
    Restores reverse that order: detail -> core -> other `deleted_row_*` -> `deleted_row`
    -> `deleted_row_item` -> `deleted_row_field`.
    """
    from gungye_wiki.domain.model import SIDE_SPECS, TABLE_SPECS

    tbl = table_of(str(name_of(name)))
    is_unlink = data is None
    deleting = has_deleted and not restores
    if tbl == f"{_DELETED}_field":
        rank = 0 if deleting else 5
    elif tbl == f"{_DELETED}_item":
        rank = 1 if deleting else 4
    elif tbl == _DELETED:
        rank = 2 if deleting else 3
    elif tbl.startswith(f"{_DELETED}_"):
        rank = 3 if deleting else 2
    elif tbl not in TABLE_SPECS and tbl not in SIDE_SPECS:
        rank = 4 if deleting else 0
    else:
        rank = 5 if deleting else 1
    return (is_unlink, rank, name)


def _replace(
    base: Path, tables: tuple[str, ...], changed: Mapping[str, bytes | None], check: Callable[[Path], None] | None = None,
    known: Mapping[str, str] | None = None, *, restores: bool = False,
) -> None:
    """`changed`: the way of a file from `base` on -> its new content, None where it goes: files go last, so that until the end a table that
    is divided otherwise now is there twice, which nobody reads. `known`: the content ids of the files as they are, for who has them already;
    one that is not named is not there.

    What was deleted is written before the rows leave their own files, and says that they live again only after they are back there
    (`restores`): so each row is in one of the two after every single file."""
    # All-or-nothing: stage every file, commit with one rename, then move them into place.
    # A crash before COMMIT keeps the old set; after it, the next lock finishes the new set.
    refuse_while_git_writes(base)
    refuse_lost_lock(base.resolve().parent)
    _refuse_places(base.resolve(), changed)
    has_deleted = any(table_of(str(name_of(name))) == _DELETED for name in changed)
    changed = {name: changed[name] for name in sorted(changed, key=lambda name: _move_order(name, changed[name], restores, has_deleted))}
    from gungye_wiki.adapters.codec.compression import dump_options, encode, validate_encoded

    mode, _ = dump_options(base.parent)
    after = {name: _NONE if data is None else _blob(data) for name, data in changed.items()}
    journal = _journal_dir(base.resolve())
    journal.mkdir(parents=True, exist_ok=(journal / _IDS).is_file())
    try:
        try:
            for name, data in changed.items():
                if data is not None:
                    staged = journal / staged_as(name)
                    packed = encode(data, mode, label=name)
                    validate_encoded(packed, name)
                    _fsync_write(staged, packed)
            if check:
                check(journal)
        except BaseException:
            if journal.is_dir():
                _throw_away(base, journal)
            raise
        held = [f"{name} {_content_id(base / name) if known is None else known.get(name, _NONE)} {blob}" for name, blob in after.items()]
        _fsync_write(journal / "COMMIT.tmp", "\n".join(held).encode("utf-8"))
        refuse_lost_lock(base.resolve().parent)
        os.replace(journal / "COMMIT.tmp", journal / "COMMIT")
        _recover(base.resolve(), tables, own=True)
    except FileNotFoundError:
        _refuse_unwritten(base, after)


def _refuse_unwritten(base: Path, wanted: Mapping[str, str]) -> None:
    """The journal vanished under a write: the files themselves say whether it has arrived."""
    arrived = [name for name, blob in wanted.items() if _content_id(base / name) == blob]
    gone = f"the folder {base.parent / '.state'} or a file in it was deleted while this was written, as git clean does"
    if not arrived:
        raise ChangedMeanwhile(f"{gone}; nothing was written, run this again")
    if left := sorted(wanted.keys() - arrived):
        raise ValueError(f"{gone}: {', '.join(arrived)} in {base} have the new rows, {', '.join(left)} have not. Put these files back from git or "
                         "a copy, all of them, then run this again")
