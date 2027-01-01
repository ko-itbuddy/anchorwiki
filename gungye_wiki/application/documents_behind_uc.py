"""Committed documents that the wiki has not read, for C15.

Of a folder that git keeps, `fs` shows what is committed, as it does to `update.py`. A document counts when its file is
not the one its row was drawn from and reading it now would store other passages than the KB holds, so `update.py` settles
whatever is named. A folder that git does not keep has no committed documents.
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
from gungye_wiki.domain.documents import ADAPTER, DOCUMENT
from gungye_wiki.domain.model import Rows, Source, unsafe_relpath
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.not_seen import closed_name
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import document_of
from gungye_wiki.domain.pieces import Piece, rule_of, same_cut
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.ports.protocols import EvidenceAdapter, VersionControl, WorkspaceFS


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


def documents_behind(
    fs: WorkspaceFS, pack: Pack, rows: Rows, adapters: dict[str, EvidenceAdapter], reading: DocumentReading, *, kb_dir: str,
) -> DocumentsBehind:
    found = DocumentsBehind()
    hashes = file_hashes(rows)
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
                new, changed, unread = _behind(fs, pack, rows, raw, hashes, adapters, reading, kb_dir=kb_dir)
            except (OSError, RuntimeError, ValueError) as exc:
                found.not_compared.append(f"source {name!r} was not compared: {exc}")
                continue
            found.not_compared += [f"source {name!r}: {path} was not compared: {why}" for path, why in unread]
            if new or changed:
                found.behind.append(f"{name}: {new} new and {changed} changed committed document(s) are not read yet")
    return found


def _behind(
    fs: WorkspaceFS, pack: Pack, rows: Rows, raw: Mapping[str, Any], hashes: Mapping[str, str],
    adapters: dict[str, EvidenceAdapter], reading: DocumentReading, *, kb_dir: str,
) -> tuple[int, int, list[tuple[str, str]]]:
    """(new, changed, (file, why it cannot be read)) of one source. Its texts are cut only when a file is not what was read."""
    name = str(raw["name"])
    src = resolve_source(dict(raw), kb_dir, fs)
    vcs = reading.readers.get(ADAPTER) or reading.readers["none"]
    rules = rules_for(pack, src.kind)
    other = [
        path for path in vcs.list_files(src)
        if not unsafe_relpath(path) and not closed_name(path) and rule_of(path, rules)
        and not _is_as_read(vcs, src, path, hashes.get(new_id(DOCUMENT, name, path)))
    ]
    if not other:
        return 0, 0, []
    again, outcome = chunk_rows(
        fs, pack, dict(reading.readers), adapters, rows,
        kb_dir=kb_dir, source_filter=name, only_if_changed=True, accepted_lines=reading.accepted_lines,
    )
    if outcome.errors:
        raise ValueError("; ".join(outcome.errors))
    was, now = _pieces(rows, name), _pieces(again, name)
    differ = [path for path in other if path in now and not same_cut(was.get(path, []), now[path])]
    unread = sorted((path, why) for (_, path), why in outcome.unread.items() if path in other)
    return sum(path not in was for path in differ), sum(path in was for path in differ), unread


def _is_as_read(vcs: VersionControl, src: Source, path: str, drawn_from: str | None) -> bool:
    """Whether the file is the one its row was drawn from. One that is no plain text has no such hash, as a Word file:
    reading it as `update.py` does tells what it holds, or why it cannot."""
    with suppress(OSError, RuntimeError, ValueError):
        return vcs.blob_sha(src, "", path) == drawn_from
    return False


def _pieces(rows: Rows, source: str) -> dict[str, list[Piece]]:
    found: dict[str, list[Piece]] = {}
    for chunk in rows.table("chunk"):
        if chunk["source"] == source:
            found.setdefault(document_of(json.loads(str(chunk["locator_json"]))), []).append(chunk)
    return found
