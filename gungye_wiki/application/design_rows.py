"""Draw screens, components, pages and tickets with their keywords from the unit files of a source (no writing to disk)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from gungye_wiki.application.drawing import SUMMARY, Cited, Drawing, first_line
from gungye_wiki.application.shown_parts import Shown
from gungye_wiki.application.unit_links_uc import Said
from gungye_wiki.domain.chunking import chunk_design_units
from gungye_wiki.domain.design_unit import DesignUnitSpec, parse_unit_markdown, sanitize_unit_slug
from gungye_wiki.domain.model import Locator, Rows, Source, canonical_json
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.unit_links import links_by_line
from gungye_wiki.domain.unit_rows import fields_of_unit, keyword_key, relation_below, type_of_unit
from gungye_wiki.ports.protocols import EvidenceAdapter, VersionControl


@dataclass
class UnitsRead:
    """The units of all sources: a link or a shown component may lead to another source."""

    several: bool  # more than one source has units, so two may use one id
    ids: set[str] = field(default_factory=set)
    said: list[Said] = field(default_factory=list)
    shown: dict[str, Shown] = field(default_factory=dict)

    def new_id(self, kind: str, unit_id: str, source: str) -> str:
        slug = sanitize_unit_slug(unit_id)
        row_id = f"{kind}.{slug}"
        if self.several and row_id in self.ids:
            row_id = f"{kind}.{sanitize_unit_slug(source)}.{slug}"
        self.ids.add(row_id)
        return row_id


def draw_units(drawing: Drawing, pack: Pack, src: Source, vcs: VersionControl, adapter: EvidenceAdapter, units: UnitsRead) -> None:
    row_ids: dict[str, str] = {}  # unit_id -> id of its row
    below: list[tuple[str, str, str, Cited]] = []  # unit_id of the parent; id and type of the row below it
    concepts = _concept_names(drawing.rows)
    named: dict[tuple[str, str], set[str]] = {}  # (unit's row, its file) -> the concepts it names now
    for file in one_by_one(vcs.list_files(src), src.name):
        if not file.endswith(".unit.md") or (text := drawing.text_of(vcs, src, file)) is None:
            continue
        if not (cut := chunk_design_units(src.name, file, text)):
            continue
        spec = parse_unit_markdown(text, fallback_unit_id=file.rsplit("/", 1)[-1].split(".", 1)[0])
        kind = type_of_unit(spec.unit_kind, pack.node_types)
        if kind is None or not drawing.has_text(cut[:1], src.name, file):
            continue
        row_id = units.new_id(kind, spec.unit_id, src.name)
        drawing.files += 1
        locator = Locator(kind="design", data=dict(cut[0].locator))
        cited = Cited(src, locator, adapter.anchor(src, locator))
        drawing.node(
            {"id": row_id, "type": kind, "label": spec.title, "summary": first_line(spec.body.splitlines(), spec.title)[:SUMMARY],
             "attrs_json": canonical_json(fields_of_unit(spec, pack.node_types[kind].fields))}, cited)
        drawing.link(cut[0].chunk_id, row_id)
        row_ids[spec.unit_id] = row_id
        units.shown[row_id] = Shown(spec.file_key, spec.parts)
        units.said.append(Said(
            row_id, spec.ticket_key.upper(), spec.space_key, src.name, src.kind, locator, cited.anchor, links_by_line(text)))
        place = f"{src.name}:{file}"
        named.setdefault((row_id, place), set()).update(_name_concepts(drawing.rows, concepts, row_id, spec, place))
        if parent := spec.parent_unit_id.strip():
            below.append((parent, row_id, kind, cited))
    _drop_unsaid(drawing.rows, named)
    _draw_parents(drawing, pack, row_ids, below)


def _draw_parents(drawing: Drawing, pack: Pack, row_ids: Mapping[str, str], below: list[tuple[str, str, str, Cited]]) -> None:
    for parent, row_id, kind, cited in below:
        above = row_ids.get(parent)
        if not above or above == row_id or (row := drawing.rows.get("node", (above,))) is None:
            continue
        if relation := relation_below(str(row["type"]), kind, pack.rels):
            drawing.edge(above, relation, row_id, cited)


def _name_concepts(rows: Rows, concepts: dict[str, set[str]], row_id: str, spec: DesignUnitSpec, place: str) -> set[str]:
    """Join the unit to a concept for each of its keywords. Returns their keys; `concepts` gets those that are new."""
    keys = set()
    for keyword in spec.keywords:
        term = keyword.lower()
        if known := concepts.get(term):
            key = min(known)  # the first by key, as the table holds them
        else:
            key = keyword_key(keyword)
            if replaced := rows.get("concept", (key,)):  # two spellings, one short name
                concepts[str(replaced["phrase"]).lower()].discard(key)
            for name in (key, term):
                concepts.setdefault(name, set()).add(key)
            rows.upsert("concept", {"key": key, "phrase": keyword, "confidence": "heuristic"})
        stored = rows.get("term", (term, key)) or {"origin": "extract", "confidence": "heuristic"}
        rows.upsert("term", {"term": term, "concept": key, "origin": stored["origin"], "evidence": place, "confidence": stored["confidence"]})
        link = rows.get("node_concept", (row_id, key)) or {"confidence": "heuristic"}
        rows.upsert("node_concept", {"node_id": row_id, "concept": key, "evidence": place, "confidence": link["confidence"]})
        keys.add(key)
    return keys


def _drop_unsaid(rows: Rows, named: Mapping[tuple[str, str], set[str]]) -> None:
    """Take away the links that a unit file wrote and no longer names. What somebody confirmed or reviewed stays."""
    reviewed = {str(review["row_key"]) for review in rows.table("review")}
    links = rows.table("node_concept")
    kept = [
        link for link in links
        if (now := named.get((link["node_id"], link["evidence"]))) is None
        or link["concept"] in now
        or link["confidence"] != "heuristic"
        or row_key_for_row("node_concept", link) in reviewed
    ]
    if len(kept) != len(links):
        rows.set_table("node_concept", kept)


def _concept_names(rows: Rows) -> dict[str, set[str]]:
    """Key or lower-case phrase -> the keys of the concepts that answer to it."""
    names: dict[str, set[str]] = {}
    for concept in rows.table("concept"):
        for name in (str(concept["key"]), str(concept["phrase"]).lower()):
            names.setdefault(name, set()).add(str(concept["key"]))
    return names
