"""What each relation name means, once for all packs.

`packs/relations.toml` holds it. A pack only says which of its types a relation joins, so two packs cannot
drift apart about its direction. The program asks for the properties and knows no relation by its name.
The meaning holds for pairs of types whose roles the catalogue names (`Pack.meaning`). Every other pair is
one-way and has only the label of its pack, or what the pack itself says.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.domain.pack_schema import RESERVED, ROLES, TWO_WAY, VALID_FIELD_TYPES, VALID_WRITERS, FieldSpec, Names, Pack, RelationMeaning

PURPOSES = ("structure", "execution", "data", "rule", "change", "order", "conflict", "sameness", "undecided")
WAYS = ("one", TWO_WAY)
ENDS = ("src", "dst")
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
    for part in sorted({p for pair in r.between for p in pair} - {"*", *ROLES}):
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
    wrong += [f"type {name!r}: unknown role {part!r}" for name, part in made.parts.items() if part not in ROLES]
    if wrong:
        raise ValueError("; ".join(wrong))
    return made


# What a pack may not say otherwise: two meanings under one name could not be told apart in an answer.
_FIXED = ("way", "purpose", "waits", "follows")


def _pairs(pack: Pack, name: str) -> tuple[list[str], list[str]]:
    """The pairs of types that have the shared meaning of the relation, and the others."""
    rel, fits, others = pack.rels[name], [], []
    for src in rel.src:
        for dst in rel.dst:
            held = rel.shared is not None and pack.meaning(name, src, dst) is rel.shared
            (fits if held else others).append(f"{src} -> {dst}")
    return fits, others


def with_meanings(pack: Pack, catalogue: Catalogue) -> Pack:
    """The pack with what the catalogue says of its relations and types."""
    wrong, rels = [], {}
    for name, rel in pack.rels.items():
        own = None
        if rel.said:
            try:
                own = _meaning(name, rel.said)
                wrong += [f"relation {name!r}: {what}" for what in _values(own) if not what.startswith("purpose = ''")]
            except (TypeError, ValueError) as exc:
                wrong.append(str(exc))
        rels[name] = replace(rel, own=own, shared=catalogue.of(name))
    types = {name: replace(spec, part=spec.role or catalogue.parts.get(name, "")) for name, spec in pack.node_types.items()}
    made = replace(pack, rels=rels, node_types=types)
    for name, rel in rels.items():
        if rel.shared and rel.own and _pairs(made, name)[0]:
            wrong += [
                f"relation {name!r}: {what} = {rel.said[what]!r}, but packs/relations.toml says {getattr(rel.shared, what) or 'none'!r}; "
                "give the relation of this pack another name"
                for what in _FIXED if what in rel.said and rel.said[what] != getattr(rel.shared, what)
            ]
    if wrong:
        raise ValueError("; ".join(wrong))
    return made


def meaning_warnings(pack: Pack) -> list[str]:
    """Relations of a pack that work and say less than its author may expect."""
    found = []
    for name, rel in sorted(pack.rels.items()):
        if name.startswith(RESERVED):
            continue
        fits, others = _pairs(pack, name)
        if rel.shared is None:
            if rel.own is None:
                found.append(f"relation {name!r} is not in packs/relations.toml and says neither its way nor a name for each end")
            continue
        if others and rel.own is None:
            bare = sorted({t for t in (*rel.src, *rel.dst) if t in pack.node_types and not pack.node_types[t].part})
            meant = f"give a role to {', '.join(bare)}" if bare else "use a relation that joins these types"
            found.append(
                f"relation {name!r} is shown by its plain name for {', '.join(others)}: packs/relations.toml means "
                f"{rel.shared.means!r} by it, between other roles. If that is meant, {meant}; if not, give the relation another name"
            )
        if fits and rel.shared.name != name:
            found.append(f"relation {name!r} is retired; use {rel.shared.name!r}")
        if fits and rel.shared.writer and not rel.writer:
            found.append(f"relation {name!r} may be written by anyone here; in packs/relations.toml it is for {rel.shared.writer!r}")
    return found
