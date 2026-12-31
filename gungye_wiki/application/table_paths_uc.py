"""Which tables a function, or the code of a design screen, reaches, with the file and line behind every step."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.application.view_uc import CheckedView
from gungye_wiki.domain.addresses import rests_on
from gungye_wiki.domain.drawn_screens import DRAWS
from gungye_wiki.domain.filters import Condition, Where
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source
from gungye_wiki.domain.names import keys_of_name
from gungye_wiki.domain.reach import Link, Thing
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.table_access import READ, WRITES, apart
from gungye_wiki.domain.table_paths import Hop, reach
from gungye_wiki.domain.writer_rules import GAP, OPEN, attrs_of
from gungye_wiki.ports.protocols import EvidenceAdapter, KnowledgeStore, WorkspaceFS

_STARTS = ("function", "class", "module", "route")
_DRAWN = ("screen", "component")  # of a design; the walk starts at the code that draws one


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


def touched_by(view: CheckedView, name: str, registered: Iterable[dict[str, Any]], fs: WorkspaceFS, adapter: EvidenceAdapter, kb_dir: str) -> TouchReport:
    """`registered`: the sources of this wiki. The rows are looked up by name, by id and by what they are linked to: none is read for nothing."""
    store = view.full
    with getattr(store, "reading", nullcontext)():
        return _touched_by(view, store, name, registered, fs, adapter, kb_dir)


def _places_called(store: KnowledgeStore, name: str) -> list[str]:
    """The place with this id, or those with this name: the whole one, or what follows a dot in it."""
    if any(node["type"] in _STARTS for node in store.neighbours([name], depth=0)[0]):
        return [name]
    return sorted(str(node["id"]) for node in store.under_names(keys_of_name(name.lower()))
                  if node["type"] in _STARTS and (node["label"] == name or str(node["label"]).endswith(f".{name}")))


def _screens_called(store: KnowledgeStore, name: str) -> list[str]:
    """The design screen or component with this id, or those with this name."""
    if any(node["type"] in _DRAWN for node in store.neighbours([name], depth=0)[0]):
        return [name]
    return sorted(str(node["id"]) for node in store.under_names(keys_of_name(name.lower()))
                  if node["type"] in _DRAWN and str(node["label"]).lower() == name.lower())


def _code_that_draws(store: KnowledgeStore, view: str) -> tuple[dict[str, Hop], dict[tuple[str, str, str], dict[str, Any]]]:
    """(start of a walk -> its step to the screen, the rows of these steps). A whole file is walked from what it holds."""
    rows = {(str(e["src"]), DRAWS, view): e for e in store.edges_of([view], DRAWS, "in") if str(e["dst"]) == view}
    starts: dict[str, Hop] = {}
    for edge in sorted(rows):
        for place in (edge[0], *sorted(str(e["dst"]) for e in store.edges_of([edge[0]], "contains", "out"))):
            starts.setdefault(place, Hop(*edge, edge))
    return starts, rows


def _touched_by(
    view: CheckedView, store: KnowledgeStore, name: str, registered: Iterable[dict[str, Any]], fs: WorkspaceFS, adapter: EvidenceAdapter, kb_dir: str,
) -> TouchReport:
    start = _places_called(store, name)
    views = [] if start else _screens_called(store, name)
    if not start and not views:
        return TouchReport(error=f"no function, class, module, route or design screen named {name!r} is in the KB")
    if len(start or views) > 1:
        return TouchReport(error=f"{name!r} is not one place; use an id: {', '.join((start or views)[:10])}")
    drawn, rows = _code_that_draws(store, views[0]) if views else ({}, {})
    if views and not drawn:
        return TouchReport(error=f"no code is linked to the screen {views[0]!r}; map.py links what the facts prove, "
                                 "map.py --gaps --fillable lists what is open")
    sources = {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(registered)}
    edges: dict[tuple[str, str, str], dict[str, Any]] = dict(rows)

    def near(ring: Sequence[str]) -> tuple[list[Thing], list[Link]]:
        """What these use, and what implements them; not who uses them, which may be very many."""
        here = [*store.edges_of(list(ring), direction="out"), *store.edges_of(list(ring), "overrides", "in")]
        edges.update({(str(e["src"]), str(e["rel"]), str(e["dst"])): e for e in here})
        return [], [Link(str(e["src"]), str(e["rel"]), str(e["dst"]), str(e["confidence"])) for e in here]

    found, visited = reach(sorted(drawn) if views else start, near)
    if drawn:  # the screen stands first in every path
        found = {use: (drawn[hops[0].src], *hops) for use, hops in found.items()}
    evidence = store.evidence_of([format_row_key("edge", hop.edge) for hops in found.values() for hop in hops])

    def step(hop: Hop) -> Step:
        proof = evidence.get(format_row_key("edge", hop.edge), [])
        own, *more = [json.loads(str(e["locator_json"])) for e in proof] or [{}]
        # The second line of a table names it, unless it is another statement: that one has a word of its own.
        named = more[0] if more and (hop.rel == READ or hop.rel in WRITES) and "said" not in more[0] else None
        kinds = dict.fromkeys(filter(None, (apart(str(where.get("said", ""))) for where in (own, *more))))
        code = [e for e in proof if hop.rel != DRAWS or e["kind"] == "code"]
        design = [f"design {e['source']}:{json.loads(str(e['locator_json'])).get('file', '')} (not checked again here)" for e in proof if e not in code]
        return Step(
            hop.src, hop.rel, hop.dst, ", ".join([_place(code[0]), *design[:1]]) if code else "no evidence", str(edges[hop.edge]["confidence"]),
            bool(code) and all(_is_current(e, sources, adapter) for e in code),
            _place(proof[1]) if named else "", str(named.get("symbol", "")) if named else "",
            ", ".join(kinds) or str(own.get("why", "")),
            tuple(rests_on(edges[hop.edge], view.addresses)))

    touches = tuple(Touch(rel, table, tuple(map(step, hops))) for (rel, table), hops in sorted(found.items()))
    # The gap of a missing binding has no function of its own: it stands for all uses of its source.
    passed = {str(rows[0]["source"]) for rows in store.evidence_of([format_row_key("node", (one,)) for one in visited]).values() if rows}
    is_open = store.matching(Where(types=(GAP,), conditions=(Condition("state", "=", (OPEN,), (GAP,)),)))
    proofs = store.evidence_of([format_row_key("node", (one,)) for one in is_open])
    gaps = []
    for node in store.neighbours(sorted(is_open), depth=0)[0] if is_open else []:
        node_id, attrs = str(node["id"]), attrs_of(node)
        proof = proofs[format_row_key("node", (node_id,))]
        # The one row for the open uses of components of a source stands for all of them, though it starts at one file.
        whole = ("from" not in attrs and attrs["rel"] in ("binding", "calls") or attrs["reason"] == "component-unresolved") \
            and proof and proof[0]["source"] in passed
        if attrs.get("from") in visited or whole:
            what = " ".join(str(attrs[k]) for k in ("rel", "method", "path", "base", "raw") if attrs.get(k))
            gaps.append(OpenGap(node_id, str(attrs["reason"]), what, _place(proof[0]) if proof else "no evidence"))
    return TouchReport(tuple(views or start), touches, tuple(gaps))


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
