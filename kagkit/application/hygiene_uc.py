"""Hygiene helpers: orphan nodes, duplicate locators, and baseline splitting for checks."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from kagkit.domain.checks import CheckResult
from kagkit.domain.model import Rows
from kagkit.domain.row_hash import row_key_for_row

_NON_LINKED_TYPES = frozenset({"index", "gap"})


def find_orphans(rows: Rows) -> list[str]:
    """Sorted node IDs (excluding index/gap nodes) that appear in no edge."""
    linked: set[str] = set()
    for edge in rows.table("edge"):
        linked.add(str(edge["src"]))
        linked.add(str(edge["dst"]))
    return sorted(
        str(node["id"])
        for node in rows.table("node")
        if str(node["type"]) not in _NON_LINKED_TYPES and str(node["id"]) not in linked
    )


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
