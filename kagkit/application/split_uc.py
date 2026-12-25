"""A part of a wiki as a new one. `chosen_from` reads the wiki and gives what a person is to read; `rows_into` knows only what they approved."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from kagkit.application.cite_uc import evidence_at
from kagkit.application.gateway import Batch
from kagkit.domain.chosen_items import FILE, FIXED, Chosen, Item, Relation, language_of, numbered_anew, relation_heading, section_of, visible
from kagkit.domain.disclosure import RESERVED
from kagkit.domain.model import Rows, canonical_json
from kagkit.domain.pack_schema import AMENDS, REPLACES, NodeTypeSpec, Pack
from kagkit.domain.personal_data import find_personal
from kagkit.domain.redaction import mask_values
from kagkit.domain.writer_rules import attrs_of
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, WorkspaceFS
from kagkit.ports.rows import Change as Unit

SOURCE, FOLDER = "chosen-items", "documents"  # the approved file is the one source of the new wiki
_DOCUMENT = "doc_id"  # required by a type, it is the document that the row is cited from: the approved file


@dataclass
class Picked:
    """What a person is to read, and what of the choice cannot go, each with the reason."""

    chosen: Chosen
    was: dict[str, str]  # new id -> the row it is made of; for the screen of this person alone
    changed_in_part: int = 0  # items that go without the one that changes a part of them
    stays: Counter[str] = field(default_factory=Counter)  # reason -> items
    without: Counter[tuple[str, str]] = field(default_factory=Counter)  # (type, attribute that is left out) -> items
    relations_stay: Counter[str] = field(default_factory=Counter)  # reason -> relations


def document_kind(pack: Pack) -> str:
    """The kind of source that the approved file is registered as; "" when the pack has none that is cited by its headings."""
    kinds = sorted(key for key, spec in pack.evidence_kinds.items() if spec.adapter == "doc" and not key.startswith(RESERVED))
    return "doc" if "doc" in kinds else next(iter(kinds), "")


def _type_stays(pack: Pack, name: str) -> str:
    """Why no item of this type goes into another wiki, or ""."""
    spec, kind = pack.node_types.get(name), pack.evidence_kinds.get(document_kind(pack))
    if name.startswith(RESERVED):
        return f"{name} belongs to a link with another wiki"
    if spec is None or spec.writer:
        return f"{name} is written by tools alone, which read it from a source: register the source in the new wiki"
    if kind is None or kind.node_types and not {"*", name} & set(kind.node_types):
        return f"{name} cannot be cited from a document in this pack"
    return ""


def of_the_place(pack: Pack, spec: NodeTypeSpec) -> set[str]:
    """The fields of a type that say where its original lies, which a program fills: they go over in no way."""
    parts = {_DOCUMENT, *(part for kind in pack.evidence_kinds.values() for part in kind.locator_schema)}
    return (parts & set(spec.fields)) - (set(spec.readable) - {_DOCUMENT})


def _attributes(spec: NodeTypeSpec, attrs: Mapping[str, Any], also: Collection[str]) -> tuple[dict[str, str], list[str]]:
    """(name -> text of what goes, names of what does not)."""
    goes, stays = {}, []
    for name, value in attrs.items():
        if name in spec.fields and name not in FIXED and (name in spec.readable or name in also):
            if text := visible(str(value).lower() if isinstance(value, bool) else str(value)):
                goes[name] = text
        elif value not in (None, "") and name != _DOCUMENT:
            stays.append(name)
    return goes, stays


def _missing(spec: NodeTypeSpec, attrs: Collection[str]) -> list[str]:
    return [name for name, one in spec.fields.items() if one.required and name not in attrs and name != _DOCUMENT]


def _may_not_be_told(texts: Iterable[str], own: tuple[tuple[str, str], ...] = ()) -> str:
    for text in texts:
        if mask_values(text) != text:
            return "it holds what looks like a password or a key"
        if find_personal(text, own):
            return "it holds personal data"
    return ""


def without_the_newer(chosen: Chosen, pack: Pack, role: str) -> list[Item]:
    """The items of the file that another one replaces or changes in part (`role`), by a relation that still stands there without that one."""
    there = {item.id for item in chosen.items}
    left = {one.dst for one in chosen.relations if one.src not in there and (rel := pack.rels.get(one.rel)) and rel.role == role}
    return [item for item in chosen.items if item.id in left]


def _pairs(rows: Rows, pack: Pack, role: str) -> list[tuple[str, str]]:
    rels = {key for key, spec in pack.rels.items() if spec.role == role}
    return [(str(e["src"]), str(e["dst"])) for e in rows.table("edge") if e["rel"] in rels]


def _replaced_alone(rows: Rows, pack: Pack, ids: Collection[str]) -> set[str]:
    """The decisions among these whose newer one is not: alone they would look as if they still held."""
    newer = _pairs(rows, pack, REPLACES)
    alone: set[str] = set()
    while more := {old for new, old in newer if old in ids and old not in alone and (new not in ids or new in alone)}:
        alone |= more
    return alone


def chosen_from(
    rows: Rows, pack: Pack, ids: Collection[str], packs: tuple[str, ...], *, also: Collection[str] = (), own: tuple[tuple[str, str], ...] = (),
) -> Picked:
    """`ids` are the rows asked for, `also` the attributes that the person names, `own` the patterns of personal data in kb.toml."""
    picked = Picked(Chosen("en", packs, ()), {})
    items: list[Item] = []
    left: dict[str, list[str]] = {}
    for node in rows.table("node"):
        if (old := str(node["id"])) not in ids:
            continue
        kind, spec = str(node["type"]), pack.node_types.get(str(node["type"]))
        if (why := _type_stays(pack, kind)) or spec is None:
            picked.stays[why] += 1
            continue
        place = of_the_place(pack, spec)
        attrs, left[old] = _attributes(spec, attrs_of(node), set(also) - place)
        item = Item(old, kind, visible(str(node["label"])), visible(str(node["summary"] or "")), attrs)
        if at := sorted({*_missing(spec, ())} & place):
            why = f"{kind} is known by the place of its original ({', '.join(at)}), which goes over in no way"
        elif missing := _missing(spec, attrs):
            why = f"{kind} needs {', '.join(missing)}, which may tell of the original: name each with --attribute to take it over"
        elif not item.label:
            why = "it has no name"
        else:
            why = _may_not_be_told(item.texts(), own)
        if why:
            picked.stays[why] += 1
            continue
        items.append(item)
    if alone := _replaced_alone(rows, pack, {item.id for item in items}):
        picked.stays["it was replaced by a decision that does not go, and alone it would look valid"] += len(alone)
        items = [item for item in items if item.id not in alone]
    picked.without.update((item.type, name) for item in items for name in left[item.id])
    there = {item.id: item.type for item in items}
    picked.changed_in_part = len({old for new, old in _pairs(rows, pack, AMENDS) if old in there and new not in there})
    relations = []
    for edge in rows.table("edge"):
        src, rel, dst = str(edge["src"]), str(edge["rel"]), str(edge["dst"])
        if src not in there or dst not in there:
            if src in ids or dst in ids:
                picked.relations_stay["the other end is not among the items"] += 1
        elif (known := pack.rels.get(rel)) is None or known.writer or rel.startswith(RESERVED):
            picked.relations_stay[f"{rel} is drawn by tools alone"] += 1
        else:
            relations.append(Relation(src, rel, dst))
    # By label, so that the order of the old ids is not told either.
    items.sort(key=lambda item: (item.type, item.label, item.summary, item.id))
    before = [item.id for item in items]
    picked.chosen, _ = numbered_anew(Chosen(language_of(t for item in items for t in item.texts()), packs, tuple(items), tuple(relations)))
    picked.was = dict(zip((item.id for item in picked.chosen.items), before, strict=True))
    return picked


def problems_in(chosen: Chosen, pack: Pack, own: tuple[tuple[str, str], ...] = ()) -> list[str]:
    """What a person has to repair in the file before it can become a wiki. `own` as in `chosen_from`."""
    problems = [f"{item.id} ({item.label}): the item that replaces it was taken out, or its heading was changed, and alone it would look valid; take it out too, or "
                "bring the other one back" for item in without_the_newer(chosen, pack, REPLACES)]
    for item in chosen.items:
        spec = pack.node_types.get(item.type)
        if (why := _type_stays(pack, item.type)) or spec is None:
            problems.append(f"{item.id}: {why}")
            continue
        place = of_the_place(pack, spec)
        problems += [f"{item.id}: {item.type} has no attribute {name!r}" for name in item.attrs if name not in spec.fields]
        problems += [f"{item.id}: the attribute {name!r} says where an original lies and goes over in no way" for name in item.attrs if name in place]
        problems += [f"{item.id}: {item.type} needs a line '- {name}:'" for name in _missing(spec, item.attrs)]
        if why := _may_not_be_told(item.texts(), own):
            problems.append(f"{item.id}: {why}")
    return problems


def as_in(rows: Rows, chosen: Chosen) -> int:
    """How many items of the file have the label and the summary of a row of this wiki. It decides nothing about what is written."""
    known = {(visible(str(n["label"])), visible(str(n["summary"] or ""))) for n in rows.table("node")}
    return sum((item.label, item.summary) in known for item in chosen.items)


def _typed(kind: str, text: str, where: str) -> Any:
    try:
        if kind == "bool":
            return {"true": True, "false": False}[text]
        if kind == "date":
            return date.fromisoformat(text).isoformat()
        return {"int": int, "float": float}.get(kind, str)(text)
    except (KeyError, ValueError):
        raise ValueError(f"{where}: {text!r} is no {kind}") from None


def rows_into(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter],
    chosen: Chosen,
) -> None:
    """The items of the approved file, which lies in the folder of the new wiki, as its rows. ValueError: nothing was written."""
    with codec.change(dump_dir) as unit:
        batch = Batch(codec, unit)

        def put(where: str, table: str, row: dict[str, Any], heading: str = "") -> None:
            cited = _cited(unit, section_of(chosen, heading), pack, fs, kb_dir, adapters) if heading else None
            if not (done := batch.add(pack, check_rows, table, row, cited)).ok:
                raise ValueError(f"{where}: {done.error}")

        put("the file", "source", {"name": SOURCE, "kind": document_kind(pack), "location": FOLDER, "main_branch": None, "settings_json": "{}"})
        by_hand = {"origin": "agent", "confidence": "heuristic"}
        for item in chosen.items:
            fields = pack.node_types[item.type].fields
            attrs = {name: _typed(fields[name].field_type, text, f"{item.id}, {name}") for name, text in item.attrs.items()}
            if _DOCUMENT in fields and fields[_DOCUMENT].required:
                attrs[_DOCUMENT] = FILE
            put(item.id, "node", {
                "id": item.id, "type": item.type, "label": item.label, "summary": item.summary, "attrs_json": canonical_json(attrs), **by_hand}, item.id)
        for number, one in enumerate(chosen.relations, 1):
            put(relation_heading(number), "edge", {"src": one.src, "rel": one.rel, "dst": one.dst, **by_hand}, relation_heading(number))
        if refused := batch.keep():
            raise ValueError("; ".join(entry.format() for entry in refused))


def _cited(
    unit: Unit, section: str, pack: Pack, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter]
) -> list[dict[str, Any]]:
    place = {"source": SOURCE, "locator_json": {"doc_id": FILE, "section": section, "paragraph": 1}}
    return evidence_at([canonical_json(place)], unit.everything(), pack, fs, kb_dir, adapters)


def picked_ids(search: Callable[[str], tuple[Collection[str], str]]) -> list[str]:
    """All rows of a search that gives (the ids of one page, what the next page begins behind)."""
    found: dict[str, None] = {}
    after = ""
    while True:
        ids, following = search(after)
        found |= dict.fromkeys(ids)
        if not following or following == after:
            return list(found)
        after = following
