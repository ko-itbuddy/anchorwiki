"""Committed documents that the wiki has not read, or still holds after they were deleted, for C15.

Of a folder that git keeps, `fs` shows what is committed, as it does to `update.py`. A document counts when its file is
not the one its row was drawn from and reading it now would store other passages than the KB holds, and a deleted one
when `update.py` would take passages of it out, so `update.py` settles whatever is named. A folder that git does not keep
has no committed documents. One that nobody can look at now (`unseen`: not here, empty or closed) is not compared, so
nothing of it counts as deleted.

One run reads `MOST_DOCUMENTS` documents and `MOST_BYTES` of them at most. The others are named as not compared.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.cut_files import rules_for
from gungye_wiki.application.documents_uc import file_hashes
from gungye_wiki.application.ingest_uc import chunk_rows
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.checks import reviewed_chunk_ids
from gungye_wiki.domain.documents import ADAPTER, DOCUMENT
from gungye_wiki.domain.model import Rows, Source, unsafe_relpath
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.not_seen import ClosedByName, closed_name
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import document_of
from gungye_wiki.domain.pieces import Piece, rule_of, same_cut
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.domain.stand_in import in_the_cloud
from gungye_wiki.ports.protocols import EvidenceAdapter, FileSizes, VersionControl, WorkspaceFS

MOST_DOCUMENTS = 200  # that one run of the gate reads, of all sources
MOST_BYTES = 32 * 1024 * 1024  # of those files together, as they lie on disk; a Word or PDF file counts with its own size


@dataclass(frozen=True)
class DocumentReading:
    """What it takes to read documents as `update.py` does."""

    readers: Mapping[str, VersionControl]
    accepted_lines: Collection[str]
    not_kept: Collection[str]  # sources whose folder git does not keep
    unseen: Mapping[str, str]  # sources that nobody can look at now -> why


@dataclass
class DocumentsBehind:
    behind: list[str] = field(default_factory=list)
    not_compared: list[str] = field(default_factory=list)  # a person should look
    not_kept: list[str] = field(default_factory=list)  # nothing to compare, and nothing to do about it


@dataclass
class _Allowance:
    """What one run may still read."""

    documents: int
    size: int

    def take(self, size: int) -> bool:
        if self.documents <= 0 or size > self.size:
            return False
        self.documents -= 1
        self.size -= size
        return True


@dataclass
class _OfSource:
    new: int = 0
    changed: int = 0
    deleted: list[str] = field(default_factory=list)
    unread: list[tuple[str, str]] = field(default_factory=list)  # (file, why it cannot be read)
    skipped: list[str] = field(default_factory=list)  # over what one run reads


def documents_behind(
    fs: WorkspaceFS, pack: Pack, rows: Rows, adapters: dict[str, EvidenceAdapter], reading: DocumentReading, *, kb_dir: str,
) -> DocumentsBehind:
    found = DocumentsBehind()
    hashes = file_hashes(rows)
    allowance = _Allowance(MOST_DOCUMENTS, MOST_BYTES)
    for raw in own_sources(rows.table("source")):
        name = str(raw["name"])
        if pack.adapter_of(str(raw["kind"])) != ADAPTER or not is_read(raw):
            continue
        if name in reading.unseen:
            found.not_compared.append(f"source {name!r} was not compared: {reading.unseen[name]}")
        elif name in reading.not_kept:
            found.not_kept.append(f"{name}: new documents are not looked for, git does not keep its folder")
        else:
            try:
                of = _behind(fs, pack, rows, raw, hashes, adapters, reading, allowance, kb_dir=kb_dir)
            except (OSError, RuntimeError, ValueError) as exc:
                found.not_compared.append(f"source {name!r} was not compared: {exc}")
                continue
            if of.skipped:
                found.not_compared.insert(0, f"source {name!r}: {len(of.skipped)} committed document(s) were not compared, one run reads "
                                             f"at most {MOST_DOCUMENTS} documents and {MOST_BYTES // (1024 * 1024)} MB: {_some(of.skipped)}")
            found.not_compared += [f"source {name!r}: {path} was not compared: {why}" for path, why in of.unread]
            if of.new or of.changed:
                found.behind.append(f"{name}: {of.new} new and {of.changed} changed committed document(s) are not read yet")
            if of.deleted:
                found.behind.append(f"{name}: {len(of.deleted)} deleted committed document(s) are still in the wiki: {_some(of.deleted)}")
    return found


def _some(paths: list[str]) -> str:
    return ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5 else "")


def _behind(
    fs: WorkspaceFS, pack: Pack, rows: Rows, raw: Mapping[str, Any], hashes: Mapping[str, str],
    adapters: dict[str, EvidenceAdapter], reading: DocumentReading, allowance: _Allowance, *, kb_dir: str,
) -> _OfSource:
    """What is behind of one source. Only a file that is not what was read is read again, and only as far as `allowance` goes."""
    name = str(raw["name"])
    src = resolve_source(dict(raw), kb_dir, fs)
    vcs = reading.readers.get(ADAPTER) or reading.readers["none"]
    rules = rules_for(pack, src.kind)
    listed = vcs.list_files(src)
    was = _pieces(rows, name)
    reviewed = reviewed_chunk_ids(rows)
    of = _OfSource(deleted=_deleted(was, listed, vcs.closed_folders(src), reviewed))
    other = [
        path for path in listed
        if not unsafe_relpath(path) and not closed_name(path, src.opens_by_name) and rule_of(path, rules)
        and not _is_as_read(vcs, src, path, hashes.get(new_id(DOCUMENT, name, path)))
    ]
    # What is news for certain is read first: a new file, then one with another hash, then one that has no hash to compare.
    other.sort(key=lambda path: (path in was) + (path in was and not hashes.get(new_id(DOCUMENT, name, path))))
    chosen: list[str] = []
    for path in other:
        (chosen if allowance.take(_size(vcs, src, path)) else of.skipped).append(path)
    if not chosen:
        return of
    again, outcome = chunk_rows(
        fs, pack, dict(reading.readers), adapters, rows,
        kb_dir=kb_dir, source_filter=name, only_if_changed=True, accepted_lines=reading.accepted_lines, only=frozenset(chosen),
    )
    if outcome.errors:
        raise ValueError("; ".join(outcome.errors))
    now = _pieces(again, name)
    # One that is held back now gives no passage; `update.py` takes out those that no person reviewed.
    shut = {path for path in chosen if _to_give_up(was.get(path, []), reviewed) and _held_back(vcs, src, path)}
    differ = [path for path in chosen if path in shut or path in now and not same_cut(was.get(path, []), now[path])]
    of.new, of.changed = sum(path not in was for path in differ), sum(path in was for path in differ)
    of.unread = sorted((path, why) for (_, path), why in outcome.unread.items() if path in chosen)
    return of


def _deleted(
    was: Mapping[str, list[Piece]], listed: Collection[str], closed: Collection[str], reviewed: Collection[str],
) -> list[str]:
    """Documents with passages that are no file any more. Reviewed passages stay for good, so they alone name none."""
    here = {in_the_cloud(path) or path for path in listed}
    shut = tuple(f"{folder}/" for folder in closed)  # what cannot be opened is not deleted
    return sorted(
        path for path, pieces in was.items()
        if path and path not in here and not path.startswith(shut) and _to_give_up(pieces, reviewed))


def _to_give_up(pieces: list[Piece], reviewed: Collection[str]) -> bool:
    """Whether `update.py` would take one of these passages out: a reviewed one stays."""
    return any(str(piece["chunk_id"]) not in reviewed for piece in pieces)


def _held_back(vcs: VersionControl, src: Source, path: str) -> bool:
    """Whether the file is not given out because of what it holds."""
    try:
        vcs.show(src, "", path)
    except ClosedByName as exc:
        return bool(exc.held)
    except (OSError, RuntimeError, ValueError):
        return False
    return False


def _size(vcs: VersionControl, src: Source, path: str) -> int:
    """0 where it cannot be told: reading it then says why."""
    with suppress(OSError, RuntimeError, ValueError):
        return vcs.file_size(src, path) if isinstance(vcs, FileSizes) else 0
    return 0


def _is_as_read(vcs: VersionControl, src: Source, path: str, drawn_from: str | None) -> bool:
    """Whether the file is the one its row was drawn from. One that is no plain text has no such hash, as a Word file:
    reading it as `update.py` does tells what it holds, or why it cannot."""
    if not drawn_from:
        return False
    with suppress(OSError, RuntimeError, ValueError):
        return vcs.blob_sha(src, "", path) == drawn_from
    return False


def _pieces(rows: Rows, source: str) -> dict[str, list[Piece]]:
    found: dict[str, list[Piece]] = {}
    for chunk in rows.table("chunk"):
        if chunk["source"] == source:
            found.setdefault(document_of(json.loads(str(chunk["locator_json"]))), []).append(chunk)
    return found
