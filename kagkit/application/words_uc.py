"""Everyday words of single rows: what people say when they look for it.

A row gets a concept of its own (`say.<node id>`) with the words as its terms, so they are
reviewed, refuted and merged like every other word. They help a search and are no evidence.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.locking import locks_dumps
from kagkit.domain.alignment import OWN_WORDS
from kagkit.domain.derived import is_searchable
from kagkit.domain.model import Change, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.ports.protocols import DumpCodec


@dataclass(frozen=True)
class WordsOutcome:
    ok: bool
    rows: int = 0
    words: int = 0  # new ones
    errors: tuple[str, ...] = ()


def without_words(rows: Rows, pack: Pack) -> list[dict[str, str]]:
    """Rows a search can offer that have no everyday words yet."""
    have = {str(t["concept"]) for t in rows.table("term")}
    return [
        {"id": n["id"], "type": n["type"], "label": n["label"], "summary": n["summary"]}
        for n in rows.table("node") if is_searchable(n, pack) and OWN_WORDS + n["id"] not in have
    ]


@locks_dumps
def add_words(
    codec: DumpCodec, dump_dir: str, pack: Pack, given: Mapping[str, Sequence[str]], *, evidence: str = ""
) -> WordsOutcome:
    """Add words to rows in one write; an unknown row or an empty word writes nothing."""
    if not given:
        return WordsOutcome(False, errors=("empty input: no row was given words",))
    rows = codec.read(dump_dir)
    nodes = {n["id"]: n for n in rows.table("node")}
    errors = [f"no such row: {node}" for node in given if node not in nodes]
    errors += [f"{node}: no words" for node, words in given.items() if not [w for w in words if w.strip()]]
    if errors:
        return WordsOutcome(False, errors=tuple(errors))
    changes: list[Change] = []
    new = 0
    for node, words in given.items():
        concept = OWN_WORDS + node
        if rows.get("concept", (concept,)) is None:
            changes.append(Change("upsert", "concept", {"key": concept, "phrase": nodes[node]["label"], "confidence": "heuristic"}))
        if rows.get("node_concept", (node, concept)) is None:
            changes.append(Change("upsert", "node_concept", {
                "node_id": node, "concept": concept, "evidence": evidence, "confidence": "heuristic"}))
        for word in dict.fromkeys(" ".join(w.lower().split()) for w in words if w.strip()):
            if rows.get("term", (word, concept)) is None:
                new += 1
                changes.append(Change("upsert", "term", {
                    "term": word, "concept": concept, "origin": "agent", "evidence": evidence, "confidence": "heuristic"}))
    if not new:
        return WordsOutcome(True, len(given), 0)
    updated, result = apply_gateway_changes(rows, changes, pack)
    if not result.ok:
        return WordsOutcome(False, errors=(result.error,))
    if refused := codec.write(dump_dir, updated):
        return WordsOutcome(False, errors=tuple(r.format() for r in refused))
    return WordsOutcome(True, len(given), new)
