"""Links to items of other knowledge bases: making one, taking one away, and what one says now."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.locking import locks_dumps
from kagkit.application.sources import resolve_source
from kagkit.domain.disclosure import PEER_EVIDENCE, PEER_KIND, PEER_SOURCE, STAND_IN
from kagkit.domain.links import EXTERNAL, RELATIONS, Link, address_of, link_rows, links_of, named_by, quoted, stand_in, state_of
from kagkit.domain.model import PERSON, Anchor, ApplyResult, Change, DriftStatus, Locator, Rows, canonical_json, row_pk_tuple
from kagkit.domain.pack_schema import Pack
from kagkit.domain.peer_items import PeerItem, PeerReading
from kagkit.domain.redaction import mask_tree
from kagkit.domain.refuted import refuted_rows
from kagkit.domain.row_hash import checked_by_person
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, PeerKB, WorkspaceFS

ONLY_THERE = "이 지식 베이스에는 맞는 기록이 없고, 다른 지식 베이스로 이어진 항목만 맞습니다 (nothing of its own, only a link)."
SHOWN = 10  # links in one answer; the others are counted


@dataclass(frozen=True)
class Originals:
    """What it takes to compare the evidence of another KB with its originals on this machine."""

    fs: WorkspaceFS
    pack: Pack
    adapters: Mapping[str, EvidenceAdapter]
    kb_dir: str
    closed: Mapping[str, str] = field(default_factory=dict)  # sources that cannot be read here, and why


OpenOriginals = Callable[[str], Originals | str]  # by the id of the KB; a text says why it cannot be done


def originals_problem(item: PeerItem, reading: PeerReading, opened: Originals | str) -> str:
    """Why the evidence of an item was not found to hold on this machine, "" when all of it does."""
    if isinstance(opened, str):
        return opened
    if not item.evidence:
        return "it has no evidence there"
    for ev in item.evidence:
        name = str(ev["source"])
        raw, spec = reading.sources.get(name), opened.pack.evidence_kinds.get(str(ev["kind"]))
        adapter = opened.adapters.get(spec.adapter) if spec else None
        if raw is None or adapter is None or raw["kind"] == PEER_KIND:  # one step only: a link there is not followed
            return f"nothing here reads its source {quoted(name, 60)}"
        if name in opened.closed:
            return f"its source {quoted(name, 60)} was not checked: {opened.closed[name]}"
        try:
            place, version = (json.loads(str(ev[column])) for column in ("locator_json", "anchor_json"))
            drift = adapter.is_current(resolve_source(raw, opened.kb_dir, opened.fs), Locator(adapter.kind, place), Anchor(adapter.kind, version))
        except Exception as exc:  # noqa: BLE001  # its words may hold a path of this machine
            return f"its source {quoted(name, 60)} could not be read here ({type(exc).__name__})"
        if drift.status not in (DriftStatus.SAME, DriftStatus.MOVED):
            return f"its source {quoted(name, 60)} is {drift.status.value} here"
    return ""


def look(link: Link, reading: PeerReading, opened: OpenOriginals) -> dict[str, Any]:
    """What an answer says of one link. Only with `usable` may the item be used, as a word of that KB."""
    status, why = state_of(link, reading)
    item = reading.items.get(link.item) if status in (DriftStatus.SAME.value, DriftStatus.CHANGED.value) else None
    out: dict[str, Any] = {
        "node": link.node, "rel": link.rel, "kb": link.kb, "item": link.item, "type": quoted(item.type, 60) if item else link.item_type,
        "name": (quoted(item.label) if item else "") or link.name, "name_when_linked": link.name,
        "url": address_of(item, reading.items.values()) if item else link.url,
        "status": status, "detail": why, "usable": False, "confidence": link.confidence,
        "as_of": link.newest,
    }
    if item:
        out |= {"says": quoted(item.summary), "claimed": item.claimed, "claim_doubt": item.doubt}
    if status == DriftStatus.SAME.value and item:
        out["detail"] = originals_problem(item, reading, opened(link.kb_id))
        out["usable"] = not out["detail"]
    return out


def links_for(
    words: Collection[str], links: list[Link], listed: Collection[str], peers: PeerKB | None, opened: OpenOriginals | None,
    by_person: Collection[str] = (),
) -> tuple[list[dict[str, Any]], int]:
    """The links an answer shows, and how many more there are: those of the rows in it, then those the question names."""
    if not links or peers is None:
        return [], 0
    chosen = {link.row_key: link for node in listed for link in links if link.node == node}
    for link in named_by(words, links, all_of_them=bool(listed)):
        chosen.setdefault(link.row_key, link)
    known: dict[str, Originals | str] = {}

    def once(kb_id: str) -> Originals | str:
        if kb_id not in known:
            known[kb_id] = opened(kb_id) if opened else "nothing here opens its sources"
        return known[kb_id]

    shown = [
        mask_tree(look(link, peers.read(link.kb_id), once)) | ({"confirmed_by": PERSON if link.row_key in by_person else "model"} if link.confidence == "confirmed" else {})
        for link in list(chosen.values())[:SHOWN]
    ]
    return shown, len(chosen) - len(shown)


def all_states(rows: Rows, peers: PeerKB) -> list[tuple[Link, str, str]]:
    return [(link, *state_of(link, peers.read(link.kb_id))) for link in links_of(rows, refuted_rows(rows))]


@locks_dumps
def add_link(
    codec: DumpCodec, dump_dir: str, pack: Pack, reading: PeerReading, *, node: str, item_id: str, rel: str, itself: str = "",
) -> ApplyResult:
    """Store a link, or bring an existing one up to what the item says now."""
    if "row_time" not in codec.tables:
        return ApplyResult(ok=False, error="this KB has an older format that cannot hold links; run: uv run scripts/migrate.py --times --apply")
    if rel not in RELATIONS:
        return ApplyResult(ok=False, error=f"the relation must be one of {', '.join(RELATIONS)}")
    if reading.peer.problem:
        return ApplyResult(ok=False, error=f"{reading.peer.name} was not read: {reading.peer.problem}")
    if reading.peer.id == itself:
        return ApplyResult(ok=False, error=f"{reading.peer.name} is this KB itself")
    if (item := reading.items.get(item_id)) is None:
        return ApplyResult(ok=False, error=f"{reading.peer.name} has no item {item_id!r}; look for it with: uv run scripts/link.py find {reading.peer.name} <words>")
    if item.refuted:
        return ApplyResult(ok=False, error=f"{item_id!r} was refuted in {reading.peer.name}")
    rows = codec.read(dump_dir)
    mine = rows.get("node", (node,))
    if mine is None or node.startswith(STAND_IN) or mine["type"] == EXTERNAL:
        return ApplyResult(ok=False, error=f"this KB has no row {node!r}")
    made = link_rows(node, rel, reading, item)
    old = rows.get("edge", row_pk_tuple("edge", made["edge"][0]))
    if old is not None:  # who claimed it and the reviews stay; a new content of the item ends them by its hash
        made["edge"][0]["origin"] = old["origin"]
        cited = rows.get("evidence", row_pk_tuple("evidence", made["evidence"][1]))
        if cited and json.loads(cited["anchor_json"]).get("sha256") == item.sha256:
            return ApplyResult(ok=True, applied=0)
    # The row of the other KB may hold more than is said here, such as where it can be cloned from: that stays.
    if known := rows.get("source", row_pk_tuple("source", made["source"][0])):
        given = made["source"][0]
        given["settings_json"] = canonical_json({**json.loads(known["settings_json"]), **json.loads(given["settings_json"])})
    changes = [Change("upsert", table, row) for table, found in made.items() for row in found]
    updated, result = apply_gateway_changes(rows, changes, pack, by_tool=True)
    if not result.ok:
        return result
    by_hand = {(table, row_pk_tuple(table, row)) for table, found in made.items() for row in found}
    if refused := codec.write(dump_dir, updated, by_hand):
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused))
    return result


@locks_dumps
def remove_link(codec: DumpCodec, dump_dir: str, pack: Pack, *, node: str, kb: str, item_id: str) -> ApplyResult:
    """Take the links between two items away, with the stand-in and the other KB when nothing else needs them."""
    rows = codec.read(dump_dir)
    there = stand_in(kb, item_id)
    gone = [e for e in rows.table("edge") if e["src"] == node and e["dst"] == there]
    if not gone:
        return ApplyResult(ok=False, error=f"no link from {node!r} to {item_id!r} of {kb}")
    keys = {f"edge:{e['src']}|{e['rel']}|{e['dst']}" for e in gone}
    rows.set_table("edge", [e for e in rows.table("edge") if e not in gone])
    if not any(there in (e["src"], e["dst"]) for e in rows.table("edge")):
        keys.add(f"node:{there}")
        rows.set_table("node", [n for n in rows.table("node") if n["id"] != there])
    for table in ("evidence", "review"):
        rows.set_table(table, [r for r in rows.table(table) if r["row_key"] not in keys])
    source = PEER_SOURCE + kb
    if not any(e["source"] == source for e in rows.table("evidence")):
        rows.set_table("source", [s for s in rows.table("source") if s["name"] != source or s["kind"] != PEER_KIND])
    if refused := codec.write(dump_dir, rows):
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused))
    return ApplyResult(ok=True, applied=len(gone))


def find_items(reading: PeerReading, words: Iterable[str], limit: int = 20) -> tuple[list[PeerItem], int]:
    """Items that hold the most of these words, by name first."""
    asked = [w.lower() for w in words]
    scored = []
    for item in reading.items.values():
        name, rest = f"{item.label} {item.id}".lower(), item.summary.lower()
        held = sum(2 if w in name else 1 if w in rest else 0 for w in asked)
        if held or not asked:
            scored.append((-held, item.id, item))
    scored.sort(key=lambda s: s[:2])
    return [item for _, _, item in scored[:limit]], len(scored)


def view_links(stored: Rows) -> tuple[list[Link], frozenset[str]]:
    """The links that review did not refute, and which of them a person passed."""
    links = links_of(stored, refuted_rows(stored)) if any(s["kind"] == PEER_KIND for s in stored.table("source")) else []
    return links, checked_by_person(stored) & {link.row_key for link in links} if links else frozenset()
