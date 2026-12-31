"""What a pack that a user keeps would have to take over from the pack of the program, as lines to copy."""

from __future__ import annotations

import json

from gungye_wiki.domain.disclosure import RESERVED
from gungye_wiki.domain.pack_schema import EvidenceKindSpec, FieldSpec, NodeTypeSpec, Pack, RelSpec

CODE = "code"


def _code_kinds(pack: Pack) -> list[EvidenceKindSpec]:
    return [kind for kind in pack.evidence_kinds.values() if kind.adapter == CODE]


def _text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)  # for texts and lists of texts the same as TOML


def _field(spec: FieldSpec) -> str:
    return f"{spec.name} = {_text(spec.field_type + ('' if spec.required else '?'))}"


def _type_lines(spec: NodeTypeSpec) -> list[str]:
    fields = [f"fields = {{ {', '.join(map(_field, spec.fields.values()))} }}"] if spec.fields else []
    category = [f"category = {_text(spec.category)}"] if spec.category else []
    return [f"[types.{spec.key}]", f"label_ko = {_text(spec.label_ko)}", *category, *fields, f"writer = {_text(spec.writer)}"]


def _relation_lines(spec: RelSpec, types: set[str]) -> list[str]:
    ends = [f"{end} = {_text([t for t in getattr(spec, end) if t in types])}" for end in ("src", "dst")]
    fields = [f"fields = {{ {', '.join(map(_field, spec.fields.values()))} }}"] if spec.fields else []
    return [f"[rels.{spec.key}]", f"label_ko = {_text(spec.label_ko)}", *ends, *fields, f"writer = {_text(spec.writer)}"]


def lines_to_take_over(pack: Pack, shipped: Pack) -> list[str]:
    """The types and relations that only tools write and that `pack` lacks; nothing for a pack that does not know code."""
    if not (kinds := _code_kinds(pack)):
        return []
    types = [t for key, t in shipped.node_types.items() if t.writer and key not in pack.node_types and not key.startswith(RESERVED)]
    known = {*pack.node_types, *(t.key for t in types)}
    rels = [
        r for key, r in shipped.rels.items()
        if r.writer and key not in pack.rels and not key.startswith(RESERVED) and known & set(r.src) and known & set(r.dst)
    ]
    reasons = {key: closer for key, closer in shipped.gap_reasons.items() if key not in pack.gap_reasons}
    if not (types or rels or reasons):
        return []
    names = [*(f"type {t.key}" for t in types), *(f"relation {r.key}" for r in rels), *(f"gap reason {key}" for key in reasons)]
    name = next(p.name for p in (pack.parts or (pack,)) if _code_kinds(p))
    said = [
        f"note: the pack {name!r} of this wiki lacks what this version can draw: {', '.join(names)}",
        "  the wiki works without them, and what needs them is left out or not drawn. To have them:",
    ]
    if types or rels:
        said.append("  add to types.toml:")
        for block in (*map(_type_lines, types), *(_relation_lines(r, known) for r in rels)):
            said += [f"    {line}" for line in block]
    if reasons:
        said.append("  add to types.toml under [gap_reasons]:" if pack.gap_reasons else "  add to types.toml:")
        said += [] if pack.gap_reasons else ["    [gap_reasons]"]
        said += [f"    {key} = {_text(closer)}" for key, closer in reasons.items()]
    cited = {t for kind in _code_kinds(shipped) for t in kind.node_types} & {t.key for t in types}
    for kind in kinds:
        if kind.node_types and "*" not in kind.node_types and (more := sorted(cited - set(kind.node_types))):
            said.append(f"  add to node_types of [kinds.{kind.key}] in evidence.toml: {', '.join(map(_text, more))}")
    return said
