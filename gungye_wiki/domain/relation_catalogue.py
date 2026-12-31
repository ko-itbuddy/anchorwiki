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

from gungye_wiki.domain.asked_words import Asked, merged, read_asked
from gungye_wiki.domain.pack_schema import (
    ANY, RESERVED, ROLES, TWO_WAY, VALID_FIELD_TYPES, VALID_WRITERS, FieldSpec, Names, NodeTypeSpec, Pack, RelationMeaning, RelSpec,
)

PURPOSES = ("structure", "execution", "data", "rule", "change", "order", "conflict", "sameness", "undecided")
WAYS = ("one", TWO_WAY)
ENDS = ("src", "dst")
_KNOWN = frozenset(RelationMeaning.__dataclass_fields__) - {"name", "nth"}
MAY_SAY = _KNOWN - {"writer", "now"}  # of a relation in a pack; `writer` is a word of the pack itself


@dataclass(frozen=True)
class Catalogue:
    relations: Mapping[str, RelationMeaning] = field(default_factory=dict)
    parts: Mapping[str, str] = field(default_factory=dict)  # known type name -> what it is

    def of(self, name: str) -> tuple[tuple[str, RelationMeaning], ...]:
        """What `name` means, for a role of the source or ANY; where it is retired, the relation used instead."""
        found = self.relations.get(name)
        if found is None:
            return ()
        instead = tuple((role, self.relations[other]) for role, other in found.now.items())
        return instead if ANY in found.now else (*instead, (ANY, found))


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
    if "asked" in said:
        said["asked"] = read_asked(said["asked"])
    if "between" in said:
        said["between"] = tuple((str(a), str(b)) for a, b in said["between"])
    if isinstance(said.get("now"), str):
        said["now"] = {ANY: said["now"]}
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
    for name, said in (("stands_in", r.stands_in), ("once", r.once)):
        if not isinstance(said, bool):
            yield f"{name} = {said!r} is neither true nor false"
    if (r.stands_in or r.once) and not r.follows:
        yield "stands_in and once need follows"
    for spec in r.fields.values():
        if spec.field_type not in VALID_FIELD_TYPES:
            yield f"field {spec.name!r} has the unknown type {spec.field_type!r}"


def _wrong(r: RelationMeaning, known: Mapping[str, RelationMeaning]) -> Iterable[str]:
    if r.name.startswith(RESERVED):
        yield f"names that begin with {RESERVED!r} are kept for links between knowledge bases"
    for role, other in r.now.items():
        if role not in (ANY, *ROLES):
            yield f"now names the unknown role {role!r}"
        if other == r.name or other not in known or ANY in known[other].now:
            yield f"now = {other!r} is no relation in use"
    if ANY in r.now:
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
    if r.under and (r.under == r.name or r.under not in known or ANY in known[r.under].now or known[r.under].under):
        yield f"under = {r.under!r} is no wider relation in use"
    if not r.between:
        yield "between is missing"
    for part in sorted({p for pair in r.between for p in pair} - {*ROLES}):
        yield f"between names the unknown role {part!r}"


def read_catalogue(raw: Mapping[str, Any]) -> Catalogue:
    """Raises ValueError with everything that is wrong."""
    made = Catalogue(
        {name: replace(_meaning(name, said), nth=nth) for nth, (name, said) in enumerate(raw.items()) if name != "roles"},
        {str(kind): role for role, kinds in raw.get("roles", {}).items() for kind in kinds},
    )
    wrong = [f"relation {r.name!r}: {what}" for r in made.relations.values() for what in _wrong(r, made.relations)]
    wrong += [f"unknown role {role!r}" for role in raw.get("roles", {}) if role not in ROLES]
    if wrong:
        raise ValueError("; ".join(wrong))
    return made


# What a pack may not say otherwise: two meanings under one name could not be told apart in an answer.
_FIXED = ("way", "purpose", "waits", "follows", "stands_in", "once")


