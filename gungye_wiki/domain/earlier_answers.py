"""What was answered at an open place before a reader described that place in other words.

The id of an open place holds what is missing there and what is done to it. A reader that names one of the two
differently makes another id for the same statement, but the statement is still the one that was answered.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import evidence_by_key
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.table_access import asks_for, direction
from gungye_wiki.domain.writer_rules import GAP, OPEN, VOID, attrs_of


@dataclass(frozen=True)
class Place:
    """A table that is missing in one statement of one function."""

    key: str
    statement: tuple[str, str]  # the function, and the hash of the statement
    rel: str
    answer: str = ""  # the relation that was written for it


def _pairs(old: list[Place], new: list[Place]) -> Iterable[tuple[Place, Place]]:
    """The same relation first; by the statement alone only when one place is left on each side."""
    for rel in sorted({p.rel for p in new}):
        before, now = [p for p in old if direction(p.answer or p.rel) == rel], [p for p in new if p.rel == rel]
        if len(before) == len(now) == 1:
            old.remove(before[0])
            new.remove(now[0])
            yield before[0], now[0]
    if len(old) == len(new) == 1:
        yield old[0], new[0]


def still_answered(stored: Sequence[Place], drawn: Sequence[Place]) -> dict[str, str]:
    """New key -> the stored key whose answer fits there. `stored`: places that were not found under their key again."""
    found: dict[str, str] = {}
    for statement in {p.statement for p in stored if p.answer}:
        pairs = _pairs([p for p in stored if p.statement == statement], [p for p in drawn if p.statement == statement])
        found |= {now.key: before.key for before, now in pairs if before.answer and asks_for(now.rel, before.answer)}
    return found


def answered_before(rows: Rows) -> Callable[[str], list[str]]:
    """For an open place: what was written for the same statement and does not fit what is asked now."""
    proofs = evidence_by_key(rows)
    earlier: dict[tuple[str, str], list[str]] = {}

    def statement(gap: str, start: object) -> tuple[str, str]:
        proof = proofs.get(f"node:{gap}")
        return str(start or ""), str(json.loads(proof[0]["anchor_json"]).get("sha256", "")) if proof else ""

    gaps = {str(n["id"]): attrs_of(n) for n in rows.table("node") if n["type"] == GAP}
    for gap, attrs in gaps.items():
        if attrs["state"] == VOID and str(attrs.get("filled_by", "")).startswith("edge:"):
            _, (_, rel, target) = parse_row_key(attrs["filled_by"])
            earlier.setdefault(statement(gap, attrs.get("from")), []).append(f"{rel} {target}")

    def of(gap: str) -> list[str]:
        attrs = gaps.get(gap, {})
        at = statement(gap, attrs.get("from"))
        return sorted(earlier.get(at, [])) if attrs.get("state") == OPEN and all(at) else []

    return of
