"""Links to items of other knowledge bases: making one, taking one away, and what one says now."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.removal_uc import Removal, delete_rows
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.disclosure import PEER_ITEM, PEER_KIND, PEER_SOURCE, STAND_IN, claims
from gungye_wiki.domain.links import RELATIONS, Link, address_of, called, link_rows, links_of, named_by, quoted, stand_in, state_of, unfit
from gungye_wiki.domain.model import PERSON, Anchor, ApplyResult, Change, Drift, DriftStatus, Locator, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.peer_items import PeerItem, PeerReading, compared
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain import shell_words
from gungye_wiki.domain.refuted import refuted_rows
from gungye_wiki.domain.row_hash import checked_by_person, row_key_for_row
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, PeerKB, RowChecker, WorkspaceFS
from gungye_wiki.ports.rows import Why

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


def _name_now(link: Link, reading: PeerReading) -> str:
    """What the other KB is called on the user's list, when that is not the name it was linked by."""
    return reading.peer.name if reading.peer.listed and not link.mixed_up and reading.peer.name != link.kb else ""


def look(link: Link, reading: PeerReading, opened: OpenOriginals) -> dict[str, Any]:
    """What an answer says of one link. Only with `usable` may the item be used, as a word of that KB."""
    status, why = state_of(link, reading)
    item = reading.items.get(link.item) if status in (DriftStatus.SAME.value, DriftStatus.CHANGED.value) else None
    out: dict[str, Any] = {
        "node": link.node, "rel": link.rel, "kb": link.kb, "item": link.item, "type": quoted(item.type, 60) if item else link.item_type,
        "name": (quoted(item.label) if item else "") or link.name, "name_when_linked": link.name,
        "url": address_of(item, reading.items.values()) if item else link.url,
        "kb_now": _name_now(link, reading), "status": status, "detail": why, "usable": False, "confidence": link.confidence,
        "as_of": link.newest, "waits_for_review": link.waits,
    }
    if item:
        out |= {"says": quoted(item.summary), "claimed": item.claimed, "claim_doubt": item.doubt}
    if status == DriftStatus.SAME.value and item:
        out["detail"] = originals_problem(item, reading, opened(link.kb_id))
        out["usable"] = not out["detail"] and not link.waits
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


@dataclass(frozen=True)
class LinkState:
    link: Link
    status: str
    why: str
    kb: str  # its name here, with the one of today when that differs


def all_states(rows: Rows, peers: PeerKB) -> list[LinkState]:
    found = []
    for link in links_of(rows, refuted_rows(rows)):
        reading = peers.read(link.kb_id)
        found.append(LinkState(link, *state_of(link, reading), called(link.kb, _name_now(link, reading))))
    return found


@dataclass(frozen=True)
class Kept:
    """Where the other KB can be fetched. What a person gives goes before what its repository on this machine says."""

    address: str = ""  # as `stored_address` writes it, never a folder of this machine
    folder: str | None = None  # of the KB inside that repository; None = not known
    given: tuple[str, ...] = ()
    branch: str | None = None  # "" = the one the server gives by itself


def with_place(known: Mapping[str, Any], kept: Kept) -> dict[str, Any]:
    """What is stored stays: teammates write the address of one repository in different ways."""
    out = dict(known)
    if kept.given or "addresses" not in known or kept.address and not known["addresses"]:
        out |= {"addresses": list(kept.given) or [kept.address] * bool(kept.address), "folder": known.get("folder", "") if kept.folder is None else kept.folder}
    if kept.branch is not None or "branch" not in known:
        out["branch"] = kept.branch or ""
    return out


def name_here(rows: Rows, reading: PeerReading, wanted: str, item_id: str) -> tuple[str, str]:
    """(the name of the other KB in this one, why there is none). Its id says which KB it is, never its name."""
    said, now = {name: who[0] for name, who in claims(rows.table("source")).items()}, reading.peer.name
    if mine := sorted(name for name, kb_id in said.items() if kb_id == reading.peer.id):
        name = next((x for x in mine if rows.get("node", (stand_in(x, item_id),))), mine[0])
        return (name, "") if wanted in ("", name) else ("", f"this KB calls {now} {name} already: leave --as out")
    name = wanted or now
    if name in said:
        return "", (
            f"{name} stands for another knowledge base here: the one with the id {said[name] or 'that is not known'}, and {now} on your list "
            f"has the id {reading.peer.id}. Give the new one a name of its own in this KB: --as <name>"
        )
    if rows.get("source", (PEER_SOURCE + name,)):
        return "", f"this KB has a source {PEER_SOURCE + name}. Give the other knowledge base another name here: --as <name>"
    return name, ""


