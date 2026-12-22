"""What an update of a KB has to read again, and what it leaves for a person or a model.

After a complete run `<kb>/.state/update.json` holds one hash per source: of its content, its
registration, the pack, this program, and the rows the KB has from it. A source whose hash is still
the same would give the same rows, so it is not read again. Rows that came another way (a merge, a
fact written by hand) change the hash too. The file stays on this machine; without it everything is read.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Any

from kagkit.application.code_rows import resolve_source
from kagkit.application.db_kb_uc import ddl_setting
from kagkit.application.index_uc import INDEX, SourceStatus
from kagkit.application.review_uc import count_review_items
from kagkit.domain.model import Rows, canonical_json
from kagkit.domain.node_id import new_id
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.writer_rules import attrs_of
from kagkit.ports.protocols import VersionControl, WorkspaceFS

STATE_REL = ".state/update.json"


def _digest(*parts: object) -> str:
    return hashlib.sha256(canonical_json(parts).encode("utf-8")).hexdigest()


def _content(raw: Mapping[str, Any], pack: Pack, vcs_by_kind: Mapping[str, VersionControl], fs: WorkspaceFS, kb_dir: str) -> str:
    """Names what the source holds now; reading it is not needed for a git source."""
    kind = pack.evidence_kinds.get(str(raw["kind"]))
    adapter = kind.adapter if kind else str(raw["kind"])
    if adapter == "web":
        folder = fs.join_path(kb_dir, "snapshots")
        return _digest([[path, fs.read_text(path)] for path in sorted(fs.list_files(folder, "*"))])
    src = resolve_source(dict(raw), kb_dir, fs)
    vcs = vcs_by_kind.get(adapter) or vcs_by_kind["none"]
    head = vcs.head(src)
    return vcs.blob_sha(src, head, "") if adapter == "code" else head


def _stored(rows: Rows) -> dict[str, list[Any]]:
    """source -> every row of the KB that was drawn from it, with its evidence and reviews."""
    found: dict[str, list[Any]] = {str(s["name"]): [s] for s in rows.table("source")}
    of_key: dict[str, set[str]] = {}
    for name in found:
        of_key[f"node:{new_id(INDEX, name, '')}"] = {name}
    for ev in rows.table("evidence"):
        of_key.setdefault(str(ev["row_key"]), set()).add(str(ev["source"]))
    of_chunk = {}
    for chunk in rows.table("chunk"):
        of_chunk[chunk["chunk_id"]] = str(chunk["source"])
        found.setdefault(str(chunk["source"]), []).append(chunk)
    for table in ("node", "edge", "chunk_node", "evidence", "review"):
        for row in rows.table(table):
            key = str(row["row_key"]) if "row_key" in row else row_key_for_row(table, row)
            names = set(of_key.get(key, ()))
            if table == "chunk_node" and row["chunk_id"] in of_chunk:
                names.add(of_chunk[row["chunk_id"]])
            for name in names:
                found.setdefault(name, []).append(row)
    return found


def source_states(
    fs: WorkspaceFS, pack: Pack, rows: Rows, vcs_by_kind: Mapping[str, VersionControl], kb_dir: str, program: str
) -> dict[str, str]:
    stored = _stored(rows)
    return {
        str(raw["name"]): _digest(
            program, pack.raw_fingerprint, _content(raw, pack, vcs_by_kind, fs, kb_dir),
            sorted(canonical_json(row) for row in stored[str(raw["name"])]),
        )
        for raw in rows.table("source")
    }


def load_states(fs: WorkspaceFS, kb_dir: str) -> dict[str, str]:
    path = fs.join_path(kb_dir, STATE_REL)
    try:
        data = fs.read_json(path) if fs.exists(path) else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_states(fs: WorkspaceFS, kb_dir: str, states: Mapping[str, str]) -> None:
    if load_states(fs, kb_dir) != states:
        fs.write_json(fs.join_path(kb_dir, STATE_REL), dict(states))


def map_reason(
    rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, reads: Callable[[str], bool]
) -> str:
    """Why this KB has a map to draw; "" when it has none.

    Python alone is no reason: `extract` reads it, and a map of it is drawn when someone asked for one.
    """
    if INDEX not in pack.node_types or not pack.gap_reasons:
        return ""
    for raw in rows.table("source"):
        kind = pack.evidence_kinds.get(str(raw["kind"]))
        if kind is None or kind.adapter != "code":
            continue
        src = resolve_source(raw, kb_dir, fs)
        index = rows.get("node", (new_id(INDEX, src.name, ""),))
        if index and attrs_of(index).get("methods"):
            return f"{src.name} has one"
        if ddl_setting(src) is not None:
            return f"{src.name} holds table definitions"
        if any(reads(path) for path in vcs.list_files(src, vcs.head(src))):
            return f"{src.name} holds code it reads"
    return ""


@dataclass(frozen=True)
class Left:
    open_gaps: int
    for_model: int
    unreviewed: int
    stale: int


def what_is_left(rows: Rows, statuses: Collection[SourceStatus], for_model: int, stale: int) -> Left:
    gaps = sum(sum(s.open_gaps.values()) for s in statuses)
    return Left(gaps, for_model, count_review_items(rows), stale)
