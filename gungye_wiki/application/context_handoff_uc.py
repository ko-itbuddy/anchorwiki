"""Build and resolve task context without writing records to any KB."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from hashlib import sha256
from typing import Any

from gungye_wiki.application.links_uc import link_item_state
from gungye_wiki.domain.alignment import content_words
from gungye_wiki.domain.context_handoff import UNVERIFIED_REVISION, Handoff, Reference, check_reference_count, compact
from gungye_wiki.domain.model import DriftStatus, canonical_json
from gungye_wiki.domain.peer_items import PeerItem, PeerReading


RevisionOf = Callable[[PeerReading, str], str | None]


def _stamp(item: PeerItem, revisions: dict[str, str]) -> str:
    stamp = canonical_json({
        "anchors": sorted((str(ev["source"]), str(ev["anchor_json"])) for ev in item.evidence),
        "revisions": revisions,
    })
    return sha256(stamp.encode("utf-8")).hexdigest()


def _revision(item: PeerItem, reading: PeerReading, revision_of: RevisionOf) -> str:
    revisions: dict[str, str] = {}
    for name in sorted({str(ev["source"]) for ev in item.evidence}):
        if not (revision := revision_of(reading, name)):
            return UNVERIFIED_REVISION
        revisions[name] = revision
    return _stamp(item, revisions)


def _key(kb: str, item: str) -> str:
    return f"{kb}/{item}"


def collect(
    task: str, readings: Iterable[PeerReading], revision_of: RevisionOf, *,
    include: Iterable[str] = (), exclude: Iterable[str] = (), max_bytes: int = 3800,
) -> Handoff:
    """Rank relevant item text, keeping explicit selections first."""
    wanted, skipped = set(include), set(exclude)
    if wanted & skipped:
        raise ValueError("an item was both included and excluded")
    words = set(content_words(task.casefold()))
    candidates: list[tuple[int, int, str, Reference]] = []
    found: set[str] = set()
    by_kb: dict[str, PeerReading] = {}
    for reading in readings:
        kb = reading.peer.id
        if reading.peer.problem or not kb:
            raise ValueError(reading.peer.problem or "set a stable [kb].id before exporting handoffs")
        by_kb[kb] = reading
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
                ref = Reference(kb, item.id, item.sha256, UNVERIFIED_REVISION)
                candidates.append((0 if explicit else 1, -rank, key, ref))
    if unknown := wanted - found:
        raise ValueError(f"unknown included item: {', '.join(sorted(unknown))}")
    ordered = sorted(candidates, key=lambda row: row[:3])
    handoff = compact(task, tuple(row[3] for row in ordered), max_bytes)
    if not {row[3] for row in ordered if row[0] == 0}.issubset(handoff.items):
        raise ValueError("the selected items exceed the handoff size or reference limit")
    return replace(handoff, items=tuple(
        replace(ref, revision=_revision(by_kb[ref.kb].items[ref.item], by_kb[ref.kb], revision_of))
        for ref in handoff.items
    ))


def inspect(
    handoff: Handoff, read: Callable[[str], PeerReading], revision_of: RevisionOf,
) -> list[dict[str, Any]]:
    check_reference_count(len(handoff.items))
    readings = {kb: read(kb) for kb in dict.fromkeys(ref.kb for ref in handoff.items)}
    output: list[dict[str, Any]] = []
    for ref in handoff.items:
        reading = readings[ref.kb]
        state = link_item_state(reading, ref.item, ref.content)
        status, detail = state.status.value, state.detail
        item = reading.items.get(ref.item) if not reading.peer.problem else None
        if item and state.status is DriftStatus.SAME:
            revision = _revision(item, reading, revision_of)
            legacy = bool(item.evidence) and _stamp(item, {}) == ref.revision
            if UNVERIFIED_REVISION in (revision, ref.revision) or legacy:
                status, detail = DriftStatus.UNCHECKED.value, "the source revision could not be verified at export or import"
            elif revision != ref.revision:
                status, detail = DriftStatus.CHANGED.value, "the source revision stamp changed"
        output.append({"kb": ref.kb, "item": ref.item, "status": status, "detail": detail,
                       **({"type": item.type, "label": item.label, "summary": item.summary} if item else {})})
    return output
