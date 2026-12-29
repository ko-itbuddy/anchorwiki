"""Classify imported edges using read-only observations of the graph and cited code."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

CLASSES = ("same_as_tool", "different_caller", "different_db", "mismatch", "named_on_line", "not_visible")
_CALL_CHAIN = frozenset({"calls", "uses_component", "delegates", "requests", "routes"})
Edge = tuple[str, str, str]


@dataclass(frozen=True, order=True)
class Site:
    source: str
    path: str
    line: int


@dataclass(frozen=True)
class Import:
    edge: Edge
    sites: tuple[Site, ...]
    target_name: str
    source_group: str = ""
    target_group: str = ""


def names(text: str, name: str) -> bool:
    if not name:
        return False
    at = text.find(name)
    while at >= 0:
        end = at + len(name)
        left = at > 0 and (text[at - 1].isalnum() or text[at - 1] in "_$")
        right = end < len(text) and (text[end].isalnum() or text[end] in "_$")
        if not left and not right:
            return True
        at = text.find(name, at + 1)
    return False


class Sieve:
    def __init__(self, tools: Iterable[tuple[Edge, tuple[Site, ...]]]) -> None:
        self.edges: set[Edge] = set()
        self.outgoing: dict[str, set[tuple[str, str]]] = defaultdict(set)
        self.at: dict[tuple[str, str, Site], set[str]] = defaultdict(set)
        for edge, sites in tools:
            src, rel, dst = edge
            self.edges.add(edge)
            self.outgoing[src].add((rel, dst))
            for site in sites:
                self.at[src, rel, site].add(dst)

    def _another_caller(self, src: str, rel: str, dst: str) -> bool:
        found = {src, dst}
        pending = deque([(src, False)])
        while pending:
            caller, upstream = pending.popleft()
            for kind, end in self.outgoing.get(caller, ()):
                if upstream and end == dst and (kind == rel or rel in _CALL_CHAIN and kind in _CALL_CHAIN):
                    return True
                if kind in _CALL_CHAIN and end not in found:
                    found.add(end)
                    pending.append((end, True))
        return False

    def classify(self, item: Import, code_line: Callable[[Site], str], target_missing: Callable[[], bool]) -> str:
        src, rel, dst = item.edge
        if item.edge in self.edges:
            return "same_as_tool"
        if self._another_caller(src, rel, dst):
            return "different_caller"
        if item.source_group and item.target_group and item.source_group != item.target_group:
            return "different_db"
        if any(self.at.get((src, rel, site), set()) - {dst} for site in item.sites) or target_missing():
            return "mismatch"
        if any(names(code_line(site), item.target_name) for site in item.sites):
            return "named_on_line"
        return "not_visible"


def summary(counts: Mapping[str, int]) -> str:
    return "imported relations " + " ".join(f"{name}={counts.get(name, 0)}" for name in CLASSES)
