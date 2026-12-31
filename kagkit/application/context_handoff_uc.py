"""Build and resolve task context without writing records to any KB."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from hashlib import sha256
from typing import Any

from kagkit.application.links_uc import link_item_state
from kagkit.domain.alignment import content_words
from kagkit.domain.context_handoff import Handoff, Reference, compact
from kagkit.domain.model import DriftStatus, canonical_json
from kagkit.domain.peer_items import PeerItem, PeerReading


def _revision(item: PeerItem, revisions: Mapping[str, str]) -> str:
    sources = {str(ev["source"]) for ev in item.evidence}
    stamp = canonical_json({
        "anchors": sorted((str(ev["source"]), str(ev["anchor_json"])) for ev in item.evidence),
        "revisions": {name: revisions[name] for name in sorted(sources & revisions.keys())},
    })
    return sha256(stamp.encode("utf-8")).hexdigest()


def _key(kb: str, item: str) -> str:
    return f"{kb}/{item}"


def collect(
    task: str, readings: Iterable[PeerReading], revisions: Mapping[str, Mapping[str, str]], *,
    include: Iterable[str] = (), exclude: Iterable[str] = (), max_bytes: int = 3800,
) -> Handoff:
    """Rank relevant item text, keeping explicit selections first."""
    wanted, skipped = set(include), set(exclude)
    if wanted & skipped:
        raise ValueError("an item was both included and excluded")
    words = set(content_words(task.casefold()))
    candidates: list[tuple[int, int, str, Reference]] = []
    found: set[str] = set()
    for reading in readings:
        kb = reading.peer.id
        if reading.peer.problem or not kb:
            raise ValueError(reading.peer.problem or "set a stable [kb].id before exporting handoffs")
        for item in reading.items.values():
            key = _key(kb, item.id)
            explicit = {key, item.id} & wanted
            found.update(explicit)
            if item.refuted or {key, item.id} & skipped:
                continue
            called = set(content_words(f"{item.id} {item.label}".casefold()))
            body = set(content_words(f"{item.summary} {item.attrs_json}".casefold()))
            rank = 2 * len(words & called) + len(words & body)
            if explicit or rank:
                ref = Reference(kb, item.id, item.sha256, _revision(item, revisions.get(kb, {})))
                candidates.append((0 if explicit else 1, -rank, key, ref))
    if unknown := wanted - found:
        raise ValueError(f"unknown included item: {', '.join(sorted(unknown))}")
    ordered = sorted(candidates, key=lambda row: row[:3])
    handoff = compact(task, tuple(row[3] for row in ordered), max_bytes)
    if not {row[3] for row in ordered if row[0] == 0}.issubset(handoff.items):
        raise ValueError("the selected items exceed the byte budget")
    return handoff


def inspect(
    handoff: Handoff, read: Callable[[str], PeerReading], revisions: Mapping[str, Mapping[str, str]],
) -> list[dict[str, Any]]:
    readings = {kb: read(kb) for kb in dict.fromkeys(ref.kb for ref in handoff.items)}
    output: list[dict[str, Any]] = []
    for ref in handoff.items:
        reading = readings[ref.kb]
        state = link_item_state(reading, ref.item, ref.content)
        status, detail = state.status.value, state.detail
        item = reading.items.get(ref.item) if not reading.peer.problem else None
        if item and state.status is DriftStatus.SAME and _revision(item, revisions.get(ref.kb, {})) != ref.revision:
            status, detail = DriftStatus.CHANGED.value, "the source revision stamp changed"
        output.append({"kb": ref.kb, "item": ref.item, "status": status, "detail": detail,
                       **({"type": item.type, "label": item.label, "summary": item.summary} if item else {})})
    return output
