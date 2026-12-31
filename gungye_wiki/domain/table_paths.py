"""From a function to the tables it reaches, along the direction in which the program runs."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from gungye_wiki.domain.reach import Link, Near, State, Thing, rings, weakest
from gungye_wiki.domain.relations import IN, OUT
from gungye_wiki.domain.table_access import READ, WRITES

_ALL = 1 << 62  # things, more than any wiki has
_FORWARD = frozenset({"requests", "routes", "calls", "uses_component"})
Edge = tuple[str, str, str]  # src, relation, dst


@dataclass(frozen=True)
class Hop:
    src: str
    rel: str
    dst: str
    edge: Edge  # the stored row: `overrides` is walked from the interface to its implementation


def reach(start: Iterable[str], near: Near) -> tuple[dict[tuple[str, str], tuple[Hop, ...]], frozenset[str]]:
    """((relation, table) -> one shortest path to it, everything that was visited). Of two paths of one length the one with the
    surer links. Nothing is read of a table, however many use it."""
    uses: dict[str, Link] = {}

    def leads(link: Link, way: str, _src: Thing, _dst: Thing, _state: State, _first: bool) -> str | None:
        if way == OUT and (link.rel == READ or link.rel in WRITES):
            uses[link.row] = link
        return "" if link.rel == "overrides" and way == IN or link.rel in _FORWARD and way == OUT else None

    walked = rings(start, near, leads, limit=_ALL)
    ways: dict[tuple[str, str], list[tuple[Link, ...]]] = {}
    for link in uses.values():
        ways.setdefault((link.rel, link.dst), []).append((*walked.chain(link.src), link))
    best = {use: min(chains, key=lambda chain: (len(chain), weakest(chain), [link.row for link in chain])) for use, chains in ways.items()}
    return {use: tuple(map(_hop, chain)) for use, chain in best.items()}, frozenset(walked.entered)


def _hop(link: Link) -> Hop:
    edge = (link.src, link.rel, link.dst)
    return Hop(link.dst, "implemented by", link.src, edge) if link.rel == "overrides" else Hop(*edge, edge)