def _pairs(pack: Pack, name: str) -> tuple[dict[str, RelationMeaning], list[str]]:
    """The pairs of types that have a shared meaning under this name, and the others."""
    rel, fits, others = pack.rels[name], {}, []
    for src in rel.src:
        for dst in rel.dst:
            if any(kind in rel.external_types and kind not in pack.node_types for kind in (src, dst)):
                continue
            meant = pack.meaning(name, src, dst)
            if meant is None or meant is rel.own:
                others.append(f"{src} -> {dst}")
            else:
                fits[f"{src} -> {dst}"] = meant
    return fits, others


def _external_types(rel: RelSpec, types: Mapping[str, NodeTypeSpec], catalogue: Catalogue) -> dict[str, str]:
    """Allow a named type from a companion pack only where the catalogue joins the roles."""
    shared = catalogue.relations.get(rel.key)
    if shared is None or rel.role or shared.writer != rel.writer:
        return {}
    pairs = {(a, b) for a in rel.src for b in rel.dst}
    parts = {**catalogue.parts, **{name: spec.part for name, spec in types.items()}}
    unmatched = {name for a, b in pairs if not shared.joins(parts.get(a, ""), parts.get(b, "")) for name in (a, b)}
    return {name: parts[name] for name in (set(rel.src) | set(rel.dst)) - types.keys() - unmatched}


def with_meanings(pack: Pack, catalogue: Catalogue) -> Pack:
    """The pack with what the catalogue says of its relations and types."""
    wrong, rels = [], {}
    types = {name: replace(spec, part=spec.role or catalogue.parts.get(name, "")) for name, spec in pack.node_types.items()}
    for name, rel in pack.rels.items():
        own, words, shared = None, Asked(), catalogue.of(name)
        try:  # words alone give a relation no meaning of its own
            words = read_asked(rel.said.get("asked", {}))
            if said := {k: v for k, v in rel.said.items() if k != "asked"}:
                own = _meaning(name, said)
                wrong += [f"relation {name!r}: {what}" for what in _values(own) if not what.startswith("purpose = ''")]
        except (TypeError, ValueError) as exc:
            wrong.append(str(exc))
        rels[name] = replace(rel, own=own, shared=shared, asked=merged(words, *(meant.asked for _, meant in shared)),
                             external_types=_external_types(rel, types, catalogue))
    made = replace(pack, rels=rels, node_types=types)
    for name, rel in rels.items():
        if rel.own is None:
            continue
        for pair, meant in _pairs(made, name)[0].items():
            wrong += [
                f"relation {name!r}, {pair}: {what} = {rel.said[what]!r}, but packs/relations.toml says {getattr(meant, what) or 'none'!r}; "
                "give the relation of this pack another name"
                for what in _FIXED if what in rel.said and rel.said[what] != getattr(meant, what)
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
        if not rel.shared:
            if rel.own is None:
                found.append(f"relation {name!r} is not in packs/relations.toml and says neither its way nor a name for each end")
            continue
        if others and rel.own is None:
            bare = sorted({t for t in (*rel.src, *rel.dst) if t in pack.node_types and not pack.node_types[t].part})
            meant = f"give a role to {', '.join(bare)}" if bare else "use a relation that joins these types"
            found.append(
                f"relation {name!r} is shown by its plain name for {', '.join(others)}: packs/relations.toml means "
                f"{rel.shared[-1][1].means!r} by it, between other roles. If that is meant, {meant}; if not, give the relation another name"
            )
        for other in sorted({m.name for m in fits.values()} - {name}):
            found.append(f"relation {name!r} is retired for {', '.join(p for p, m in fits.items() if m.name == other)}; use {other!r}")
        if not rel.writer and (writers := sorted({m.writer for m in fits.values()} - {""})):
            found.append(f"relation {name!r} may be written by anyone here; in packs/relations.toml it is for {', '.join(writers)}")
    return found
