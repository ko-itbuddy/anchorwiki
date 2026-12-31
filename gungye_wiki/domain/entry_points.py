"""Follow question-matching direct relations upstream, one BFS layer at a time."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.table_access import READ, WRITES

INCOMING = frozenset({"calls", "requests", "routes", "delegates", "uses_component", "publishes"})
OUTGOING = frozenset({"overrides", "consumes"})
KINDS = {"route": "api", "api": "api", "screen": "screen", "page": "screen", "queue": "queue", "schedule": "schedule"}
STEP_CAP = 10
Edge = Mapping[str, Any]
EdgeKey = tuple[str, str, str]


def key_of(edge: Edge) -> EdgeKey:
    return str(edge["src"]), str(edge["rel"]), str(edge["dst"])


def seed_kinds(asked: Iterable[str]) -> frozenset[str] | None:
    """None means all incoming relations of a caller question."""
    kinds = frozenset(asked)
    if access := kinds & (WRITES | {READ}):
        return access | (WRITES if "writes" in access else frozenset())
    return None if "calls" in kinds else kinds


@dataclass(frozen=True)
class Hop:
    edge: Edge
    end: str


@dataclass
class Walk:
    paths: dict[str, tuple[Hop, ...]]
    stopped: list[str]


def upstream(
    targets: Mapping[str, frozenset[str] | None], direct: Iterable[Edge],
    adjacent: Callable[[list[str]], Iterable[Edge]], *, step_cap: int = STEP_CAP,
) -> Walk:
    """Each path begins with an incoming edge of a named target; later hops use only traversal kinds."""
    paths: dict[str, tuple[Hop, ...]] = {node: () for node in targets}
    for edge in direct:
        src, rel, dst = key_of(edge)
        if dst in targets and src not in paths:
            kinds = targets[dst]
            if kinds is None or rel in kinds:
                paths[src] = (Hop(edge, src),)
    frontier = list(paths.keys() - targets.keys())
    frontier.sort()
    for _ in range(1, max(1, step_cap) + 1):
        if not frontier:
            break
        following: dict[str, tuple[Hop, ...]] = {}
        stopped = set()
        current = set(frontier)
        for edge in adjacent(frontier):
            src, rel, dst = key_of(edge)
            start, end = (src, dst) if rel in OUTGOING else (dst, src)
            if rel not in INCOMING | OUTGOING or start not in current or end in paths:
                continue
            following.setdefault(end, (*paths[start], Hop(edge, end)))
            stopped.add(start)
        if len(paths[frontier[0]]) >= max(1, step_cap):
            return Walk(paths, sorted(stopped))
        paths.update(following)
        frontier = list(following)
    return Walk(paths, [])


def path_grade(path: Sequence[Hop]) -> str:
    grades = [hop.edge.get("confidence") for hop in path]
    if any(grade not in ("confirmed", "tool-checked") for grade in grades):
        return "heuristic"
    return "tool-checked" if "tool-checked" in grades else "confirmed"


def fit_paths(entries: Iterable[dict[str, Any]], direct: set[EdgeKey], budget: int) -> tuple[list[dict[str, Any]], int]:
    """Spend the remaining budget on complete paths and reuse edges already shown."""
    used = set(direct)
    shown = []
    for entry in entries:
        added = {key_of(edge) for edge in entry["path"]} - used
        if added and len(used) + len(added) > budget:
            continue
        used.update(added)
        shown.append(entry)
    return shown, len(used)
