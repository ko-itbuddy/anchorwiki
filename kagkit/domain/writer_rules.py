"""Who may write a row the pack leaves to tools (`writer` in types.toml).

A model may write such a row only to fill an open gap that a tool reported; a person may write
one when a paragraph of a registered document says so. Everything else is refused.
"""

from __future__ import annotations

import json
from typing import Any

from kagkit.domain.model import Rows
from kagkit.domain.node_id import new_id, source_of
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import row_key_for_row

GAP = "gap"
OPEN, FILLED, CONTRADICTED, VOID = "open", "filled", "contradicted", "void"
NONE = "none"  # a model read the call: it means none of the candidates that are listed in the row


def attrs_of(row: dict[str, Any]) -> dict[str, Any]:
    attrs = json.loads(row["attrs_json"] or "{}")
    return attrs if isinstance(attrs, dict) else {}


def writer_of(pack: Pack, table: str, row: dict[str, Any]) -> str:
    spec = pack.rels.get(row["rel"]) if table == "edge" else pack.node_types.get(row["type"]) if table == "node" else None
    return spec.writer if spec else ""


def _said_by_a_document(pack: Pack, evidence: list[dict[str, Any]]) -> bool:
    return any((k := pack.evidence_kinds.get(str(e["kind"]))) is not None and k.adapter == "doc" for e in evidence)


def _binding_problem(rows: Rows, row: dict[str, Any]) -> str:
    attrs = attrs_of(row)
    client, base, server = (str(attrs.get(k, "")) for k in ("client", "base", "server"))
    if row["id"] != new_id("binding", client, base):
        return f"a binding of {client!r} and {base!r} must have the id {new_id('binding', client, base)!r}"
    missing = [s for s in (client, server) if rows.get("source", (s,)) is None]
    return f"binding names an unregistered source {missing[0]!r}" if missing else ""


def _gap_problem(rows: Rows, pack: Pack, table: str, row: dict[str, Any], gap_id: str) -> str:
    gap = rows.get("node", (gap_id,))
    if gap is None or gap["type"] != GAP:
        return f"gap {gap_id!r} does not exist"
    attrs = attrs_of(gap)
    refill = attrs["state"] == FILLED and attrs.get("filled_by") == row_key_for_row(table, row)
    if attrs["state"] != OPEN and not refill:
        return f"gap {gap_id!r} is {attrs['state']}, not open"
    closer = pack.gap_reasons.get(attrs["reason"], "tool")
    if row["origin"] == "agent" and closer != "model":
        return f"gap {gap_id!r} ({attrs['reason']}) is not for a model to close, but for: {closer}"
    wanted = row["rel"] if table == "edge" else row["type"]
    if attrs["rel"] != wanted:
        return f"gap {gap_id!r} asks for {attrs['rel']!r}, not {wanted!r}"
    if table == "edge" and attrs.get("from") != row["src"]:
        return f"gap {gap_id!r} starts at {attrs.get('from')!r}, not {row['src']!r}"
    if wanted == "route":
        new, source = attrs_of(row), source_of(str(gap["id"]))
        expected = new_id("route", source, f"{new.get('method')} {new.get('path')}")
        if row["id"] != expected:
            return f"a route that fills gap {gap_id!r} must have the id {expected!r}"
    if wanted == "binding":
        new = attrs_of(row)
        same_client = str(gap["id"]).startswith(new_id(GAP, str(new.get("client", "")), ""))
        if not same_client or attrs.get("base") != new.get("base"):
            return f"gap {gap_id!r} is about another client or base address"
    return ""


def hand_write_problem(
    rows: Rows, pack: Pack, table: str, row: dict[str, Any], evidence: list[dict[str, Any]], gap_id: str
) -> str:
    """Why this hand-written row is refused; "" when it may be written."""
    writer = writer_of(pack, table, row)
    if not writer:
        return "--gap is only for relations and node types that tools write" if gap_id else ""
    name = row["rel"] if table == "edge" else row["type"]
    if writer == "tool-only":
        return f"{name!r} rows are written by tools only"
    if row["origin"] == "extract":
        return f"origin 'extract' on {name!r} is for tools; use 'agent' or 'owner'"
    current = rows.get(table, (row["src"], row["rel"], row["dst"]) if table == "edge" else (row["id"],))
    if current is not None and current["origin"] == "extract":
        return f"{row_key_for_row(table, row)} is already written by a tool"
    if table == "node" and row["type"] == "binding" and (problem := _binding_problem(rows, row)):
        return problem
    if gap_id and (problem := _gap_problem(rows, pack, table, row, gap_id)):
        return problem
    if row["origin"] == "owner":
        key = row_key_for_row(table, row)
        known = evidence + [e for e in rows.table("evidence") if e["row_key"] == key]
        return "" if _said_by_a_document(pack, known) else (
            f"an owner's {name!r} needs evidence from a registered document that quotes what they said"
        )
    if not gap_id:
        return f"{name!r} is drawn by tools; to fill what they could not, name the open gap with --gap <id>"
    return ""


def unpaired_hand_rows(rows: Rows, pack: Pack) -> tuple[list[str], int]:
    """(problems, number of hand rows) among the rows the pack leaves to tools (check C16)."""
    gaps = [attrs_of(n) for n in rows.table("node") if n["type"] == GAP]
    filled = {gap.get("filled_by") for gap in gaps}
    # A relation that was refuted, or whose target went away, stays with its reviews when another
    # one fills the gap. It is not in force and never `confirmed`.
    refilled = {(gap.get("from"), gap["rel"]) for gap in gaps if gap.get("filled_by")}
    evidence: dict[str, list[dict[str, Any]]] = {}
    for item in rows.table("evidence"):
        evidence.setdefault(str(item["row_key"]), []).append(item)
    problems: list[str] = []
    count = 0
    for table in ("node", "edge"):
        for row in rows.table(table):
            writer = writer_of(pack, table, row)
            if not writer or row["origin"] == "extract":
                continue
            count += 1
            key = row_key_for_row(table, row)
            if row.get("type") == GAP and row["origin"] == "agent" and attrs_of(row)["state"] == NONE:
                continue  # written by `record_none` only, in place of the row a tool would draw
            if writer == "tool-only":
                problems.append(f"{key}: written by hand")
            elif table == "edge" and row["confidence"] == "heuristic" and (row["src"], row["rel"]) in refilled:
                continue
            elif key not in filled and not (row["origin"] == "owner" and _said_by_a_document(pack, evidence.get(key, []))):
                problems.append(f"{key}: no gap was filled by it")
    return problems, count
