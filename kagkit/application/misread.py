"""Rows that hold the text of another file, and their removal by extraction."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping

from kagkit.domain.grouping import drop_memberships, is_calculated
from kagkit.domain.keyword_links import from_name_alone
from kagkit.domain.model import Rows, Source
from kagkit.domain.node_id import NODE_REFERENCES
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.writer_rules import GAP, attrs_of
from kagkit.ports.protocols import VersionControl


def misread_rows(rows: Rows, vcs: VersionControl, sources: Mapping[str, Source]) -> list[str]:
    """Keys of the rows and chunks of these code sources whose recorded text is of another file."""
    found: set[str] = set()
    cited = [(str(e["row_key"]), e) for e in rows.table("evidence")]
    cited += [(f"chunk:{c['chunk_id']}", c) for c in rows.table("chunk")]
    for key, item in cited:
        src = sources.get(str(item["source"]))
        path = json.loads(item["locator_json"]).get("path") if src else None
        if src is None or not path:
            continue
        anchor = json.loads(item["anchor_json"])
        commit, blob = str(anchor.get("commit") or ""), str(anchor.get("blob_sha") or "")
        if commit and vcs.is_misread(src, commit, str(path), blob):
            found.add(key)
    return sorted(found)


def drop_misread(rows: Rows, vcs: VersionControl, sources: Iterable[Source], made: set[str], pack: Pack) -> list[str]:
    """Delete what a tool drew from the wrong file and does not find in the right one.

    What a person wrote, confirmed or reviewed stays, and so does a node that another row rests on.
    """
    wrong = set(misread_rows(rows, vcs, {s.name: s for s in sources})) - made
    if not wrong:
        return []
    reviewed = {str(r["row_key"]) for r in rows.table("review")}
    tables = [(t, r) for t in ("node", "edge") for r in rows.table(t)]
    drop = {
        key: (table, row)
        for table, row in tables
        if (key := row_key_for_row(table, row)) in wrong and key not in reviewed
        and row["origin"] == "extract" and row["confidence"] != "confirmed" and row.get("type") != GAP
    }
    used = {str(attrs_of(r).get("from")) for t, r in tables if r.get("type") == GAP}
    links = []
    for table, columns in NODE_REFERENCES.items():
        for row in rows.table(table):
            key = row_key_for_row(table, row)
            if key in drop or is_calculated(pack, table, row):
                continue
            ends = {str(row[c]) for c in columns}
            # A link that extraction itself made between a chunk and the wrong node goes with the node.
            # So does a link that the program made from its name.
            if (table == "chunk_node" and row["origin"] == "extract" and row["confidence"] == "heuristic" and key not in reviewed
                    or table == "node_concept" and from_name_alone(row, reviewed)):
                links.append((key, row, ends))
            else:
                used |= ends
    drop = {k: (t, r) for k, (t, r) in drop.items() if t == "edge" or r["id"] not in used}
    gone = {str(r["id"]) for t, r in drop.values() if t == "node"}
    lost = {key: row for key, row, ends in links if ends & gone}
    for name in ("node", "edge", "chunk_node", "node_concept"):
        rows.set_table(name, [r for r in rows.table(name) if row_key_for_row(name, r) not in drop.keys() | lost.keys()])
    rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] not in drop.keys() | lost.keys()])
    drop_memberships(rows, pack, gone)
    return sorted(drop)
