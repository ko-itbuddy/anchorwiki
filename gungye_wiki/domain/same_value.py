"""One value on its way between programs: which routes and requests it may pass, and which item of a body is the same one at the other end.

What one program sends is what the other reads only along a stored `requests`, at the same place of the same body.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.bodies import FIELD, REQUEST, RESPONSE, Body, BodyField
from gungye_wiki.domain.model import REFUTED
from gungye_wiki.domain.reach import Link, State, Thing, rings
from gungye_wiki.domain.relations import IN, OUT
from gungye_wiki.domain.value_use import VALUE_RELS

SAME_VALUE = "same_value"
RULES = "2"  # changes when the same rows and bodies would give something else
# From a function that has the value to all that may be handed it: who calls it, the method it stands for, its route, who asks that route.
_ONWARD = frozenset({("calls", IN), ("overrides", OUT), ("routes", IN), ("requests", IN)})
_WALKED = frozenset({rel for rel, _ in _ONWARD})


@dataclass(frozen=True)
class Touched:
    """What may carry a followed value. `whole`: False when the walk was given up at its limit."""

    routes: tuple[str, ...] = ()
    requests: tuple[Link, ...] = ()
    whole: bool = True


def touched(links: Iterable[Link], follow: Collection[str]) -> Touched:
    """`follow`: ids of the columns and items that are followed. A request is found where the value arrives and one call
    further, not deeper; its route is found with it."""
    values = set[str]()
    ends: dict[str, list[Link]] = {}
    for link in links:
        if link.confidence == REFUTED or link.why:
            continue
        if link.rel in VALUE_RELS and link.dst in follow:
            values.add(link.src)
        elif link.rel in _WALKED:
            ends.setdefault(link.src, []).append(link)
            ends.setdefault(link.dst, []).append(link)
    if not values:
        return Touched()

    def near(ring: Sequence[str]) -> tuple[Iterable[Thing], Iterable[Link]]:
        return (), {link.row: link for one in ring for link in ends.get(one, ())}.values()

    def leads(link: Link, way: str, src: Thing, dst: Thing, state: State, first: bool) -> str | None:
        return "" if (link.rel, way) in _ONWARD else None

    found = rings(sorted(values), near, leads)
    there = set(found.entered)
    called = {link.dst for one in there for link in ends.get(one, ()) if link.rel == "calls" and link.src == one}
    called |= {link.src for one in called for link in ends.get(one, ()) if link.rel == "overrides" and link.dst == one}
    requests = {link.row: link for one in there | called for link in ends.get(one, ()) if link.rel == "requests" and link.src == one}
    routes = {link.src for one in there for link in ends.get(one, ()) if link.rel == "routes" and link.dst == one}
    return Touched(tuple(sorted(routes | {link.dst for link in requests.values()})), tuple(link for _, link in sorted(requests.items())),
                   not found.unfollowed)


@dataclass(frozen=True)
class SameItem:
    side: str
    src: BodyField  # of the program that sends it
    dst: BodyField  # of the one that reads it
    only: bool  # each end has one declaration at this place


def same_items(client: Iterable[Body], server: Iterable[Body]) -> list[SameItem]:
    """The items that both ends of one request declare at the same place."""
    def by_place(bodies: Iterable[Body], side: str) -> dict[tuple[str, ...], dict[str, BodyField]]:
        found: dict[tuple[str, ...], dict[str, BodyField]] = {}
        for body in bodies:
            for one in body.fields if body.side == side else ():
                found.setdefault(one.at, {}).setdefault(one.node_id(side), one)
        return found

    client, server, pairs = [*client], [*server], list[SameItem]()
    for side, sender, reader in ((REQUEST, client, server), (RESPONSE, server, client)):
        sent, read = by_place(sender, side), by_place(reader, side)
        for at in sorted(sent.keys() & read.keys()):
            only = len(sent[at]) == len(read[at]) == 1
            pairs += [SameItem(side, a, b, only) for _, a in sorted(sent[at].items()) for _, b in sorted(read[at].items())]
    return pairs


def one_value(followed: Iterable[str], pairs: Iterable[tuple[str, str]]) -> set[str]:
    """These items and all that `same_value` ties to them, whichever way."""
    ties: dict[str, set[str]] = {}
    for a, b in pairs:
        ties.setdefault(a, set()).add(b)
        ties.setdefault(b, set()).add(a)
    found, wait = set[str](), list(followed)
    while wait:
        if (one := wait.pop()) not in found:
            found.add(one)
            wait += ties.get(one, ())
    return found


def is_edge_of_items(row: Mapping[str, Any]) -> bool:
    """Whether a relation ends at an item of a body: the step that draws the items looks after it."""
    return row["rel"] == SAME_VALUE or row["rel"] in VALUE_RELS and str(row["dst"]).startswith(f"{FIELD}.")


__all__ = ["RULES", "SAME_VALUE", "SameItem", "Touched", "is_edge_of_items", "one_value", "same_items", "touched"]
