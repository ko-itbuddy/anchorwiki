"""Who may write a row the pack leaves to tools (`writer` in types.toml).

A model may write such a row only to fill an open gap that a tool reported; a person may write
one when a paragraph of a registered document says so. Everything else is refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.domain.imported import imported_from
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import new_id, place_of, source_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.qualified_name import without_types
from gungye_wiki.domain.row_hash import latest_verdicts, parse_row_key, row_key_for_row
from gungye_wiki.domain.table_access import asks_for, direction

GAP = "gap"
CALLER_UNKNOWN = "caller-unknown"  # the reason of an open place: a call in a function without a name, and nobody knows what runs that
BEFORE = "before"  # in the evidence of `routes`: this code takes the request before the handler does
MAX_CANDIDATES = 20  # as many are stored with a gap
OPEN, FILLED, CONTRADICTED, VOID = "open", "filled", "contradicted", "void"
FILLS_NO_GAP = "no gap was filled by it"
NONE = "none"  # a model read the call: it means none of the candidates that are listed in the row
# What to do with a statement that no registered source says yet.
SOURCE_FIRST = (
    "write it into a document in a git folder, commit it, register the folder with "
    "uv run scripts/add_source.py <name> <folder> --kind <kind> --kb <dir>, then cite it with --evidence <source>:<document>:<heading>")
STATEMENTS = ("node", "edge")  # they say something about the world; a search word, a review and an open gap do not


def attrs_of(row: Mapping[str, Any]) -> dict[str, Any]:
    raw = row.get("attrs_json")
    if isinstance(raw, Mapping):
        return dict(raw)
    attrs = json.loads(raw or "{}")
    return attrs if isinstance(attrs, dict) else {}


def _cites_nothing(rows: Rows, found: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return sorted({
        key for table, row in found
        if not (table == "node" and row["type"] == GAP) and not rows.find("evidence", row_key=(key := row_key_for_row(table, row)))})


def model_definition(rows: Rows, pack: Pack, row: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[str, str, str]:
    """(code source, file, name) of a definition that a model adds; all "" for every other node.

    A definition is of a type that the pack has a tool read from code (`kind = "symbol"` in extract.toml). The repository is
    told by the id or by a cited line. A row that is stored already may be said more of.
    """
    read = {rule.node_type for rule in pack.extractors if rule.source_kind == "code" and rule.kind == "symbol"}
    if row["type"] not in read or row["origin"] != "agent" or rows.get("node", (row["id"],)) is not None:
        return "", "", ""
    code = {str(s["name"]) for s in rows.table("source") if (k := pack.evidence_kinds.get(str(s["kind"]))) and k.adapter == "code"}
    attrs, named = attrs_of(row), place_of(str(row["id"]))
    places = [(named[1], named[2], named[3])] if named else []
    places += [(str(e["source"]), str(json.loads(e["locator_json"]).get("path") or ""), "") for e in evidence]
    for source, path, name in places:
        if source in code:
            return source, str(attrs.get("path") or path), str(attrs.get("symbol") or name)
    return "", "", ""


def said_without_source(before: Rows, after: Rows, written: Sequence[tuple[str, tuple[Any, ...]]]) -> list[str]:
    """Row keys of the statements that are new or say something else than before, and cite nothing. The grade is no statement."""
    said = []
    for table, pk in written:
        if table in STATEMENTS and (row := after.get(table, pk)) is not None:
            old = before.get(table, pk)
            if old is None or {**old, "confidence": ""} != {**row, "confidence": ""}:
                said.append((table, row))
    return _cites_nothing(after, said)


def stored_without_source(rows: Rows) -> list[str]:
    """Row keys of the statements of a person or a model that cite nothing."""
    return _cites_nothing(rows, [(table, row) for table in STATEMENTS for row in rows.table(table) if row["origin"] != "extract"])


def writer_of(rows: Rows, pack: Pack, table: str, row: dict[str, Any]) -> str:
    if table == "edge" and (rel := pack.rels.get(row["rel"])) and rel.pairs is not None:  # it depends on what is joined
        ends = [node["type"] if (node := rows.get("node", (row[end],))) else "" for end in ("src", "dst")]
        return rel.pairs.get((ends[0], ends[1]), rel.writer)
    spec = pack.rels.get(row["rel"]) if table == "edge" else pack.node_types.get(row["type"]) if table == "node" else None
    return spec.writer if spec else ""


def _said_by_a_document(pack: Pack, evidence: list[dict[str, Any]]) -> bool:
    return any((k := pack.evidence_kinds.get(str(e["kind"]))) is not None and k.adapter == "doc" for e in evidence)


def _cites_caller(pack: Pack, row: dict[str, Any], evidence: list[dict[str, Any]]) -> bool:
    """A line of the code that the relation starts in is cited."""
    return any(
        e["source"] == source_of(str(row["src"])) and (k := pack.evidence_kinds.get(str(e["kind"]))) is not None and k.adapter == "code"
        for e in evidence)


def fills_no_gap(rows: Rows, pack: Pack, row: dict[str, Any]) -> bool:
    """A relation that tools draw, stored by a model without a gap: an older KB may hold some."""
    current = rows.get("edge", (row["src"], row["rel"], row["dst"]))
    return (
        current is not None and current["origin"] == "agent" and bool(writer_of(rows, pack, "edge", current))
        and row_key_for_row("edge", current) not in {attrs_of(n).get("filled_by") for n in rows.find("node", type=GAP)})


def _place(item: dict[str, Any]) -> tuple[str, str, int, int, str]:
    where, anchor = (v if isinstance(v, dict) else json.loads(v or "{}") for v in (item["locator_json"], item.get("anchor_json")))
    first = int(where.get("line") or 0)
    return str(item["source"]), str(where.get("path")), first, int(where.get("line_end") or first), str(anchor.get("sha256") or "")


def gap_of_call(rows: Rows, row: dict[str, Any], evidence: list[dict[str, Any]]) -> str:
    """The stored gap whose statement a relation without a gap cites: that call is answered there, or not at all."""
    gaps = {
        f"node:{n['id']}": n["id"] for n in rows.find("node", type=GAP)
        if (gap := attrs_of(n)).get("from") == row["src"] and asks_for(gap["rel"], row["rel"]) and gap["state"] != VOID
        and (row["rel"] != "calls" or gap.get("raw") in without_types(str(row["dst"]).rpartition("::")[2]).split("."))}
    if not gaps:
        return ""
    cited = [_place(e) for e in evidence]
    for item in rows.find("evidence", row_key=gaps):
        if int(item["seq"]) == 1:
            source, path, first, last, sha = _place(item)
            if any(c[:2] == (source, path) and (c[2] <= last and first <= c[3] or sha and c[4] == sha) for c in cited):
                return gaps[item["row_key"]]
    return ""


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
    if not asks_for(attrs["rel"], wanted):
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
    writer = writer_of(rows, pack, table, row)
    name = row["rel"] if table == "edge" else row["type"]
    current = rows.get(table, (row["src"], row["rel"], row["dst"]) if table == "edge" else (row["id"],))
    by_tool = current is not None and current["origin"] == "extract"
    if row["origin"] == "extract" and writer != "tool-only":
        return f"origin 'extract' on {name!r} is for tools; use 'agent' or 'owner'" + (
            ". The row is then no longer the tool's: a later map run neither changes nor deletes it" if by_tool and not writer else "")
    if not writer:
        return "--gap is only for relations and node types that tools write" if gap_id else ""
    if writer == "tool-only":
        return f"{name!r} rows are written by tools only"
    if by_tool:
        return f"{row_key_for_row(table, row)} is already written by a tool"
    if table == "node" and row["type"] == "binding" and (problem := _binding_problem(rows, row)):
        return problem
    if gap_id and (problem := _gap_problem(rows, pack, table, row, gap_id)):
        return problem
    if row["origin"] == "owner":
        key = row_key_for_row(table, row)
        known = evidence + rows.find("evidence", row_key=key)
        return "" if _said_by_a_document(pack, known) else (
            f"an owner's {name!r} needs evidence from a registered document that quotes what they said"
        )
    if not gap_id and table == "edge" and fills_no_gap(rows, pack, row):
        key = row_key_for_row(table, row)
        if gap := gap_of_call(rows, row, evidence or rows.find("evidence", row_key=key)):
            return f"this call is the gap {gap!r}: it is answered with --gap only, and only while the gap is open"
        return "" if _cites_caller(pack, row, evidence) else (
            f"{row_key_for_row(table, row)} was written without a gap; to keep it, cite the line of the call with --evidence")
    if not gap_id:
        return f"{name!r} is drawn by tools; to fill what they could not, name the open gap with --gap <id>"
    return ""


def unchecked_imports(rows: Rows, pack: Pack) -> dict[str, str]:
    """Row key -> the tool it was taken over from, for what only a tool draws, came by import, fills no gap and nobody confirmed."""
    tools: dict[str, list[dict[str, Any]]] = {}
    for item in rows.table("evidence"):
        if imported_from([item]):
            tools.setdefault(str(item["row_key"]), []).append(item)
    filled = {attrs_of(n).get("filled_by") for n in rows.table("node") if n["type"] == GAP} if tools else set()
    return {
        key: imported_from(tools[key]) for table in STATEMENTS for row in (rows.table(table) if tools else ())
        if (key := row_key_for_row(table, row)) in tools and key not in filled and row["origin"] == "agent"
        and row["confidence"] != "confirmed" and writer_of(rows, pack, table, row)}


def import_problem(rows: Rows, pack: Pack, key: str, evidence: Sequence[Mapping[str, Any]] | None = None) -> str:
    """Why no model writes, cites or confirms the row with this key; "" for a row that did not come by import, or that a model may write."""
    evs = rows.find("evidence", row_key=key) if evidence is None else evidence
    if not (tool := imported_from(evs)):
        return ""
    table, pk = parse_row_key(key)
    if table not in STATEMENTS or (row := rows.get(table, pk)) is None:
        return ""
    if row["origin"] != "agent" or not writer_of(rows, pack, table, row):
        return ""
    if any(attrs_of(n).get("filled_by") == key for n in rows.find("node", type=GAP)):
        return ""
    return (f"{key} was taken over from {tool!r}, and tools draw what is of this kind: map.py draws it where the code shows it, the open gap takes it "
            "with --gap, or a person confirms it with review.py add --by-person")


def unpaired_hand_rows(rows: Rows, pack: Pack) -> tuple[list[str], int]:
    """(problems, number of hand rows) among the rows the pack leaves to tools (check C16)."""
    gaps = [attrs_of(n) for n in rows.table("node") if n["type"] == GAP]
    filled = {gap.get("filled_by") for gap in gaps}
    # A relation that was refuted, or whose target went away, stays with its reviews when another
    # one fills the gap. It is not in force and never `confirmed`.
    refilled = {(gap.get("from"), direction(gap["rel"])) for gap in gaps if gap.get("filled_by")}
    evidence: dict[str, list[dict[str, Any]]] = {}
    for item in rows.table("evidence"):
        evidence.setdefault(str(item["row_key"]), []).append(item)
    problems: list[str] = []
    refuted = {key for key, review in latest_verdicts(rows).items() if review["verdict"] == "refuted"}
    count = 0
    for table in ("node", "edge"):
        for row in rows.table(table):
            writer = writer_of(rows, pack, table, row)
            if not writer or row["origin"] == "extract":
                continue
            count += 1
            key = row_key_for_row(table, row)
            if row.get("type") == GAP and row["origin"] == "agent" and attrs_of(row)["state"] == NONE:
                continue  # written by `record_none` only, in place of the row a tool would draw
            if writer != "tool-only" and imported_from(evidence.get(key, [])):
                continue  # only import_items.py writes that mark; `unchecked_imports` tells of those that nobody confirmed
            if writer == "tool-only":
                problems.append(f"{key}: written by hand")
            elif key in refuted or table == "edge" and row["confidence"] == "heuristic" and (row["src"], direction(row["rel"])) in refilled:
                continue
            elif table == "edge" and row["origin"] == "agent" and row["confidence"] == "confirmed" and _cites_caller(pack, row, evidence.get(key, [])):
                continue  # an older KB may hold it; kept with the line it rests on and a review; `kept_without_call` reads the line
            elif key not in filled and not (row["origin"] == "owner" and _said_by_a_document(pack, evidence.get(key, []))):
                problems.append(f"{key}: {FILLS_NO_GAP}")
    return problems, count
