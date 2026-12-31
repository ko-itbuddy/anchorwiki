"""All steps of one followed value over the rows of a wiki, and how far that could look."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.breaks_uc import marked, of_open_ends, of_sources
from gungye_wiki.application.relations_uc import edge_key, where_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.reach import LIMIT, Link, Thing
from gungye_wiki.domain.relations import IN
from gungye_wiki.domain.value_steps import VALUE_TYPES, Place, ValueTable, value_table
from gungye_wiki.domain.value_use import SAME_VALUE, UNCONFIRMED, VALUE_RELS
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView

_RELS = VALUE_RELS | {SAME_VALUE}


def steps_of_value(
    view: CheckedView, pack: Pack, one: Mapping[str, Any], follow: Collection[str], sources: Sequence[Mapping[str, Any]], vcs: VersionControl | None,
    fs: WorkspaceFS, kb_dir: str, limit: int = LIMIT,
) -> ValueTable | None:
    """`one`: `id` and `type` of a column or a field; None for anything else. `follow`: the columns of `[values] follow` in kb.toml.
    `sources`: the registered ones of this wiki itself. `vcs`: None when no code can be looked at here."""
    if one["type"] not in VALUE_TYPES:
        return None
    says: dict[str, Mapping[str, Any]] = {}  # row -> the values of the relation

    def near(ring: Sequence[str]) -> tuple[list[Thing], list[Link]]:
        nodes, edges = view.full.neighbours(list(ring))
        edges = [e for e in edges if e["rel"] in _RELS]
        says.update((edge_key(e), json.loads(e.get("attrs_json") or "{}")) for e in edges)
        return marked(view, ring, nodes, edges)

    def made_from(link: Link) -> frozenset[str]:
        return _ids(says.get(link.row, {}))

    def cited(rows: Sequence[str]) -> dict[str, list[Place]]:
        return {row: [_place(pack, proof, says[row]) for proof in proofs] for row, proofs in view.full.evidence_of(rows).items()}

    with getattr(view.full, "reading", nullcontext)():
        found = value_table(str(one["id"]), near, made_from, cited, follow, limit)
        code = [raw for raw in sources if pack.adapter_of(str(raw["kind"])) == "code"]
        values = {i: replace(t, role=spec.part if (spec := pack.node_types.get(t.type)) else "") for i, t in found.things.items() if t.type in VALUE_TYPES}
        short = (*found.short, *of_sources(view, pack, code, vcs, fs, kb_dir, tables=True), *of_open_ends(view, pack, {**values, **_tables(view, pack, values)}))
        return replace(found, short=short, sources=len(code))


def _ids(says: Mapping[str, Any]) -> frozenset[str]:
    return frozenset(map(str, json.loads(says.get("from") or "[]")))


def _place(pack: Pack, proof: Mapping[str, Any], says: Mapping[str, Any]) -> Place:
    """A statement says its own word, and what it makes the value from when the others of the function make it from something else."""
    at = json.loads(proof["locator_json"])
    commit = str(json.loads(proof["anchor_json"]).get("commit") or "")
    return Place(where_of(pack, proof), commit, str(at.get("said") or says.get("if_empty") or UNCONFIRMED), _ids(at if "from" in at else says))


def _tables(view: CheckedView, pack: Pack, values: Mapping[str, Thing]) -> dict[str, Thing]:
    """The tables of these columns: what may use a table without anybody knowing may use the column."""
    columns = sorted(one for one, thing in values.items() if thing.type == "column")
    if not columns:
        return {}
    nodes, edges = view.full.neighbours(columns, rel="has", direction=IN)
    owners = {str(e["src"]) for e in edges if e["rel"] == "has" and e["dst"] in values}
    return {i: Thing(i, str(n["type"]), str(n["label"]), spec.part) for n in nodes if (i := str(n["id"])) in owners and (spec := pack.node_types.get(str(n["type"])))}


__all__ = ["steps_of_value"]
