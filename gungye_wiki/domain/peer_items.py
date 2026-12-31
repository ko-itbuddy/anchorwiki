"""The items of another KB, as that KB states them, and how one compares with what was recorded of it."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.disclosure import PEER_KIND, STAND_IN, Peer
from gungye_wiki.domain.not_seen import closed_place
from gungye_wiki.domain.model import Drift, DriftStatus, Rows
from gungye_wiki.domain.removal import LIVE, Deletions
from gungye_wiki.domain.row_hash import compute_row_sha256, confirmed_problems, latest_verdicts, row_key_for_row

NAME_LIMIT = 200
# Nodes a KB keeps for its own work. They say nothing about its subject.
BOOKKEEPING = frozenset({"source_index", "gap", "binding", "cluster"})


@dataclass(frozen=True)
class PeerItem:
    """A node of another KB. Every word of it is that KB's; `sha256` is the hash its reviews use."""

    id: str
    type: str
    label: str
    summary: str
    attrs_json: str
    claimed: str  # the confidence it states
    doubt: str  # why its own reviews do not back a stated `confirmed`, or ""
    refuted: bool
    sha256: str
    evidence: tuple[Mapping[str, Any], ...] = ()


@dataclass(frozen=True)
class PeerReading:
    """Another KB at one moment. With `peer.problem` nothing was read, and nothing may be concluded from that."""

    peer: Peer
    items: Mapping[str, PeerItem] = field(default_factory=dict)
    sources: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)  # as that KB registered them
    newest: str = ""  # the latest time it wrote down for a row, by its clock, and never after `read_at`
    read_at: str = ""  # by the clock of this machine
    whole: bool = True  # every node that its evidence and reviews name is there
    deletions: Deletions = field(default_factory=lambda: Deletions([]))
    # The id an item has there now, by the tables of `migrate.py --ids`; ValueError says why they cannot be used.
    moved: Callable[[str], str] = field(default=lambda item_id: item_id, compare=False)


def items_of(rows: Rows) -> tuple[dict[str, PeerItem], bool]:
    """The items of a KB, and whether it holds every node that it names. Reads node, evidence and review."""
    evidence: dict[str, list[dict[str, object]]] = {}
    for row in rows.table("evidence"):
        evidence.setdefault(str(row["row_key"]), []).append(row)
    nodes = {row_key_for_row("node", row): row for row in rows.table("node")}
    named = {*evidence, *(str(row["row_key"]) for row in rows.table("review"))}
    verdicts, doubts = latest_verdicts(rows), confirmed_problems(rows)
    items = {
        str(row["id"]): PeerItem(
            id=str(row["id"]), type=str(row["type"]), label=str(row["label"]), summary=str(row["summary"] or ""),
            attrs_json=str(row["attrs_json"] or "{}"), claimed=str(row["confidence"]), doubt=doubts.get(key, ""),
            refuted=key in verdicts and verdicts[key]["verdict"] == "refuted",
            sha256=compute_row_sha256("node", row, evidence.get(key, [])), evidence=tuple(evidence.get(key, [])),
        )
        for key, row in nodes.items()
        if row["type"] not in BOOKKEEPING and not str(row["id"]).startswith(STAND_IN)
    }
    return items, not any(key.startswith("node:") and key not in nodes for key in named)


def quoted(text: str, limit: int = NAME_LIMIT) -> str:
    """Words of another KB on one line, with nothing a terminal or a table acts on."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split()).replace("`", "'")
    return line if len(line) <= limit else f"{line[: limit - 1]}…"


def compared(reading: PeerReading, item_id: str, sha256: str) -> Drift:
    """`same` means that the item says there what it said when it was recorded, not that its evidence still holds."""
    if reading.peer.problem:
        return Drift(DriftStatus.UNCHECKED, reading.peer.problem)
    item = reading.items.get(item_id)
    if item is None:
        try:
            now = reading.moved(item_id)
        except ValueError as exc:
            return Drift(DriftStatus.UNCHECKED, str(exc))
        if now in reading.items:  # what a file of theirs says is shown, and only a person follows it
            return Drift(DriftStatus.UNCHECKED, (
                f"its id there is '{quoted(now)}' now. Look at that item, then link.py add with the new id and link.py remove with the old one"))
        state, since = reading.deletions.state_of(f"node:{now}")
        if state != LIVE:  # that KB says so itself
            return Drift(DriftStatus.GONE, f"deleted there{f' on {since[:10]}' if since else ''}")
        if not reading.whole:  # a file cut short, or files of two moments
            return Drift(DriftStatus.UNCHECKED, "its files do not fit together: they name items that are not there")
        return Drift(DriftStatus.GONE, "not there any more")
    if item.refuted:
        return Drift(DriftStatus.CHANGED, "refuted there")
    if item.sha256 != sha256:
        return Drift(DriftStatus.CHANGED, "it says something else there now, or cites something else")
    return Drift(DriftStatus.SAME)


def attributed_evidence(item: PeerItem, reading: PeerReading, kb: str, *, usable: bool, status: str) -> list[dict[str, Any]]:
    """Citations of a peer result, preserving the peer claim and the local check."""
    evidence = []
    for row in item.evidence:
        source = str(row["source"])
        raw = reading.sources.get(source)
        if raw is None or raw["kind"] == PEER_KIND:
            continue
        try:
            place = json.loads(str(row["locator_json"]))
        except (TypeError, ValueError):
            continue
        if not isinstance(place, dict) or closed_place(place, {}):
            continue
        locator = {key: value for key, value in place.items() if key in ("path", "doc_id", "section", "line", "line_end", "start", "end")
                   and isinstance(value, (str, int))}
        evidence.append({"kb": kb, "source": source, "kind": str(row["kind"]), "locator": locator,
                         "drift_status": status if status != "same" or usable else "unchecked", "verified": usable})
    return evidence
