"""Join a stored screen to the stored components that it shows, as the answer of Figma names them."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.drawn_screens import stored_views
from gungye_wiki.domain.model import TOOL_CHECKED, Rows
from gungye_wiki.domain.node_id import evidence_by_key
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import row_key_for_row

SHOWS = "uses_component"


@dataclass(frozen=True)
class Shown:
    file_key: str
    parts: tuple[tuple[str, str], ...]  # node of a component, and of the set it belongs to or ""


@dataclass(frozen=True)
class Linked:
    linked: int = 0
    not_stored: tuple[tuple[str, str], ...] = ()  # (screen, "<file>/<node>"): the set where there is one


def _texts(proof: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(str(item["source"]), json.loads(item["anchor_json"]).get("sha256", "")) for item in proof]


def link_parts(rows: Rows, pack: Pack, screens: Mapping[str, Shown]) -> Linked:
    """`screens`: every design that was read now, by node id. Relations of the others are left alone,
    and so is each one that a person or a model wrote."""
    if SHOWS not in pack.rels or not screens:
        return Linked()
    views, proof = stored_views(rows, pack), evidence_by_key(rows)
    wanted: set[tuple[str, str]] = set()
    away: dict[tuple[str, str], None] = {}
    for screen, shown in screens.items():
        for part, group in shown.parts:
            there = [node for at in (part, group) if at for node in views.get((shown.file_key, at), []) if node != screen]
            wanted |= {(screen, node) for node in there}
            if not there:
                away[(screen, f"{shown.file_key}/{group or part}")] = None
    kinds = {node["id"]: node["type"] for node in rows.table("node")}
    wanted = {(a, b) for a, b in wanted if pack.rels[SHOWS].allows(kinds[a], kinds[b])}
    edges, reviewed = rows.by_key("edge"), {str(r["row_key"]) for r in rows.table("review")}
    given_up: set[str] = set()  # row keys whose proof goes
    for pk, row in list(edges.items()):
        # An unconfirmed one comes from `parent_unit_id` or was lowered here before.
        if row["rel"] != SHOWS or row["origin"] != "extract" or row["confidence"] == "heuristic":
            continue
        if row["src"] in screens and (row["src"], row["dst"]) not in wanted:
            key = row_key_for_row("edge", row)
            if key in reviewed:
                edges[pk] = {**row, "confidence": "heuristic"}
            else:
                del edges[pk]
                given_up.add(key)
    written: list[dict[str, Any]] = []
    for screen, part in sorted(wanted):
        stored = edges.get((screen, SHOWS, part))
        if stored is not None and stored["origin"] != "extract":
            continue
        row = {"src": screen, "rel": SHOWS, "dst": part, "origin": "extract", "confidence": TOOL_CHECKED}
        key = row_key_for_row("edge", row)
        both = [{**proof[f"node:{end}"][0], "row_key": key, "seq": n} for n, end in enumerate((screen, part), 1)]
        if stored is not None and stored["confidence"] == "confirmed" and _texts(proof.get(key, [])) == _texts(both):
            continue  # the review speaks of the row with exactly this proof
        edges[screen, SHOWS, part] = row
        given_up.add(key)
        written += both
    rows.set_table("edge", list(edges.values()))
    rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] not in given_up] + written)
    return Linked(len(wanted), tuple(away))
