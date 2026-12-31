"""What the files of rows said in any commit: the names and ids of other knowledge bases, and addresses of repositories.

With the repository its history reaches everyone who can clone it, so a row that went long ago counts like one that is there. Every file of
rows is read, by its name and not by a list of tables. Up to `sqldump-5` one line holds a whole row. Since then the settings of a source, the
attributes of an item and what a deletion keeps stand in files of their own, and one line says a part of the row.

What could name something and cannot be read is told: it is never taken for a line that names nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

from gungye_wiki.adapters.codec.deletions import TABLE as DELETIONS
from gungye_wiki.adapters.codec.lines import row_of_line
from gungye_wiki.adapters.codec.sqldump6 import _assemble_deleted_row, _decode_scalar, _decode_tree, is_node_subtype, is_sqldump6_table
from gungye_wiki.adapters.vcs.git_env import batch_contents, run_git, stream_git
from gungye_wiki.domain.disclosure import PEER_SOURCE, claims, peers_named
from gungye_wiki.domain.model import TABLE_ORDER, TABLE_SPECS, canonical_json
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.repository import REPOSITORY, not_known_public
from gungye_wiki.domain.row_uids import COLUMN as UID
from gungye_wiki.domain.table_files import name_of, path_of, table_of

_FOLDER = "dumps"
_START = b"INSERT INTO "
_MAY_NAME = (b"kb", REPOSITORY.encode())  # without one of these a line names no knowledge base and holds no whole settings
_SETTINGS, _MORE_ATTRS, _FIELDS = "source_setting", "node_attr_extra", "deleted_row_field"
_SAYS_WHAT = (b"'kind'", b"'source'")  # in a line of a deletion: what the row is, and the columns of a source
_KIND_SAYS_IT = {"source": "name", "evidence": "source"}  # the column that names a knowledge base only when `kind` says so
_Row = dict[str, Any]
_UNREADABLE = (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError)


@dataclass
class Told:
    """Each with the latest commit that brought it."""

    names: dict[str, str] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)  # name of the knowledge base whose id stood there
    addresses: dict[str, str] = field(default_factory=dict)  # source whose repository was not known to be public
    claims: dict[str, set[tuple[str, str]]] = field(default_factory=dict)  # what the rows said of a knowledge base: its id, its visibility
    unread: dict[str, str] = field(default_factory=dict)  # file with something that cannot be read
    broken: bool = False  # git gave no whole answer


def look_through(kb_dir: Path, ids: Mapping[bytes, str], public: Collection[str]) -> Told:
    """`ids`: id -> name of each knowledge base that must not be known here. `public`: addresses that anyone may know."""
    told = Told()
    with stream_git(kb_dir, ["log", "-p", "--cc", "--full-history", "--no-color", "--no-renames", "--format=%x01%H", "HEAD", "--", _FOLDER]) as log:
        now, deleted = "", dict[tuple[str, str, str], _Row]()
        for commit, file, line in _added(log.out):
            if commit != now:
                _judge_deleted(told, now, deleted, public)
                now = commit
            if line is None:
                told.unread.setdefault(path_of(file), commit)
                continue
            for one, name in ids.items():
                if one in line:
                    told.ids.setdefault(name, commit)
            _judge_line(told, commit, file, line, deleted, public)
        _judge_deleted(told, now, deleted, public)
        told.broken = log.failed
    if not told.broken:
        _judge_sources(told, kb_dir, public)
    return told


def _added(out: IO[bytes]) -> Iterator[tuple[str, str, bytes | None]]:
    """(commit, name of the file, line) of each line that a commit brought into a file of rows. None: git does not show the file."""
    commit, name, columns = "", None, 0
    for line in out:
        if line.startswith(b"\x01"):
            commit, name, columns = line[1:11].decode("ascii"), None, 0
        elif line.startswith(b"diff "):
            name, columns = _name_in(line), 0
        elif line.startswith(b"@@"):
            columns = len(line) - len(line.lstrip(b"@")) - 1  # one for each parent
        elif columns:
            signs = line[:columns]
            if name is not None and b"+" in signs and b"-" not in signs:
                yield commit, name, line[columns:].rstrip(b"\r\n")
        elif name is not None and line.startswith(b"Binary files "):
            yield commit, name, None


def _name_in(header: bytes) -> str | None:
    """The name of the file of rows that a line of git is about. None: it is none of ours."""
    place = header.rstrip(b'"\r\n').rpartition(f"{_FOLDER}/".encode())[2]
    return name_of(place.decode("utf-8", "replace"))


def _judge_line(told: Told, commit: str, file: str, line: bytes, deleted: dict[tuple[str, str, str], _Row], public: Collection[str]) -> None:
    if not any(word in line for word in _MAY_NAME) and not (table_of(file) == _FIELDS and any(word in line for word in _SAYS_WHAT)):
        return
    try:
        if not line.startswith(_START):
            raise ValueError("no row")
        said, table = line.decode("utf-8"), line.split(b'"', 2)[1].decode("utf-8")
        if table == _MORE_ATTRS or is_node_subtype(table):
            _note(told, commit, "node", {"id": "", "attrs_json": said}, public)
        elif table == _FIELDS:
            row = row_of_line(said, table)
            deleted.setdefault((row["deleted_row_uid"], row["tbl"], row["item_key"]), {})[row["field"]] = _decode_scalar(
                row["val_type"], row["val_text"], row["val_int"], row["val_real"])
        elif table == DELETIONS:
            row = row_of_line(said, table)
            _note(told, commit, "review", {"row_key": row["row_key"]}, public)  # the key names one also when a purge took the rest
            if "content" in row:
                for _, tables in Deletions([row]).held():
                    for held, items in tables.items():
                        for item in items:
                            _note(told, commit, held, item, public)
        elif table in TABLE_ORDER:
            _note(told, commit, table, {"attrs_json": ""} | row_of_line(said, table), public, alone=False)
        elif not is_sqldump6_table(table):
            raise ValueError("nobody here knows what this table says")
    except _UNREADABLE:
        told.unread.setdefault(path_of(file), commit)


def _judge_deleted(told: Told, commit: str, deleted: dict[tuple[str, str, str], _Row], public: Collection[str]) -> None:
    """The rows that the deletions of one commit keep, put together from the lines of their columns; empties `deleted`."""
    for (_, table, _), said in deleted.items():
        try:
            there = {column: value for column, value in _assemble_deleted_row(table, said).items() if value is not None}
            row = dict.fromkeys(TABLE_SPECS[table][0], "") | there  # a column without a line here names nothing
            if "kind" not in said and str(row.get(_KIND_SAYS_IT.get(table, ""), "")).startswith(PEER_SOURCE):
                raise ValueError("nothing says whether this is a knowledge base")
            _note(told, commit, table, row, public)
        except _UNREADABLE:
            told.unread.setdefault(path_of(_FIELDS), commit)
    deleted.clear()


def _note(told: Told, commit: str, table: str, row: _Row, public: Collection[str], alone: bool = True) -> None:
    """`alone`: nobody else looks at the settings of this source."""
    for name in peers_named(table, row):
        told.names.setdefault(name, commit)
    if table == "source" and alone:
        for name, address in not_known_public([row]).items():
            if address not in public:
                told.addresses.setdefault(name, commit)
        for name, claim in claims([row]).items():
            told.claims.setdefault(name, set()).add(claim)


def _judge_sources(told: Told, kb_dir: Path, public: Collection[str]) -> None:
    """The sources as they were after each commit that changed one. Their settings stand in lines that say little alone: whether an
    address is public stands in another line than the address, and a merge can bring the two together without a line of its own."""
    gone = set[str]()
    known: dict[tuple[bytes, ...], list[_Row]] = {}
    for commit, files in _states(told, kb_dir):
        if files not in known:
            known[files] = list(_sources(told, commit, files))
        here = set[str]()
        for row in known[files]:
            here |= {name for name, address in not_known_public([row]).items() if address not in public}
            for name, claim in claims([row]).items():
                told.claims.setdefault(name, set()).add(claim)
        for name in here - gone:
            told.addresses[name] = commit  # from the newest commit back to the one that brought it
        gone |= told.addresses.keys() - here


def _states(told: Told, kb_dir: Path) -> Iterator[tuple[str, tuple[bytes, ...]]]:
    """(commit, what the files of sources held then), the newest first."""
    tables = ("source", _SETTINGS)
    done = run_git(kb_dir, ["log", "-m", "--full-history", "--name-only", "--no-color", "--no-renames", "--format=%x01%H", "HEAD", "--",
                            *(f"{_FOLDER}/{place}" for table in tables for place in (path_of(table), table))])
    commits, names = dict[str, None](), set[str]()
    for line in done.stdout.splitlines():
        if line.startswith(b"\x01"):
            commits[line[1:].decode("ascii")] = None
        elif (name := _name_in(line)) and table_of(name) in tables:
            names.add(name)
    asked = [f"{commit}:./{_FOLDER}/{path_of(name)}" for commit in commits for name in sorted(names)]
    if done.returncode or not asked:
        told.broken = done.returncode != 0
        return
    held = run_git(kb_dir, ["cat-file", "--batch-check=%(objecttype) %(objectname)"], input="".join(f"{one}\n" for one in asked).encode())
    kinds = [line.split() for line in held.stdout.splitlines()]
    if held.returncode or len(kinds) != len(asked):
        told.broken = True
        return
    blobs = [words[1] if words[0] == b"blob" else b"" for words in kinds]  # b"": the commit has no such file
    texts = _texts(kb_dir, {blob for blob in blobs if blob})
    if texts is None:
        told.broken = True
        return
    for at, commit in enumerate(commits):
        yield commit[:10], tuple(texts[blob] for blob in blobs[at * len(names) : (at + 1) * len(names)] if blob)


def _texts(kb_dir: Path, blobs: Collection[bytes]) -> dict[bytes, bytes] | None:
    """None: git did not give all of them whole."""
    if not blobs:
        return {}
    done = run_git(kb_dir, ["cat-file", "--batch"], input=b"".join(blob + b"\n" for blob in blobs))
    try:
        return dict(zip(blobs, batch_contents(done.stdout, len(blobs)), strict=True)) if done.returncode == 0 else None
    except (ValueError, IndexError):  # one of them is missing there
        return None


def _sources(told: Told, commit: str, files: Iterable[bytes]) -> Iterator[_Row]:
    """The rows with their settings, whichever format wrote them. Settings without a row count as those of a source without a name."""
    rows, settings = list[_Row](), dict[str, list[_Row]]()
    for line in (line.rstrip(b"\r") for text in files for line in text.split(b"\n") if line.strip()):
        try:
            said, table = line.decode("utf-8"), line.split(b'"', 2)[1].decode("utf-8")
            row = row_of_line(said, table)
            if table == _SETTINGS:
                settings.setdefault(row["source_uid"], []).append(row)
            else:
                rows.append(row | {"name": row["name"], "kind": row["kind"]})  # KeyError: it says no source
        except _UNREADABLE:
            told.unread.setdefault(path_of("source"), commit)
    for row in rows:
        if "settings_json" not in row:
            row["settings_json"] = _whole(told, commit, settings.pop(row.get(UID, ""), []))
        yield row
    for uid, lines in settings.items():
        yield {"name": uid, "kind": "", "settings_json": _whole(told, commit, lines)}


def _whole(told: Told, commit: str, lines: list[_Row]) -> str:
    try:
        return str(canonical_json(_decode_tree(lines)))
    except _UNREADABLE:
        told.unread.setdefault(path_of(_SETTINGS), commit)
        return ""
