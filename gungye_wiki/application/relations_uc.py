"""Collect the direct relations of the things that a question calls by name, and count those that are in no list."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.blocked_uc import blocking_of, named_by_key
from gungye_wiki.application.index_uc import INDEX, unresolved_count
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.alignment import strip_korean_particle
from gungye_wiki.domain.asked_words import Asked
from gungye_wiki.domain.code_facts import USES_COMPONENT
from gungye_wiki.domain.found_rows import QueryOutcome, graded
from gungye_wiki.domain.answer_schema import extract_version_and_locator
from gungye_wiki.domain.decision import describe, is_open, stands_beside
from gungye_wiki.domain.imported import imported_from
from gungye_wiki.domain.entry_points import seed_kinds
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.look_at import asks_what_to_look_at, in_order, marked
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.record_date import RecordDate
from gungye_wiki.domain.redaction import mask_tree, mask_values
from gungye_wiki.domain.relation_values import WORD, in_words
from gungye_wiki.domain.relations import IN, OPENED, OUT, RESTORE_WORDS, TABLE_WORDS, asked_for, beside_its_type, grouped, names_of, titles_in, without_the_wider
from gungye_wiki.domain.table_access import RESTORES, UPDATE, WRITE, WRITES, apart
from gungye_wiki.domain.unit_links import PAGE, SCREEN
from gungye_wiki.ports.protocols import KnowledgeStore

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView


OVERRIDES = "overrides"  # from a method to the one above it
GRADED = ("confirmed_by", "no_source", "rests_on")  # what `graded` adds
Dates = Callable[[Collection[str]], Mapping[str, RecordDate]]


def direct_relations(
    view: CheckedView, shown: KnowledgeStore, pack: Pack, question: str, called: Mapping[str, str], outcome: QueryOutcome,
    dates: Dates, look: bool = False,
) -> list[dict[str, Any]]:
    """For each of `called` (id -> how the question writes it) all its relations by kind, and how many are left out for which reason.

    `look`: list them as places to look at before a change, whatever the question says; what it says itself asks for that too.

    `shown` is the store that the answer is made of; `view.full` has the relations with changed evidence too.
    """
    called = {**named_by_key(view.full, question), **_named_by_id(view.full, question), **_named_by_title(outcome, question, pack), **called}
    if not called:
        return []
    reading = getattr(view.full, "reading", None)
    if reading is None:
        return _collected(view, shown, pack, question, called, outcome, dates, look)
    with reading():
        return _collected(view, shown, pack, question, called, outcome, dates, look)


def relations_of_found(
    view: CheckedView, shown: KnowledgeStore, pack: Pack, ids: Collection[str], outcome: QueryOutcome, dates: Dates,
) -> list[dict[str, Any]]:
    """The relations of each of `ids`, written as `direct_relations` writes them. Those of all are read together; nothing is walked from
    any one of them, so no entry has `blocking` or `above`."""
    if not ids:
        return []
    with getattr(view.full, "reading", nullcontext)():
        return _collected(view, shown, pack, "", {one: one for one in ids}, outcome, dates, False, walk=False)


def _named_by_id(store: KnowledgeStore, question: str) -> dict[str, str]:
    """The things whose whole id the question holds, as an answer printed it: `art.deposit.제1조`, with or without a particle."""
    words = [word.strip("`'\"“”‘’?!,.()") for word in question.split()]
    asked = {name: name for word in words if "." in word for name in (word, strip_korean_particle(word))}
    found = store.neighbours(list(asked), depth=1)[0] if asked else []
    return {nid: nid for node in found if (nid := str(node["id"])) in asked}


def _named_by_title(outcome: QueryOutcome, question: str, pack: Pack) -> dict[str, str]:
    """The pages and screens of the answer whose whole title a question about links holds, and whatever is no code and has a title of
    several words, or its type beside it, when the question asks for a relation that it can have."""
    items = [i for step in outcome.bundle.values() if isinstance(step, dict) and step.get("kind") == "nodes" for i in step.get("items") or []]
    kinds = {str(i["id"]): str(i["type"]) for i in items if i["type"] in pack.node_types and pack.node_types[i["type"]].part in _HAVE_TITLES}
    labels = {str(i["id"]): str(i.get("label") or "") for i in items}
    named = {one: labels[one] for one, kind in kinds.items()
             if " " in labels[one].strip() or beside_its_type(question, labels[one], (kind, pack.node_types[kind].label_ko))}

    def asks(one: str, written: str) -> bool:
        asked = asked_for(question, written, named.values(), words_of_pack(pack, kinds[one]), _words_of_types(pack))
        return any(kinds[one] in (*spec.src, *spec.dst) for rel in _that_it_can_have(asked, pack, kinds[one]) if (spec := pack.rels.get(rel)))

    return {**titles_in(question, {one: labels[one] for one in labels if kinds.get(one) in (PAGE, SCREEN)}), **titles_in(question, named, asks)}


_HAVE_TITLES = {"text", "view", "work", "decision", "option", "rule", "duty", "penalty"}  # roles; code and tables are called by their names


def _words_of_types(pack: Pack) -> list[str]:
    return [*(word for kind, spec in pack.node_types.items() for word in (kind, spec.label_ko)), *TABLE_WORDS]


def words_of_pack(pack: Pack, kind: str) -> dict[str, Asked]:
    """Relation -> the words with which a question about a thing of this type asks for it."""
    words = {name: spec.asked.of_ends(kind in spec.src, kind in spec.dst) for name, spec in pack.rels.items()}
    return {**words, RESTORES: RESTORE_WORDS} if UPDATE in words else words


_SAID_OF_ANY = (WRITE, "reads", "calls", "imports", USES_COMPONENT)  # "none" is said of a thing of any type


def _that_it_can_have(asked: Mapping[str, str], pack: Pack, kind: str) -> dict[str, str]:
    """Only tables have rows that are created, changed or deleted: "who changed this function?" asks for no relation of the map.
    Of another relation that the type of the thing can stand at one end of, that end is meant, however the question words it, unless
    it shares its words with a relation that may be meant instead: "what does this function change?" asks for no ticket."""
    out = {}
    for rel, way in asked.items():
        stored = UPDATE if rel == RESTORES else rel
        if stored in _SAID_OF_ANY:
            out[rel] = way
            continue
        ends = [end for end, types in ((IN, pack.rels[stored].dst), (OUT, pack.rels[stored].src)) if kind in types]
        if ways := [end for end in ends if way in ("", end)] if stored in WRITES or pack.rels[stored].asked.shared else ends:
            out[rel] = ways[0] if len(ways) == 1 else way
    return out


def _without_empty_guesses(asked: Mapping[str, str], entries: Collection[Mapping[str, Any]], pack: Pack) -> dict[str, str]:
    """A relation that shares its words with another one, or is the retired name of it, is not told as a list of none when the other
    one was asked for too."""
    there = {e["rel"] for e in entries}
    guessed = {rel for rel in asked if rel in pack.rels and rel not in _SAID_OF_ANY and rel not in there
               and (pack.rels[rel].asked.shared or any(meant.name != rel and meant.name in asked for _, meant in pack.rels[rel].shared))}
    return {rel: way for rel, way in asked.items() if rel not in guessed or guessed == asked.keys()}


def _state(view: CheckedView, key: str) -> dict[str, str]:
    """What is wrong with the evidence of a row that is shown all the same, or the citation of its newer version."""
    if entries := view.stale.get(key):
        return {"status": _worst([e["status"] for e in entries])}
    newer = view.newer.get(key, {})  # of several versions the one of the greatest number counts
    return {"status": "superseded", "superseded_by": newer[max(newer, key=int)]} if newer else {}


def where_of(pack: Pack, proof: Mapping[str, Any]) -> str:
    """Source and place of this evidence, as a person reads it."""
    spec = pack.evidence_kinds.get(str(proof["kind"]))
    adapter = spec.adapter if spec else str(proof["kind"])
    where = extract_version_and_locator(adapter, json.loads(proof["locator_json"]), json.loads(proof["anchor_json"]))[0]
    return f"{proof['source']}:{where}"


def _statements(proofs: list[dict[str, Any]]) -> list[tuple[str, Mapping[str, Any] | None, Mapping[str, Any]]]:
    """(what is apart, the evidence, what it says) for each list that a relation belongs into: most have one."""
    found: dict[str, tuple[str, Mapping[str, Any] | None, Mapping[str, Any]]] = {}
    for proof in proofs:
        what = json.loads(proof["locator_json"])
        if "said" in what:
            kind = apart(str(what["said"]))
            found.setdefault(kind, (kind, proof, what))
    return list(found.values()) or [("", None, {})]


def _add_refuted(entries: dict[str, list[dict[str, Any]]], keys: set[str]) -> None:
    """A refuted relation is counted for both of its ends that were asked about."""
    for key in sorted(keys):
        src, rel, dst = key.removeprefix("edge:").split("|")
        for nid, way, other in ((dst, IN, src), (src, OUT, dst)):
            if nid in entries:
                entries[nid].append({"rel": rel, "direction": way, "why": "refuted", "item": None, "other": other})


class RelationLines:
    """What an answer says of each of these relations: its evidence, its grade and its marks. `nodes`: the things at their ends by id,
    `listed`: the relations that are said, `several`: id -> that its name has several definitions."""

    def __init__(self, view: CheckedView, pack: Pack, nodes: Mapping[str, Mapping[str, Any]], edges: Collection[Mapping[str, Any]],
                 listed: Collection[dict[str, Any]], several: Mapping[str, str], dates: Dates) -> None:
        self.view, self.pack, self.nodes, self.several = view, pack, nodes, several
        all_edges = (*edges, *listed)
        edge_keys = list(dict.fromkeys(edge_key(e) for e in all_edges))
        node_ids = {str(end) for e in all_edges for end in (e["src"], e["dst"])} | set(nodes)
        all_keys = [*edge_keys, *(f"node:{nid}" for nid in node_ids)]
        view.newer.read(all_keys)
        view.stale.read(all_keys)
        view.refuted.read(all_keys)
        view.by_person.read(all_keys)
        view.decisions.read(node_ids)
        self._evidence = view.full.evidence_of(all_keys)
        proofs = {edge_key(e): self.cited(edge_key(e)) for e in listed}
        rows = graded({"e": {"kind": "edges", "items": list(listed)}}, view.refuted, view.by_person, view.addresses, proofs)
        self.known: dict[str, dict[str, Any]] = {edge_key(e): e for e in rows["e"]["items"]}
        self._recorded = dates(list(self.known)) if self.known else {}

    def cited(self, key: str) -> list[dict[str, Any]]:
        if key not in self._evidence:
            self._evidence[key] = self.view.full.evidence(key)
        return self._evidence[key]

    def place(self, key: str, first: Mapping[str, Any] | None = None) -> str:
        if not (rows_of := self.cited(key)):
            return ""
        return where_of(self.pack, first or rows_of[0])

    def item(self, edge: Mapping[str, Any], other: str, proof: Mapping[str, Any] | None = None, what: Mapping[str, Any] = {}) -> dict[str, Any]:
        """The thing at the end `other` of this relation, as a list names it."""
        view, key, node = self.view, edge_key(edge), self.nodes.get(other, {})
        own = self.place(key, proof)
        marks = {k: edge[k] for k in GRADED if edge.get(k)}
        if ends := [end for end in (str(edge["src"]), str(edge["dst"])) if is_open(view.decisions.get(end))]:
            marks["undecided"] = ends
        if beside := stands_beside(edge, view.decisions).strip():
            marks["decisions"] = beside
        if several := self.several.get(str(edge["dst"])) if other == edge["dst"] else None:
            marks["several_definitions"] = several
        if proofs := [proof] if proof else self.cited(key) or self.cited(f"node:{other}"):
            marks["source"] = str(proofs[0]["source"])  # in whose code the place of this item is
        cited = self.cited(key)
        if not proof and (also := {str(p["source"]): p for p in reversed(cited) if p["source"] != cited[0]["source"]}):
            marks["also"] = [where_of(self.pack, also[source]) for source in sorted(also)]  # what the other field says of it
        if (meant := self.pack.meaning(str(edge["rel"]), *(str(self.nodes.get(str(edge[end]), {}).get("type", "")) for end in ("src", "dst")))) and meant.weak:
            marks["no_reason"] = True
        if tool := imported_from(cited):
            marks["imported_from"] = mask_values(tool)
        if linked := _link_of(cited):
            marks["link"] = linked
        if values := in_words(edge, WORD if linked else ""):  # the list is called by the word of a link already
            marks["values"] = values
        marks |= {name: str(what[of]) for name, of in (("said", "said"), ("unsure", "why")) if what.get(of)}
        return {"id": other, "type": str(node.get("type", "")), "label": str(node.get("label", "")), "place": own or self.place(f"node:{other}"),
                "confidence": str(edge["confidence"]), **({} if own else {"no_evidence": True}), **({} if edge.get("origin") == "extract" else {"by_hand": True}),
                **marks, **_state(view, key), **self._recorded.get(key, RecordDate()).to_dict()}


def why_left_out(view: CheckedView, edge: Mapping[str, Any]) -> str:
    """The strongest reason a relation is outside the current view."""
    return _worst([e["status"] for k in (edge_key(edge), f"node:{edge['src']}", f"node:{edge['dst']}") for e in view.stale.get(k, ())])


def _collected(
    view: CheckedView, shown: KnowledgeStore, pack: Pack, question: str, called: Mapping[str, str], outcome: QueryOutcome, dates: Dates,
    look: bool, walk: bool = True,
) -> list[dict[str, Any]]:
    found, edges = view.full.neighbours(list(called), depth=1)
    here = edges if shown is view.full else shown.edges_of(list(called), depth=1)
    nodes = {str(n["id"]): n for n in found}
    keys = {edge_key(e) for e in here}
    view.stale.read([*(edge_key(e) for e in edges), *(f"node:{nid}" for nid in nodes)])
    unchecked = {edge_key(e) for e in edges if why_left_out(view, e) == "unchecked"}
    keys |= unchecked
    lines = RelationLines(view, pack, nodes, edges, [e for e in edges if edge_key(e) in keys], outcome.several, dates)
    known, cited, place = lines.known, lines.cited, lines.place

    def under(edge: Mapping[str, Any]) -> str:
        meant = pack.meaning(str(edge["rel"]), *(str(nodes.get(str(edge[end]), {}).get("type", "")) for end in ("src", "dst")))
        return meant.under if meant else ""

    entries: dict[str, list[dict[str, Any]]] = {nid: [] for nid in called}
    for edge in edges:
        key = edge_key(edge)
        row = known.get(key)
        why = "" if row else why_left_out(view, edge)
        for nid, way, other in ((str(edge["dst"]), IN, str(edge["src"])), (str(edge["src"]), OUT, str(edge["dst"]))):
            if nid in entries:
                about = {"rel": edge["rel"], "direction": way, "under": under(edge), "why": why, "other": other}
                if row is None:
                    entries[nid].append({**about, "item": None})
                    continue
                for kind, proof, what in _statements(cited(key) if row["rel"] in WRITES else []):
                    item = lines.item(row, other, proof, what)
                    if key in unchecked:
                        item["status"] = "unchecked"
                        item.pop("superseded_by", None)
                    entries[nid].append({**about, "apart": kind, "item": item})
    view.refuted_at.read(called)
    _add_refuted(entries, {k for nid in called for k in view.refuted_at.get(nid, ())} - {edge_key(e) for e in edges})

    listed_once = {nid: without_the_wider(those) for nid, those in entries.items()}
    look = look or asks_what_to_look_at(question, called.values())
    labels = {rel: pack.rels[rel].label_ko for rel in (in_order(pack) if look else pack.rels)}
    asked: dict[str, dict[str, str]] = {nid: {} for nid in called}
    if walk and not look:  # "before I change it" asks for every kind, not for what changes it
        for nid, written in called.items():
            kind = str(nodes.get(nid, {}).get("type", ""))
            said = asked_for(question, written, called.values(), words_of_pack(pack, kind), _words_of_types(pack))
            asked[nid] = _without_empty_guesses(_that_it_can_have(said, pack, kind), listed_once[nid], pack)
            seeds = seed_kinds(rel for rel, way in asked[nid].items() if way in ("", IN))
            if seeds is None or seeds:
                listed_once[nid] = list(entries[nid])
    if not look and not any(listed_once.values()) and not any(asked.values()):
        return []
    named = {f"node:{nid}": cited(f"node:{nid}") for nid in called}
    themselves = graded({"n": {"kind": "nodes", "items": [nodes[nid] for nid in called if nid in nodes]}}, view.refuted, view.by_person, view.addresses, named)
    graded_as = {str(n["id"]): n for n in themselves["n"]["items"]}
    out = []
    names = {nid: names_of(pack, str(nodes.get(nid, {}).get("type", "")), listed_once[nid]) for nid in called}
    for nid in called:
        node = graded_as.get(nid, {})
        mark = {k: node[k] for k in GRADED if node.get(k)} | ({"several_definitions": outcome.several[nid]} if nid in outcome.several else {})
        if stands := describe(view.decisions.get(nid)).strip():
            mark["decisions"] = stands
        if shown is not view.full and f"node:{nid}" in view.stale:
            out.append({"id": nid, "type": str(node.get("type", "")), "label": str(node.get("label", "")), "place": "", "not_current": True,
                        **_state(view, f"node:{nid}"), "groups": grouped(listed_once[nid], asked[nid], labels, names[nid])})
            continue
        kind = str(node.get("type", ""))  # only what has a relation of an order is walked
        ordered = walk and any((meant := pack.meaning(e["rel"], kind, kind)) and meant.waits for e in listed_once[nid])
        blocking = blocking_of(shown, view.full, pack, nid, view.refuted, view.stale, place, cited) if ordered else {}
        of = cited(f"node:{nid}")
        out.append({
            **({"blocking": blocking} if blocking else {}),
            **({"source": str(of[0]["source"])} if of else {}),
            **({"asked_incoming": incoming} if (incoming := sorted(rel for rel, way in asked[nid].items() if way in ("", IN))) else {}),
            "id": nid, "type": str(node.get("type", "")), "label": str(node.get("label", "")), "place": place(format_row_key("node", (nid,))),
            "confidence": str(node.get("confidence", "heuristic")), **mark, **_state(view, f"node:{nid}"), "groups": grouped(listed_once[nid], asked[nid], labels, names[nid]),
            **({"table": True} if (spec := pack.node_types.get(str(node.get("type", "")))) and spec.part == "data" else {}),
        })
    _note_unresolved(shown, out)
    _add_callers_above(view, shown, [one for one in out[:OPENED] if walk and not one.get("not_current")])
    return mask_tree([{**marked(pack, one), "look": {}} for one in out] if look else out)


def _note_unresolved(shown: KnowledgeStore, relations: Collection[dict[str, Any]]) -> None:
    callers: dict[str, list[dict[str, Any]]] = {}
    for one in relations:
        if not one.get("source") or one.get("not_current"):
            continue
        for group in one["groups"]:
            if group["rel"] == "calls" and group["direction"] == IN:
                callers.setdefault(new_id(INDEX, one["source"], ""), []).append(group)
    for index in shown.neighbours(list(callers), depth=0)[0] if callers else []:
        if count := unresolved_count(index):
            for group in callers.get(index["id"], []):
                group["unresolved"] = count


def _add_callers_above(view: CheckedView, shown: KnowledgeStore, relations: Collection[dict[str, Any]]) -> None:
    """Who calls the method that this one implements may arrive here when the program runs. They are no callers that the code names, so
    they stand beside the list: `above` has the methods, and those of their callers that the list does not have."""
    for one in relations:
        group = next((g for g in one["groups"] if g["rel"] == "calls" and g["direction"] == IN), None)
        if group is None or not any(g["rel"] == OVERRIDES and g["direction"] == OUT and g["shown"] for g in one["groups"]):
            continue
        ring, methods = [one["id"]], list[str]()
        while ring:
            links = _in_force(view, shown.edges_of(ring, OVERRIDES, OUT))
            ring = sorted({str(e["dst"]) for e in links} - {one["id"], *methods})
            methods += ring
        listed = {one["id"], *(item["id"] for item in group["items"])}
        if callers := sorted({str(e["src"]) for e in _in_force(view, shown.edges_of(methods, "calls", IN))} - listed):
            group["above"] = {"of": methods, "total": len(callers), "items": callers}


def _in_force(view: CheckedView, edges: Collection[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    view.refuted.read([*(edge_key(e) for e in edges), *(f"node:{e['src']}" for e in edges)])
    return [e for e in edges if edge_key(e) not in view.refuted and f"node:{e['src']}" not in view.refuted]


def _link_of(proof: list[dict[str, Any]]) -> dict[str, Any]:
    """What a service itself says of a link: that it is one, and what a person clicks on."""
    said = [where for one in proof if (where := json.loads(one["locator_json"])).get("link")]
    return {"by": sorted({str(where["by"]) for where in said if where.get("by")})} if said else {}


def edge_key(edge: Mapping[str, Any]) -> str:
    return format_row_key("edge", (edge["src"], edge["rel"], edge["dst"]))


def _worst(states: list[str]) -> str:
    """One reason for a relation with several: that it changed is known, that nobody could look is not."""
    return next((s for s in ("changed", "gone", "unchecked") if s in states), "changed")


__all__ = ["Dates", "RelationLines", "direct_relations", "edge_key", "where_of", "why_left_out"]
