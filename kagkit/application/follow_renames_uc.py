"""Rows of functions that a reader now calls by another name go to that name before anything is written over them."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator, Mapping
from typing import Any

from kagkit.application.migrate_uc import new_table
from kagkit.domain.code_map import CodePlace
from kagkit.domain.model import Anchor, DriftStatus, DumpState, Locator, Rows, Source
from kagkit.domain.qualified_name import without_types
from kagkit.domain.redaction import Refusal
from kagkit.domain.renamed import Defined, Drawn, Renames, find_renames, take_along
from kagkit.domain.row_hash import format_row_key, parse_row_key
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, WorkspaceFS, of_code
from kagkit.ports.rows import Why

_NOT_CURRENT = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)


def follow_renames(
    state: DumpState, defined: Defined, drawn: Drawn, open_calls: Mapping[str, tuple[CodePlace, dict[str, Any]]],
    adapter: EvidenceAdapter, sources: Mapping[str, Source], commits: Mapping[str, str],
) -> tuple[Rows, dict[str, list[str]], Renames]:
    """(the stored rows under the names of `defined`, new row key -> the keys it had, what was found).

    `drawn`: the rows this run is about to write; `commits`: the commit of each source that `defined` was read at."""
    renames = find_renames(
        state.rows, _removed_nodes(state), defined, drawn, open_calls, lambda e: _stands(adapter, sources, e),
        lambda e, name: _several(adapter, sources, e, name),
        lambda e: _lines(adapter, sources, str(e["source"]), json.loads(e["locator_json"]), json.loads(e["anchor_json"])),
        lambda p: _lines(adapter, sources, p.source, {"path": p.path, "line": p.line, "line_end": p.line_end},
                         {"commit": commits.get(p.source)}))
    if not renames.nodes and not renames.edges:
        return state.rows, {}, renames
    return *take_along(state.rows, renames), renames


def _stands(adapter: EvidenceAdapter, sources: Mapping[str, Source], evidence: Mapping[str, Any]) -> int | None:
    """The line where the cited text is now; None when it no longer says the same."""
    src = sources.get(str(evidence["source"]))
    if src is None or evidence["kind"] != src.kind:
        return None
    locator = Locator(kind="code", data=json.loads(evidence["locator_json"]))
    drift = adapter.is_current(src, locator, Anchor(kind="code", data=json.loads(evidence["anchor_json"])))
    if drift.status in _NOT_CURRENT:
        return None
    line = (drift.new_locator or locator).data.get("line")
    return int(line) if line is not None else None


def _several(adapter: EvidenceAdapter, sources: Mapping[str, Source], evidence: Mapping[str, Any], name: str) -> bool:
    """Whether the cited file, as it was cited, defines more than one function of this name."""
    src = sources.get(str(evidence["source"]))
    if src is None or evidence["kind"] != src.kind:
        return False
    path = str(json.loads(evidence["locator_json"]).get("path", ""))
    commit = str(json.loads(evidence["anchor_json"]).get("commit", ""))
    read = of_code(adapter).definitions(src, commit, [path]).get(path) if path and commit else None
    return sum(len(lines) for (kind, qualname), lines in (read or {}).items()
               if kind == "function" and without_types(qualname) == name) > 1


def _lines(
    adapter: EvidenceAdapter, sources: Mapping[str, Source], source: str, locator: Mapping[str, Any], anchor: Mapping[str, Any]
) -> str | None:
    """The cited lines at the commit of the anchor; None when they cannot be read."""
    src = sources.get(source)
    if src is None or src.kind != "code" or not anchor.get("commit"):
        return None
    try:
        return adapter.read(src, Locator(kind="code", data=dict(locator)), Anchor(kind="code", data=dict(anchor)))
    except (RuntimeError, OSError, ValueError):
        return None


def _removed_nodes(state: DumpState) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """The id of every deleted node with its evidence, as far as its text is still there."""
    for key in state.deletions.keys() if state.deletions is not None else ():
        table, ids = parse_row_key(key)
        for entry in state.deletions.entries.get(key, ())[-1:] if table == "node" else ():
            yield ids[0], [e for e in entry.content.rows.get("evidence", ()) if e["row_key"] == key]


def write_renamed(
    fs: WorkspaceFS, codec: DumpCodec, kb_dir: str, dump_dir: str, rows: Rows, nodes: Mapping[str, str],
    moved: Mapping[str, Collection[str]], mark: str,
) -> tuple[Refusal, ...]:
    """Writes the dumps with `rows`, made from the state `mark`. New ids are written down beside them: deletions and other knowledge bases follow those."""
    with codec.change(dump_dir) as unit:
        unit.become(rows, of=mark)
        if not nodes:
            return unit.keep(Why(moved=moved))
        path, after = new_table(fs, kb_dir, mark[:8])
        outcomes = [{"table": "node", "key": [old], "outcome": "mapped", "to": format_row_key("node", (new,))}
                    for old, new in sorted(nodes.items())]
        fs.write_json(path, {"after": after, "outcomes": outcomes, "held": {}})
        try:
            return unit.keep(Why(moved=moved))
        except ValueError:
            fs.write_json(path, {"failed": True, "after": after, "outcomes": [], "held": {}})
            raise
