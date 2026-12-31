"""What to look at before a thing is changed: from it and from what is in it, all that is linked, and one step further by kind."""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.relations_uc import Dates, RelationLines, direct_relations, edge_key, why_left_out
from gungye_wiki.domain.found_rows import QueryOutcome
from gungye_wiki.domain.look_at import Step, by_kind, in_order, is_structure, leads_on, only_its_own
from gungye_wiki.domain.model import REFUTED
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.relations import IN, OPENED, OUT, edges_in, items_in
from gungye_wiki.ports.protocols import KnowledgeStore

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView

_HOLDS_PARTS = ("code", "data")  # what a module, a class and a table are in the catalogue of relations
_PART, _WHOLE = "part", "whole"


def places_to_look(
    view: CheckedView, shown: KnowledgeStore, pack: Pack, asked: Sequence[dict[str, Any]], outcome: QueryOutcome, dates: Dates,
    open_ends: Callable[[Sequence[dict[str, Any]]], None],
) -> list[dict[str, Any]]:
    """The other starts of each thing of `asked` with their relations, as `direct_relations` gives them. Nothing when the question does
    not ask what to look at. `look` of each asked thing says how many starts there are and what is one step further."""
    out: list[dict[str, Any]] = []
    with getattr(view.full, "reading", nullcontext)():
        for one in [one for one in asked if "look" in one][:OPENED]:
            starts = starts_of(view, shown, pack, one)
            found = direct_relations(view, shown, pack, "", {nid: nid for nid in starts}, outcome, dates, look=True)
            listed, every = edges_in([one]), {str(one["id"]), *starts}
            linked = [{**only_its_own(pack, other, every, listed), "inside": one["id"], "as": starts[other["id"]]} for other in found]
            linked = [other for other in linked if other["groups"]]
            for at in range(0, len(linked), OPENED):  # it takes that many at a time
                open_ends(linked[at:at + OPENED])
            out += linked
            one["look"] = {"parts": sum(kind == _PART for kind in starts.values()), "linked_parts": sum(o["as"] == _PART for o in linked),
                           **_further(view, shown, pack, [one, *linked], every, outcome, dates)}
    return out


def starts_of(view: CheckedView, shown: KnowledgeStore, pack: Pack, one: Mapping[str, Any]) -> dict[str, str]:
    """What is in a module, a class or a table, down to the last part; of a column its table: code is linked to tables, never to a column."""
    spec = pack.node_types.get(str(one["type"]))
    part, starts = spec.part if spec else "", dict[str, str]()

    def holds(edge: Mapping[str, Any]) -> bool:
        return is_structure(pack, str(edge["rel"])) and edge_key(edge) not in view.refuted

    if part == "column":
        nodes, edges = shown.neighbours([str(one["id"])], direction="in")
        tables = {str(n["id"]) for n in nodes if (kind := pack.node_types.get(str(n["type"]))) and kind.part == "data"}
        view.refuted.read(edge_key(e) for e in edges if e["src"] in tables and is_structure(pack, str(e["rel"])))
        return {str(e["src"]): _WHOLE for e in edges if e["src"] in tables and holds(e)}
    ring = [str(one["id"])] if part in _HOLDS_PARTS else []
    while ring:
        edges = shown.edges_of(ring, direction="out")
        view.refuted.read(edge_key(e) for e in edges if is_structure(pack, str(e["rel"])))
        inner = {str(e["dst"]) for e in edges if holds(e)}
        ring = sorted(inner - starts.keys() - {str(one["id"])})
        starts |= dict.fromkeys(ring, _PART)
    return starts


def _further(
    view: CheckedView, shown: KnowledgeStore, pack: Pack, listed: Sequence[Mapping[str, Any]], starts: Collection[str],
    outcome: QueryOutcome, dates: Dates,
) -> dict[str, Any]:
    """What to look at when one of the things to look at has to change too, by kind. The way of `relates_to` is not gone, only named."""
    direct = items_in(listed)
    ring = {str(i["id"]) for i in direct if i.get("look") and i.get("status") != "unchecked" and i["confidence"] != REFUTED} - {*starts}
    found, edges = view.full.neighbours(sorted(ring))
    here = {edge_key(e) for e in (edges if shown is view.full else shown.edges_of(sorted(ring)))}
    nodes = {str(n["id"]): n for n in found}
    all_keys = [*(edge_key(e) for e in edges), *(f"node:{nid}" for nid in nodes)]
    view.stale.read(all_keys)
    view.refuted.read(all_keys)
    steps, no_reason = list[Step](), dict[str, set[str]]()
    known = {*starts, *ring, *(str(i["id"]) for i in direct)}
    for edge in edges:
        src, rel, dst = str(edge["src"]), str(edge["rel"]), str(edge["dst"])
        meant = pack.meaning(rel, *(str(nodes.get(end, {}).get("type", "")) for end in (src, dst)))
        if edge_key(edge) in view.refuted:
            continue
        for via, way, other in ((dst, IN, src), (src, OUT, dst)):
            if via not in ring:
                continue
            if meant is not None and meant.weak and other not in known:
                no_reason.setdefault(rel, set()).add(other)
            elif leads_on(meant, way):
                why = "" if edge_key(edge) in here else why_left_out(view, edge)
                steps.append(Step(rel, way, via, other, str(nodes.get(other, {}).get("label", "")), why, edge))
    kinds = by_kind(steps, in_order(pack), known)
    chosen = {edge_key(s.edge): dict(s.edge) for *_, some in kinds for s in some if s.edge is not None}
    lines = RelationLines(view, pack, nodes, chosen.values(), chosen.values(), outcome.several, dates)

    def items(some: Iterable[Step]) -> list[dict[str, Any]]:
        return [{**lines.item(lines.known[edge_key(s.edge)], s.other), "via": s.via} for s in some if s.edge is not None]

    further = [{"rel": rel, "label_ko": pack.rels[rel].label_ko, "direction": way, **_called(pack, rel, way), **numbers, "shown": len(some), "items": items(some)}
               for rel, way, numbers, some in kinds]
    return mask_tree({"further": further, "no_reason": {rel: len(those) for rel, those in sorted(no_reason.items())}})


def _called(pack: Pack, rel: str, way: str) -> dict[str, str]:
    """The name of the list, as the catalogue of relations gives it for the end that is known."""
    names = [end for _, meant in pack.rels[rel].shared if leads_on(meant, way) and (end := meant.at_dst if way == IN else meant.at_src)]
    return {"name": names[0].ko, "name_en": names[0].en} if names else {}


__all__ = ["places_to_look", "starts_of"]
