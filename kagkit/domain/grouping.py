"""What a grouper gets and gives back, and the rules every result must keep."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import NamedTuple


class GroupNode(NamedTuple):
    id: str
    type: str
    label: str


class GroupEdge(NamedTuple):
    src: str
    rel: str
    dst: str


class Group(NamedTuple):
    key: str  # names the group from one run to the next; it becomes a part of an id
    label: str  # shown to people
    members: tuple[str, ...]  # ids of the given nodes


def broken_rules(nodes: Sequence[GroupNode], groups: Sequence[Group]) -> list[str]:
    """What is wrong with a result; empty when it can be stored. A node may be in several groups, or in none."""
    known = {n.id for n in nodes}
    found = [f"key used {n} times: {key!r}" for key, n in sorted(Counter(g[0] for g in groups).items()) if n > 1]
    for key, label, members in groups:
        if not key.strip() or key != key.strip() or any(not c.isprintable() for c in key):
            found.append(f"key is empty, starts or ends with a blank, or has a control character: {key!r}")
        if not label.strip():
            found.append(f"{key!r} has no label")
        if not members:
            found.append(f"{key!r} has no members")
        if len(set(members)) != len(members):
            found.append(f"{key!r} names a member twice")
        found += [f"{key!r} has a member that was not given: {m!r}" for m in sorted(set(members) - known)]
    return found
