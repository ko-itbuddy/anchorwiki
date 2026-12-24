"""The links of the tickets that were just read, as relations. Each cites the line of every snapshot that says it.

A ticket that is linked to and was never read stands under its key, so that it is named and not left out. Of the
snapshots that are read again, what they no longer say goes; what a person wrote or somebody reviewed stays.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from kagkit.domain.design_unit import sanitize_unit_slug
from kagkit.domain.model import Anchor, Locator, canonical_json
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.ticket_links import TicketLink

NOT_READ = "아직 가져오지 않음"
_TICKET = "ticket"


@dataclass(frozen=True)
class Said:
    """One snapshot of a ticket and its links, each with the line it stands on."""

    node: str
    key: str
    source: str
    kind: str
    locator: Locator
    anchor: Anchor
    links: tuple[tuple[int, TicketLink], ...]


def _attrs(node: dict[str, Any]) -> dict[str, Any]:
    return json.loads(node["attrs_json"] or "{}")


def _of_a_link(item: dict[str, Any]) -> tuple[str, str] | None:
    """(source, file) of the snapshot whose link line a piece of evidence cites."""
    where = json.loads(item["locator_json"])
    return (str(item["source"]), str(where.get("file"))) if where.get("link") else None


def link_tickets(working: Any, pack: Pack, said: Sequence[Said]) -> tuple[int, int]:
    """(relations that are said now, tickets that only a link names and that were not there before)."""
    read_again = {(s.source, str(s.locator.data.get("file"))) for s in said}
    reviewed = {str(review["row_key"]) for review in working.table("review")}
    tickets = {n["id"]: n for n in working.table("node") if n["type"] == _TICKET}
    by_key: dict[str, str] = {}
    for nid, node in tickets.items():
        if (attrs := _attrs(node)).get("ticket_key") and attrs.get("unit_id"):
            by_key.setdefault(str(attrs["ticket_key"]).upper(), nid)
    by_key.update({s.key: s.node for s in said})

    old = [e for e in working.table("evidence") if e["row_key"] not in reviewed and _of_a_link(e) in read_again]
    if old:
        dropped = {(e["row_key"], e["seq"]) for e in old}
        working.set_table("evidence", [e for e in working.table("evidence") if (e["row_key"], e["seq"]) not in dropped])
    seqs: dict[str, int] = {}
    for item in working.table("evidence"):
        seqs[item["row_key"]] = max(seqs.get(item["row_key"], 0), int(item["seq"]))

    def cite(row_key: str, saying: Said, line: int, sentence: str = "") -> None:
        if row_key in reviewed:
            return
        seqs[row_key] = seqs.get(row_key, 0) + 1
        data = {**saying.locator.data, "link": True, "line": line, **({"said": sentence} if sentence else {})}
        working.upsert("evidence", {
            "row_key": row_key, "seq": seqs[row_key], "kind": saying.kind, "source": saying.source,
            "locator_json": Locator(kind=saying.locator.kind, data=data).to_json(), "anchor_json": saying.anchor.to_json()})

    now: set[str] = set()
    named: set[str] = set()
    for saying in sorted(said, key=lambda s: (s.source, str(s.locator.data.get("file")))):
        base = str(saying.locator.data.get("origin_url") or "").rsplit("/", 1)[0]
        for line, link in saying.links:
            spec = pack.rels.get(link.rel)
            if spec is None or not spec.allows(_TICKET, _TICKET):
                continue
            other = by_key.get(link.other)
            if other is None:
                other = by_key[link.other] = f"{_TICKET}.{sanitize_unit_slug(f'jira-{link.other.lower()}')}"
            if other == saying.node:
                continue
            if working.get("node", (other,)) is None:
                url = f"{base}/{link.other}" if base else ""
                working.upsert("node", {
                    "id": other, "type": _TICKET, "label": f"[{link.other}] {NOT_READ}", "summary": NOT_READ,
                    "attrs_json": canonical_json({"unit_id": "", "ticket_key": link.other, "origin_url": url}),
                    "origin": "extract", "confidence": "heuristic"})
                named.add(other)
            src, dst = (saying.node, other) if link.outward else (other, saying.node)
            if link.rel == "relates_to":
                src, dst = sorted((src, dst))  # it reads the same both ways: one row, whichever end says it
            row = {"src": src, "rel": link.rel, "dst": dst}
            stored = working.get("edge", (src, link.rel, dst))
            if stored is not None and stored["origin"] != "extract":
                continue
            working.upsert("edge", {**row, "origin": "extract", "confidence": stored["confidence"] if stored else "heuristic"})
            key = row_key_for_row("edge", row)
            now.add(key)
            cite(key, saying, line, link.said(saying.key))

    _drop_unsaid(working, {e["row_key"] for e in old} - now, saying_of={s.node: s for s in said}, cite=cite)
    return len(now), len(named)


def _drop_unsaid(working: Any, lost: set[str], *, saying_of: dict[str, Said], cite: Any) -> None:
    """A relation that no snapshot says any more goes, and with it a ticket that nothing but such a relation named."""
    cited = {e["row_key"] for e in working.table("evidence")}
    gone = {key for key in lost if key.startswith("edge:") and key not in cited}
    edges = working.table("edge")
    kept = [e for e in edges if row_key_for_row("edge", e) not in gone or e["origin"] != "extract" or e["confidence"] != "heuristic"]
    if len(kept) != len(edges):
        working.set_table("edge", kept)
    linked = {e[end] for e in kept for end in ("src", "dst")}
    nodes = working.table("node")
    unused = {
        n["id"] for n in nodes
        if n["type"] == _TICKET and n["origin"] == "extract" and n["id"] not in linked and not _attrs(n).get("unit_id")
    }
    if unused:
        working.set_table("node", [n for n in nodes if n["id"] not in unused])
        working.set_table("evidence", [e for e in working.table("evidence") if e["row_key"].removeprefix("node:") not in unused])
    # a name that stays and has lost its line takes the line of a relation that still names it
    for node in working.table("node"):
        nid = node["id"]
        key = row_key_for_row("node", node)
        if node["type"] != _TICKET or node["origin"] != "extract" or _attrs(node).get("unit_id"):
            continue
        if any(e["row_key"] == key for e in working.table("evidence")):
            continue
        for edge in kept:
            if nid in (edge["src"], edge["dst"]):
                under = row_key_for_row("edge", edge)
                item = next((e for e in working.table("evidence") if e["row_key"] == under), None)
                if item:
                    working.upsert("evidence", {**item, "row_key": key, "seq": 1})
                    break
