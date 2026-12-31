"""Rows that still name a node by its id of the old form after that node is gone (pure).

A teammate whose program writes the old form can add links, evidence and reviews that git merges into a migrated KB
without the node rows they point at. The migration tables say where those ids went.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from gungye_wiki.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from gungye_wiki.domain.node_id import NODE_POSITIONS, NODE_REFERENCES, absent_old_refs, evidence_by_key
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import compute_row_sha256, format_row_key, parse_row_key

Row = dict[str, Any]


@dataclass(frozen=True)
class Translation:
    rows: Rows
    unknown: list[str]  # links that no migration table can place: nothing may be written
    lowered: list[str]


def id_mapping(tables: Iterable[dict[str, Any]]) -> dict[str, str]:
    """Old node id -> the one id the migration tables say it became."""
    found: dict[str, set[str]] = {}
    moves: dict[str, str] = {}
    for table in tables:
        moves.update(table.get("moved_paths", {}))
        for item in table.get("outcomes", []):
            to = item["to"]
            if item["table"] == "node" and item["outcome"] in ("mapped", "merged") and str(to).startswith("node:"):
                old, new = item["key"][0], to[len("node:") :]
                if old != new:
                    found.setdefault(old, set()).add(new)
    mapping = {old: next(iter(new)) for old, new in found.items() if len(new) == 1}
    return {old: moves.get(new, new) for old, new in mapping.items()}


def left_copies(tables: Iterable[dict[str, Any]]) -> dict[str, tuple[str, frozenset[str]]]:
    """Old node id -> (where the node went, hashes of the copy that stayed for held relations)."""
    found: dict[str, dict[str, set[str]]] = {}
    moves: dict[str, str] = {}
    for table in tables:
        moves.update(table.get("moved_paths", {}))
        for old, copy in table.get("copies", {}).items():
            found.setdefault(old, {}).setdefault(str(copy["to"]), set()).add(str(copy["sha256"]))
    return {
        old: (moves.get(to, to), frozenset(hashes))
        for old, places in found.items()
        if len(places) == 1
        for to, hashes in places.items()
    }


def _identity(evidence: Row) -> tuple[str, str, Any]:
    return evidence["source"], evidence["locator_json"], json.loads(evidence["anchor_json"]).get("sha256")


def _wording(row: Row) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in ("confidence", "origin")}


def _when(review: Row) -> tuple[datetime, bool]:
    return datetime.fromisoformat(str(review["reviewed_at"])), review["verdict"] != "pass"


def translate(rows: Rows, pack: Pack, mapping: dict[str, str]) -> Translation:
    """Move links, evidence and reviews from absent old ids to where the tables say."""
    links, history = absent_old_refs(rows, pack)
    linked = dict(links)
    out = {t: {row_pk_tuple(t, r): r for r in rows.table(t)} for t in TABLE_ORDER}
    evidence = evidence_by_key(rows)
    reviews: dict[str, list[Row]] = {}
    for review in rows.table("review"):
        reviews.setdefault(str(review["row_key"]), []).append(review)
    present = {str(n["id"]) for n in rows.table("node")}
    unknown: list[str] = []
    lowered: list[str] = []

    for old_key in sorted({*linked, *history}):
        table, parts = parse_row_key(old_key)
        new_parts = list(parts)
        for position in NODE_POSITIONS[table]:
            if parts[position] not in present:
                new_parts[position] = mapping.get(parts[position], parts[position])
        is_link = old_key in linked
        if any(new_parts[p] not in present for p in NODE_POSITIONS[table]):
            if is_link:
                unknown.append(old_key)
            continue
        new_key = format_row_key(table, tuple(new_parts))
        new_pk = tuple(new_parts)
        row = out[table].get(new_pk)
        if is_link:
            old_row = linked[old_key]
            columns = {c: new_parts[p] for c, p in zip(NODE_REFERENCES[table], NODE_POSITIONS[table], strict=True)}
            renamed = dict(old_row, **columns)
            if row is not None and _wording(row) != _wording(renamed):
                unknown.append(old_key)
                continue
            del out[table][row_pk_tuple(table, old_row)]
            row = out[table][new_pk] = row or renamed

        old_evidence = evidence.get(old_key, [])
        merged = sorted((e for k, e in out["evidence"].items() if k[0] == new_key), key=lambda e: int(e["seq"]))
        for item in old_evidence:
            del out["evidence"][row_pk_tuple("evidence", item)]
            if any(_identity(item) == _identity(other) for other in merged):
                continue
            seq = max((int(e["seq"]) for e in merged), default=0) + 1
            moved = dict(item, row_key=new_key, seq=seq)
            out["evidence"][(new_key, seq)] = moved
            merged.append(moved)

        if row is None:
            continue
        current = compute_row_sha256(table, row, merged)
        old_row = linked.get(old_key) or dict(row, id=parts[0])
        before = compute_row_sha256(table, old_row, old_evidence)
        number = max((int(r["round"]) for r in reviews.get(new_key, [])), default=0)
        latest = list(reviews.get(new_key, []))
        for review in sorted(reviews.get(old_key, []), key=_when):
            del out["review"][row_pk_tuple("review", review)]
            number += 1
            stamp = current if review["row_sha256"] == before else review["row_sha256"]
            moved = dict(review, row_key=new_key, round=number, row_sha256=stamp)
            out["review"][(new_key, number)] = moved
            latest.append(moved)
        if row.get("confidence") == "confirmed":
            last = max(latest, key=_when, default=None)
            if last is None or last["verdict"] != "pass" or last["row_sha256"] != current:
                out[table][new_pk] = dict(row, confidence="heuristic")
                lowered.append(new_key)

    result = Rows({table: [items[pk] for pk in sorted(items)] for table, items in out.items()})
    return Translation(result, unknown, lowered)
