"""Which tables a function reaches, with the file and line behind every step."""

from __future__ import annotations

import json
from dataclasses import dataclass

from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.addresses import addresses, rests_on
from kagkit.domain.model import Anchor, DriftStatus, Locator, Rows, Source
from kagkit.domain.node_id import evidence_by_key
from kagkit.domain.row_hash import checked_by_person, format_row_key
from kagkit.domain.table_access import READ, WRITES, apart
from kagkit.domain.table_paths import Hop, reach
from kagkit.domain.writer_rules import GAP, OPEN, attrs_of
from kagkit.ports.protocols import EvidenceAdapter, WorkspaceFS

_STARTS = ("function", "class", "module", "route")


@dataclass(frozen=True)
class Step:
    src: str
    rel: str
    dst: str
    at: str  # source:path:line
    confidence: str
    current: bool  # the cited lines are still what they were
    named_at: str = ""  # for a table that a class stands for: where the code says so
    default_name_of: str = ""  # the class, when the framework's rule gives the table its name
    note: str = ""  # that a row is only marked as deleted, or why nobody can say which change it is
    rests_on: tuple[dict[str, str], ...] = ()  # addresses that joined it and that no person confirmed


@dataclass(frozen=True)
class Touch:
    rel: str  # reads | creates | updates | deletes | writes
    table: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class OpenGap:
    id: str
    reason: str
    what: str
    at: str


@dataclass(frozen=True)
class TouchReport:
    start: tuple[str, ...] = ()
    touches: tuple[Touch, ...] = ()
    gaps: tuple[OpenGap, ...] = ()
    error: str = ""


def touched_by(rows: Rows, name: str, fs: WorkspaceFS, adapter: EvidenceAdapter, kb_dir: str) -> TouchReport:
    nodes = {str(n["id"]): n for n in rows.table("node")}
    places = [i for i, n in nodes.items() if n["type"] in _STARTS]
    start = [name] if name in places else sorted(
        i for i in places if nodes[i]["label"] == name or str(nodes[i]["label"]).endswith(f".{name}"))
    if not start:
        return TouchReport(error=f"no function, class, module or route named {name!r} is in the KB")
    if len(start) > 1:
        return TouchReport(error=f"{name!r} is not one place; use an id: {', '.join(start[:10])}")
    sources = {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(rows.table("source"))}
    evidence = evidence_by_key(rows)
    edges = {(str(e["src"]), str(e["rel"]), str(e["dst"])): e for e in rows.table("edge")}
    found, visited = reach(start, edges)
    known = addresses(rows, checked_by_person(rows))

    def step(hop: Hop) -> Step:
        proof = evidence.get(format_row_key("edge", hop.edge), [])
        own, *more = [json.loads(str(e["locator_json"])) for e in proof] or [{}]
        # The second line of a table names it, unless it is another statement: that one has a word of its own.
        named = more[0] if more and (hop.rel == READ or hop.rel in WRITES) and "said" not in more[0] else None
        kinds = dict.fromkeys(filter(None, (apart(str(where.get("said", ""))) for where in (own, *more))))
        return Step(
            hop.src, hop.rel, hop.dst, _place(proof[0]) if proof else "no evidence", str(edges[hop.edge]["confidence"]),
            bool(proof) and all(_is_current(e, sources, adapter) for e in proof),
            _place(proof[1]) if named else "", str(named.get("symbol", "")) if named else "",
            ", ".join(kinds) or str(own.get("why", "")),
            tuple(rests_on(edges[hop.edge], known)))

    touches = tuple(Touch(rel, table, tuple(map(step, hops))) for (rel, table), hops in sorted(found.items()))
    # The gap of a missing binding has no function of its own: it stands for all uses of its source.
    passed = {str(e["source"]) for i in visited for e in evidence.get(format_row_key("node", (i,)), [])[:1]}
    gaps = []
    for node_id, node in sorted(nodes.items()):
        if node["type"] != GAP or (attrs := attrs_of(node))["state"] != OPEN:
            continue
        proof = evidence.get(format_row_key("node", (node_id,)), [])
        # The one row for the open uses of components of a source stands for all of them, though it starts at one file.
        whole = ("from" not in attrs and attrs["rel"] in ("binding", "calls") or attrs["reason"] == "component-unresolved") \
            and proof and proof[0]["source"] in passed
        if attrs.get("from") in visited or whole:
            what = " ".join(str(attrs[k]) for k in ("rel", "method", "path", "base", "raw") if attrs.get(k))
            gaps.append(OpenGap(node_id, str(attrs["reason"]), what, _place(proof[0]) if proof else "no evidence"))
    return TouchReport(tuple(start), touches, tuple(gaps))


def _place(evidence: dict[str, object]) -> str:
    where = json.loads(str(evidence["locator_json"]))
    return f"{evidence['source']}:{where.get('path')}:{where.get('line')}"


def _is_current(evidence: dict[str, object], sources: dict[str, Source], adapter: EvidenceAdapter) -> bool:
    src = sources.get(str(evidence["source"]))
    if src is None:
        return False
    locator = Locator("code", json.loads(str(evidence["locator_json"])))
    anchor = Anchor("code", json.loads(str(evidence["anchor_json"])))
    return adapter.is_current(src, locator, anchor).status in (DriftStatus.SAME, DriftStatus.MOVED)
