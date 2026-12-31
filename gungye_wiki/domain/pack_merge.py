"""Several packs in one knowledge base: they are read as one pack, and every use case sees only that one.

Inside one pack nothing changes: its relations join what the pack says. Between types that no pack has
together, the catalogue of relations says what may be joined, by the roles of the types. What two packs say
differently under one name is refused with both names, never settled by the order of the list.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Any

from gungye_wiki.domain.asked_words import merged
from gungye_wiki.domain.disclosure import RESERVED
from gungye_wiki.domain.documents import NAMES, with_documents
from gungye_wiki.domain.drawn_screens import VIEW
from gungye_wiki.domain.index_type import with_index
from gungye_wiki.domain.links import with_links
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import ANY, DECISION, KEEP, ROLES, ChunkerRule, EvidenceKindSpec, NodeTypeSpec, Pack, RelSpec
from gungye_wiki.domain.relation_catalogue import Catalogue
from gungye_wiki.domain.writer_rules import GAP

_EVERY = "*"


class _Clashes(list[str]):
    def one_of(self, what: str, said: Iterable[tuple[str, Any]], default: Any) -> Any:
        """The value that the packs say; saying nothing (`default`) goes along with every value."""
        told = [(pack, value) for pack, value in said if value != default]
        for pack, value in told[1:]:
            if value != told[0][1]:
                self.append(f"{what}: {told[0][0]} says {told[0][1]!r}, {pack} says {value!r}")
        return told[0][1] if told else default


def _named(packs: Sequence[Pack], part: str) -> dict[str, list[tuple[str, Any]]]:
    """Everything of one kind, by name: which pack says what. The built-in names come again at the end."""
    found: dict[str, list[tuple[str, Any]]] = {}
    for pack in packs:
        for name, spec in getattr(pack, part).items():
            if not name.startswith(RESERVED):
                found.setdefault(name, []).append((pack.name, spec))
    return found


def _types(packs: Sequence[Pack], clash: _Clashes) -> dict[str, NodeTypeSpec]:
    made = {}
    for name, said in _named(packs, "node_types").items():
        fields = {}
        for key in dict.fromkeys(f for _, spec in said for f in spec.fields):
            fields[key] = clash.one_of(f"type {name!r}, field {key!r}", [(p, s.fields.get(key)) for p, s in said], None)
        made[name] = replace(
            said[0][1], fields=fields,
            writer=said[0][1].writer if len({s.writer for _, s in said}) == 1 else clash.one_of(
                f"type {name!r}, writer", [(p, s.writer or "anyone") for p, s in said], None),
            role=clash.one_of(f"type {name!r}, role", [(p, s.role) for p, s in said], ""),
            part=clash.one_of(f"type {name!r}, role", [(p, s.part) for p, s in said], ""),
            original=clash.one_of(f"type {name!r}, original", [(p, s.original) for p, s in said], KEEP),
            looked_up_by_fields=clash.one_of(f"type {name!r}, looked_up_by_fields", [(p, s.looked_up_by_fields) for p, s in said], False),
            category=clash.one_of(f"type {name!r}, category", [(p, s.category) for p, s in said], ""),
            readable=tuple(dict.fromkeys(name for _, s in said for name in s.readable)))
    return made


def _kinds(packs: Sequence[Pack], every: dict[str, NodeTypeSpec], clash: _Clashes) -> dict[str, EvidenceKindSpec]:
    made = {}
    for name, said in _named(packs, "evidence_kinds").items():
        def joined(part: str) -> dict[str, Any]:
            keys = dict.fromkeys(k for _, spec in said for k in getattr(spec, part))
            return {k: clash.one_of(f"evidence kind {name!r}, {part} {k!r}", [(p, getattr(s, part).get(k)) for p, s in said], None) for k in keys}

        types = tuple(dict.fromkeys(t for _, spec in said for t in spec.node_types))
        if GAP in every and any(t in every and every[t].part == VIEW for t in types):
            types = tuple(dict.fromkeys((*types, GAP)))  # which code draws this screen, a question that no pack can ask alone
        made[name] = EvidenceKindSpec(
            name, clash.one_of(f"evidence kind {name!r}, adapter", [(p, s.adapter) for p, s in said], None),
            (_EVERY,) if _EVERY in types else types, joined("locator_schema"), joined("settings"),
            clash.one_of(f"evidence kind {name!r}, authority", [(p, s.authority) for p, s in said], 0))
    return made


def _chunkers(packs: Sequence[Pack], clash: _Clashes) -> tuple[ChunkerRule, ...]:
    found: dict[tuple[str, tuple[str, ...]], tuple[str, ChunkerRule]] = {}
    for pack in packs:
        for rule in pack.chunkers:
            first = found.setdefault((rule.source_kind, rule.globs), (pack.name, rule))
            clash.one_of(f"cutting {rule.source_kind!r} files {', '.join(rule.globs)}", [(first[0], first[1].strategy), (pack.name, rule.strategy)], None)
    return tuple(rule for _, rule in found.values())


def _across(packs: Sequence[Pack], types: dict[str, NodeTypeSpec]) -> list[tuple[str, str]]:
    """Pairs of types that no single pack has together, with a role at both ends."""
    known = [{t for t in pack.node_types} for pack in packs]
    return [
        (a, b) for a in types for b in types
        if types[a].part and types[b].part and not any(a in one and b in one for one in known)
    ]


def _relations(packs: Sequence[Pack], types: dict[str, NodeTypeSpec], catalogue: Catalogue, clash: _Clashes) -> dict[str, RelSpec]:
    named, across = _named(packs, "rels"), _across(packs, types)
    made = {}
    for name in dict.fromkeys((*named, *catalogue.relations)):
        said, shared = named.get(name, []), catalogue.relations.get(name)
        pairs: dict[tuple[str, str], str] = {}
        for pack, spec in said:
            for pair in ((a, b) for a in spec.src for b in spec.dst):
                if any(kind in spec.external_types and kind not in types for kind in pair):
                    continue
                pairs[pair] = clash.one_of(
                    f"relation {name!r}, {' -> '.join(pair)}, writer",
                    [("another pack", pairs.get(pair)), (pack, spec.writer)], None)
        if shared and ANY not in shared.now:
            # A relation with a role is how the program knows which decision holds, so it joins decisions alone.
            kept = {DECISION} if any(spec.role for _, spec in said) else set(ROLES)
            for a, b in across:
                if {types[a].part, types[b].part} <= kept and shared.joins(types[a].part, types[b].part) and types[a].part not in shared.now:
                    pairs.setdefault((a, b), shared.writer)
        if not pairs:
            continue
        if said:
            first = said[0][1]
        elif shared:
            first = RelSpec(name, name, (), (), shared.writer, shared=catalogue.of(name))
        else:  # a name is one of a pack or of the catalogue
            continue
        if not shared:
            clash.one_of(f"relation {name!r}, label_ko", [(p, s.label_ko) for p, s in said], None)
            clash.one_of(f"relation {name!r}, meaning", [(p, {k: v for k, v in s.said.items() if k != "asked"}) for p, s in said], None)
        made[name] = replace(
            first, src=tuple(dict.fromkeys(a for a, _ in pairs)), dst=tuple(dict.fromkeys(b for _, b in pairs)), pairs=pairs,
            role=clash.one_of(f"relation {name!r}, role", [(p, s.role) for p, s in said], ""),
            fields={key: clash.one_of(f"relation {name!r}, field {key!r}", [(p, s.fields.get(key)) for p, s in said], None)
                    for key in dict.fromkeys(f for _, s in said for f in s.fields)},
            own=next((s.own for _, s in said if s.own), None),
            asked=merged(*(s.asked for _, s in said), *(meant.asked for _, meant in catalogue.of(name))))
    return made


def pack_of(pack: Pack, rows: Rows, table: str, row: dict[str, Any]) -> Pack:
    """The pack whose checklist a row is reviewed with: the one that has its type, or that joins this pair of types.

    A relation across packs goes with the pack of its source. Of several the first by name, not by the list in `kb.toml`.
    """
    def kind(node: str) -> str:
        return found["type"] if (found := rows.get("node", (node,))) else ""

    parts = sorted((p for p in pack.parts if p.reviewer_md), key=lambda p: p.name)
    if not parts:
        return pack
    having = [p for p in parts if table == "node" and row["type"] in p.node_types]
    if table == "edge":
        src, dst = kind(row["src"]), kind(row["dst"])
        having = [p for p in parts if row["rel"] in p.rels and p.rels[row["rel"]].allows(src, dst)] or [p for p in parts if src in p.node_types]
    return (having or parts)[0]


def merge_packs(packs: Sequence[Pack], catalogue: Catalogue) -> Pack:
    """What the KB reads its rows with; the type of a document is added here, at the end, so that no two packs differ about it.

    ValueError with everything that two packs say differently."""
    if len(packs) == 1:
        return with_documents(packs[0], catalogue.of(NAMES))
    names = [p.name for p in packs]
    if not packs or len(set(names)) < len(names):
        raise ValueError(f"packs {', '.join(names) or '(none)'}: each pack is named once")
    clash = _Clashes()
    types = _types(packs, clash)
    made = Pack(
        name="+".join(names), version="+".join(p.version for p in packs),
        description_ko=" / ".join(p.description_ko for p in packs), checklist_version=next((p for p in packs if p.reviewer_md), packs[0]).checklist_version,
        max_steps=max(p.max_steps for p in packs), max_rows=max(p.max_rows for p in packs),
        node_types=types, rels=_relations(packs, types, catalogue, clash),
        concept_rels=tuple(dict.fromkeys(r for p in packs for r in p.concept_rels)),
        evidence_kinds=_kinds(packs, types, clash), chunkers=_chunkers(packs, clash),
        extractors=tuple({(replace(r, name="").__repr__()): r for p in reversed(packs) for r in reversed(p.extractors)}.values())[::-1],
        term_rules=tuple(dict.fromkeys(
            replace(r, node_types=tuple(t for t in p.node_types if not t.startswith(RESERVED))) if _EVERY in r.node_types or not r.node_types else r
            for p in packs for r in p.term_rules)),
        term_seeds=tuple(dict.fromkeys(s for p in packs for s in p.term_seeds)),
        reviewer_md=next((p.reviewer_md for p in packs if p.reviewer_md), ""), migrations=tuple(m for p in packs for m in p.migrations),
        has_examples=any(p.has_examples for p in packs), has_eval=any(p.has_eval for p in packs),
        raw_fingerprint=hashlib.sha256("\0".join(p.raw_fingerprint for p in packs).encode()).hexdigest(),
        gap_reasons={
            reason: clash.one_of(f"gap reason {reason!r}", [(p.name, p.gap_reasons.get(reason)) for p in packs], None)
            for reason in dict.fromkeys(r for p in packs for r in p.gap_reasons)},
        parts=tuple(packs),
    )
    if clash:
        raise ValueError("these packs do not go together: " + "; ".join(dict.fromkeys(clash)))
    return with_links(with_documents(with_index(made), catalogue.of(NAMES)))
