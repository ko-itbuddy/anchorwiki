"""From a function to the tables it reaches, along the direction in which the program runs."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from kagkit.domain.table_access import READ, WRITES

_FORWARD = frozenset({"requests", "routes", "calls", "uses_component"})
Edge = tuple[str, str, str]  # src, relation, dst


@dataclass(frozen=True)
class Hop:
    src: str
    rel: str
    dst: str
    edge: Edge  # the stored row: `overrides` is walked from the interface to its implementation


def reach(start: Iterable[str], edges: Iterable[Edge]) -> tuple[dict[tuple[str, str], tuple[Hop, ...]], set[str]]:
    """((relation, table) -> one shortest path to it, everything that was visited)."""
    after: dict[str, list[Hop]] = {}
    for edge in sorted(edges):
        src, rel, dst = edge
        if rel in _FORWARD or rel == READ or rel in WRITES:
            after.setdefault(src, []).append(Hop(src, rel, dst, edge))
        elif rel == "overrides":
            after.setdefault(dst, []).append(Hop(dst, "implemented by", src, edge))
    first: dict[str, Hop | None] = dict.fromkeys(start)
    queue = deque(first)
    found: dict[tuple[str, str], tuple[Hop, ...]] = {}
    while queue:
        node = queue.popleft()
        for hop in after.get(node, ()):
            if hop.rel == READ or hop.rel in WRITES:
                found.setdefault((hop.rel, hop.dst), (*_way(first, node), hop))
            elif hop.dst not in first:
                first[hop.dst] = hop
                queue.append(hop.dst)
    return found, set(first)


def _way(first: Mapping[str, Hop | None], node: str) -> tuple[Hop, ...]:
    hops: list[Hop] = []
    while (hop := first[node]) is not None:
        hops.append(hop)
        node = hop.src
    return tuple(reversed(hops))
