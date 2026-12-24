"""What each relation name means, once for all packs.

`packs/relations.toml` holds it. A pack only says which of its types a relation joins, so two packs cannot
drift apart about its direction. The program asks for the properties and knows no relation by its name.
A relation that is not in the catalogue is one-way and has only the label of its pack.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.domain.pack_schema import DECISION, RESERVED, TWO_WAY, VALID_FIELD_TYPES, VALID_WRITERS, FieldSpec, Names, Pack, RelationMeaning

PURPOSES = ("structure", "execution", "data", "rule", "change", "order", "conflict", "sameness", "undecided")
WAYS = ("one", TWO_WAY)
ENDS = ("src", "dst")
PARTS = ("code", "door", "queue", "data", "work", "text", "view", "rule", DECISION)  # what a type is, across domains
_KNOWN = frozenset(RelationMeaning.__dataclass_fields__) - {"name"}
MAY_SAY = _KNOWN - {"writer", "now"}  # of a relation in a pack; `writer` is a word of the pack itself


@dataclass(frozen=True)
class Catalogue:
    relations: Mapping[str, RelationMeaning] = field(default_factory=dict)
    parts: Mapping[str, str] = field(default_factory=dict)  # known type name -> what it is

    def of(self, name: str) -> RelationMeaning | None:
        """The meaning of `name`; of a retired name the meaning of the one that is used instead."""
        found = self.relations.get(name)
        return self.relations.get(found.now) if found and found.now else found


def _names(relation: str, end: str, raw: Any) -> Names:
    if not isinstance(raw, Mapping) or set(raw) != {"ko", "en"} or not all(isinstance(v, str) and v.strip() for v in raw.values()):
        raise ValueError(f"relation {relation!r}: {end} needs a name in ko and in en")
    return Names(raw["ko"], raw["en"])


def _meaning(relation: str, raw: Mapping[str, Any]) -> RelationMeaning:
    if unknown := sorted(set(raw) - _KNOWN):
        raise ValueError(f"relation {relation!r}: unknown field {', '.join(unknown)}")
    said = dict(raw)
    for end in ("at_src", "at_dst"):
        if end in said:
            said[end] = _names(relation, end, said[end])
    if said.get("way") == TWO_WAY and "at_src" in said:
        said.setdefault("at_dst", said["at_src"])
    if "between" in said:
        said["between"] = tuple((str(a), str(b)) for a, b in said["between"])
    if "fields" in said:
        said["fields"] = {name: FieldSpec.parse(name, str(spec)) for name, spec in said["fields"].items()}
    return RelationMeaning(name=relation, **said)


def _values(r: RelationMeaning) -> Iterable[str]:
    for name, value, allowed in (
        ("purpose", r.purpose, PURPOSES), ("way", r.way, WAYS), ("waits", r.waits, ("", *ENDS)),
        ("follows", r.follows, ("", *ENDS, "both")), ("proof", r.proof, ("", "both")), ("writer", r.writer, tuple(sorted(VALID_WRITERS))),
    ):
        if value not in allowed:
            yield f"{name} = {value!r} is none of {', '.join(a for a in allowed if a)}"
    for spec in r.fields.values():
        if spec.field_type not in VALID_FIELD_TYPES:
            yield f"field {spec.name!r} has the unknown type {spec.field_type!r}"


def _wrong(r: RelationMeaning, known: Mapping[str, RelationMeaning]) -> Iterable[str]:
    if r.name.startswith(RESERVED):
        yield f"names that begin with {RESERVED!r} are kept for links between knowledge bases"
    if r.now:
        if r.now not in known or known[r.now].now:
            yield f"now = {r.now!r} is no relation in use"
        return
    yield from _values(r)
    if not r.means.strip():
        yield "means is missing"
    if r.at_src is None or r.at_dst is None:
        yield "a name is missing for one end"
    elif r.way == TWO_WAY and r.at_src != r.at_dst:
        yield "a two-way relation has one name for both ends"
    elif r.way != TWO_WAY and (r.at_src.ko == r.at_dst.ko or r.at_src.en == r.at_dst.en):
        yield "both ends have the same name, so nobody can tell who acts"
    if r.way == TWO_WAY and (r.waits or r.follows in ENDS):
        yield "a two-way relation has no end that waits or follows alone"
    if r.under and (r.under == r.name or r.under not in known or known[r.under].now or known[r.under].under):
        yield f"under = {r.under!r} is no wider relation in use"
    if not r.between:
        yield "between is missing"
    for part in sorted({p for pair in r.between for p in pair} - {"*", *PARTS}):
        yield f"between names the unknown role {part!r}"


def read_catalogue(raw: Mapping[str, Any]) -> Catalogue:
    """Raises ValueError with everything that is wrong."""
    if unknown := sorted(set(raw) - {"relations", "roles"}):
        raise ValueError(f"unknown table {', '.join(unknown)}")
    made = Catalogue(
        {str(name): _meaning(str(name), said) for name, said in raw.get("relations", {}).items()},
        {str(name): str(part) for name, part in raw.get("roles", {}).items()},
    )
    wrong = [f"relation {r.name!r}: {what}" for r in made.relations.values() for what in _wrong(r, made.relations)]
    wrong += [f"type {name!r}: unknown role {part!r}" for name, part in made.parts.items() if part not in PARTS]
    if wrong:
        raise ValueError("; ".join(wrong))
    return made


# What a pack may not say otherwise: two meanings under one name could not be told apart in an answer.
_FIXED = ("way", "purpose", "waits", "follows")


def with_meanings(pack: Pack, catalogue: Catalogue) -> Pack:
    """The pack with the meaning of each of its relations and what each of its types is."""
    wrong, rels = [], {}
    for name, rel in pack.rels.items():
        own, shared = rel.said, catalogue.of(name)
        if shared is not None:
            wrong += [
                f"relation {name!r}: {what} = {own[what]!r}, but packs/relations.toml says {getattr(shared, what) or 'none'!r}; "
                "give the relation of this pack another name"
                for what in _FIXED if what in own and own[what] != getattr(shared, what)
            ]
            rels[name] = replace(rel, meaning=shared)
        elif own:
            try:
                rels[name] = replace(rel, meaning=_meaning(name, own))
                wrong += [f"relation {name!r}: {what}" for what in _values(rels[name].meaning) if not what.startswith("purpose = ''")]
            except (TypeError, ValueError) as exc:
                wrong.append(str(exc))
        else:
            rels[name] = rel
    if wrong:
        raise ValueError("; ".join(wrong))
    types = {name: replace(spec, part=spec.role or catalogue.parts.get(name, "")) for name, spec in pack.node_types.items()}
    return replace(pack, rels=rels, node_types=types)


def meaning_warnings(pack: Pack, catalogue: Catalogue) -> list[str]:
    """Relations of a pack that work and say less, or something else, than its author may expect."""
    found = []
    for name, rel in sorted(pack.rels.items()):
        if name.startswith(RESERVED):
            continue
        shared = catalogue.of(name)
        if shared is None:
            if rel.meaning is None:
                found.append(f"relation {name!r} is not in packs/relations.toml and says neither its way nor a name for each end")
            continue
        if shared.name != name:
            found.append(f"relation {name!r} is retired; use {shared.name!r}")
        if rel.writer != shared.writer:
            found.append(f"relation {name!r} is written by {rel.writer or 'anyone'!r} here and by {shared.writer or 'anyone'!r} elsewhere")
        for src in rel.src:
            for dst in rel.dst:
                ends = [pack.node_types[t].part if t in pack.node_types else "" for t in (src, dst)]
                if all(ends) and not shared.joins(*ends):
                    found.append(f"relation {name!r} joins {src} -> {dst}, which its meaning does not cover: {shared.means}")
    return found