def add_link(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, reading: PeerReading, *, node: str, item_id: str, rel: str, itself: str = "",
    name: str = "", kept: Kept = Kept(),
) -> ApplyResult:
    """Store a link, or bring an existing one up to what the item says now. `name`: what a person wants to call the other KB here."""
    if rel not in RELATIONS:
        return ApplyResult(ok=False, error=f"the relation must be one of {', '.join(RELATIONS)}")
    if reading.peer.problem:
        return ApplyResult(ok=False, error=f"{reading.peer.name} was not read: {reading.peer.problem}")
    if reading.peer.id == itself:
        return ApplyResult(ok=False, error=f"{reading.peer.name} is this KB itself")
    if (item := reading.items.get(item_id)) is None:
        there = shell_words.quoted(reading.peer.name)
        return ApplyResult(ok=False, error=f"{reading.peer.name} has no item {item_id!r}; look for it with: uv run scripts/link.py find {there} <words>")
    if why := unfit(item_id):
        return ApplyResult(ok=False, error=f"this item of {reading.peer.name} cannot be linked: {why}")
    if item.refuted:
        return ApplyResult(ok=False, error=f"{item_id!r} was refuted in {reading.peer.name}")
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        mine = unit.get("node", (node,))
        if mine is None or node.startswith(STAND_IN) or mine["type"] == PEER_ITEM:
            return ApplyResult(ok=False, error=f"this KB has no row {node!r}")
        here, problem = name_here(rows, reading, name, item_id)
        if problem:
            return ApplyResult(ok=False, error=problem)
        made = link_rows(node, rel, reading, item, name=here)
        # The row of the other KB may hold more than is said here, by a later version: that stays.
        given, known = made["source"][0], rows.get("source", row_pk_tuple("source", made["source"][0]))
        before = json.loads(known["settings_json"]) if known else {}
        given["settings_json"] = canonical_json({**with_place(before, kept), **json.loads(given["settings_json"])})
        old = rows.get("edge", row_pk_tuple("edge", made["edge"][0]))
        # Who claimed it and the reviews stay; a new content of the item ends them by its hash. What only a scan found
        # and nobody reviewed becomes the claim of whoever adds it.
        if old is not None and not (old["origin"] == made["node"][0]["origin"] and old["confidence"] != "confirmed"):
            made["edge"][0]["origin"] = old["origin"]
            cited = rows.get("evidence", row_pk_tuple("evidence", made["evidence"][1]))
            if cited and json.loads(cited["anchor_json"]).get("sha256") == item.sha256 and before == json.loads(given["settings_json"]):
                return ApplyResult(ok=True, applied=0)
        changes = [Change("upsert", table, row) for table, found in made.items() for row in found]
        updated, result = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
        if not result.ok:
            return result
        by_hand = {(table, row_pk_tuple(table, row)) for table, found in made.items() for row in found}
        unit.become(updated, of=unit.mark())
        try:
            refused = unit.keep(Why(by_hand=by_hand, whole=True))
        except ValueError as exc:  # such as a link that was deleted: the message names restore.py
            return ApplyResult(ok=False, error=str(exc))
        return ApplyResult(ok=False, error="; ".join(r.format() for r in refused)) if refused else result


@locks_dumps
def remove_link(codec: DumpCodec, dump_dir: str, pack: Pack, clock: Clock, *, node: str, kb: str, item_id: str, reason: str, kb_id: str = "") -> Removal:
    """Delete the links between two items, as any relation is deleted. The stand-in stays: a restore needs both ends.

    `kb`: the name of the other KB here. `kb_id`: the one that has this name on the user's list, when no link goes by it here.
    """
    with codec.look(dump_dir, "source", "edge") as unit:
        sources, edges = unit.find("source"), unit.find("edge", src=node)
    keys: list[str] = []
    for name in dict.fromkeys([kb, *(x for x, who in claims(sources).items() if kb_id and who[0] == kb_id)]):
        there = stand_in(name, item_id)
        if keys := [row_key_for_row("edge", e) for e in edges if e["dst"] == there]:
            break
    if not keys:
        return Removal(False, f"no link from {node!r} to {item_id!r} of {kb}")
    return delete_rows(codec, dump_dir, pack, clock, keys, reason=reason, apply=True)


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


def link_item_state(reading: PeerReading, item_id: str, stamp: str) -> Drift:
    """Compare a portable item reference using the same rules as a KB link."""
    return compared(reading, item_id, stamp)
