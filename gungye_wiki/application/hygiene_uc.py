"""Hygiene helpers: orphan nodes, duplicate locators, and baseline splitting for checks."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.keywords_uc import GIVEN
from gungye_wiki.application.words_uc import waiting_words
from gungye_wiki.domain.alignment import OWN_WORDS
from gungye_wiki.domain.checks import CheckResult
from gungye_wiki.domain.derived import is_searchable
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import row_key_for_row

_NON_LINKED_TYPES = frozenset({"index", "gap"})


def is_record(node: Mapping[str, Any], pack: Pack) -> bool:
    """Whether the pack says that rows of this type are looked up by their fields."""
    spec = pack.node_types.get(str(node["type"]))
    return spec is not None and spec.looked_up_by_fields is True


def asks_for_links(node: dict[str, Any], pack: Pack) -> bool:
    """Whether a node needs a neighbour, everyday words and a question: what a person or a model wrote, that a search
    offers and that somebody asks for in words."""
    return (str(node["origin"]) != "extract" and str(node["type"]) not in _NON_LINKED_TYPES and is_searchable(node, pack)
            and not is_record(node, pack))


def find_orphans(rows: Rows, pack: Pack | None = None) -> list[str]:
    """Sorted node IDs (excluding index/gap nodes, and records where `pack` is given) that appear in no edge."""
    linked: set[str] = set()
    for edge in rows.table("edge"):
        linked.add(str(edge["src"]))
        linked.add(str(edge["dst"]))
    return sorted(
        str(node["id"])
        for node in rows.table("node")
        if str(node["type"]) not in _NON_LINKED_TYPES and str(node["id"]) not in linked and not (pack and is_record(node, pack))
    )


@dataclass(frozen=True)
class Linking:
    """The items that a person or an AI wrote by hand, and what those that are not linked lack."""

    written: int
    lacking: dict[str, list[str]]  # node id -> what it lacks, in the order of LACKS; only those that lack something
    waiting: list[str]  # ids that lack nothing but the review of their words: their question is first once it passed


LACKS = ("no neighbour", "no everyday words", "no question", "question not first")


def linking(rows: Rows, pack: Pack, questions: Sequence[Mapping[str, Any]]) -> Linking:
    """`questions`: the kept ones, each with the id it expects, whether that came first, whether it `waits` for a review of
    the words, and why the row may stand alone.

    What a program drew (origin `extract`), and what a search never offers, is never asked for links.
    """
    hand = sorted(str(node["id"]) for node in rows.table("node") if asks_for_links(node, pack))
    kept = [q for q in questions if q.get("expected")]
    alone = {str(i) for q in kept if q.get("alone") for i in q["expected"]}
    asked = {str(i) for q in kept for i in q["expected"]}
    waits = {str(i) for q in kept if q.get("waits") and not q.get("first") for i in q["expected"]}
    waits &= waiting_words(rows, waits).keys()  # judged since, and not asked again: then it is simply not first
    failed = {str(i) for q in kept if not q.get("first") for i in q["expected"]} - waits
    spoken = {str(t["concept"]).removeprefix(OWN_WORDS) for t in rows.table("term") if str(t["concept"]).startswith(OWN_WORDS)}
    spoken |= {str(c["node_id"]) for c in rows.table("node_concept") if c["evidence"] == GIVEN}
    orphans = set(find_orphans(rows)) - alone
    found = {
        node: [said for said, lacks in zip(LACKS, (node in orphans, node not in spoken, node not in asked, node in failed)) if lacks]
        for node in hand
    }
    return Linking(len(hand), {node: lacks for node, lacks in found.items() if lacks},
                   [node for node, lacks in found.items() if not lacks and node in waits])


def find_duplicate_locators(rows: Rows) -> list[tuple[str, list[str]]]:
    """Groups where multiple rows of the same table cite the exact same source and locator."""
    grouped: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for ev in rows.table("evidence"):
        row_key = str(ev["row_key"])
        table = row_key.split(":", 1)[0]
        grouped[(table, str(ev["source"]), str(ev["locator_json"]))].add(row_key)
    out: list[tuple[str, list[str]]] = []
    for (table, source, locator_json), keys in sorted(grouped.items()):
        if len(keys) > 1:
            out.append((f"{table}@{source}:{locator_json}", sorted(keys)))
    return out


def baseline_entries(results: Sequence[CheckResult]) -> list[dict[str, str]]:
    """Serialize currently failing checks as baseline records."""
    return [
        {"name": r.name, "detail": r.detail}
        for r in results
        if not r.ok and not r.empty
    ]


def split_against_baseline(
    results: Sequence[CheckResult],
    baseline: Iterable[dict[str, str]],
) -> tuple[list[CheckResult], list[CheckResult]]:
    """Return `(known_failures, new_failures)` compared to `baseline`."""
    known_keys = {(str(item.get("name", "")), str(item.get("detail", ""))) for item in baseline}
    known: list[CheckResult] = []
    fresh: list[CheckResult] = []
    for r in results:
        if r.ok or r.empty:
            continue
        if (r.name, r.detail) in known_keys:
            known.append(r)
        else:
            fresh.append(r)
    return known, fresh


def row_keys_for_hygiene(rows: Rows) -> list[str]:
    """Utility returning canonical keys for all nodes (for tests/inspection)."""
    return sorted(row_key_for_row("node", n) for n in rows.table("node"))
