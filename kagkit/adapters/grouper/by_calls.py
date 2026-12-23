"""Code that calls each other more than the rest of the program is one group.

The method is Louvain (moving nodes to raise the modularity, then the same on the merged parts). It visits the
nodes in the order of their ids and counts with integers, so it needs no seed. Only `calls` count, without
their direction and each pair once."""

from __future__ import annotations

from collections.abc import Sequence

from kagkit.domain.grouping import Group, GroupEdge, GroupNode

Graph = dict[str, dict[str, int]]  # node -> neighbour -> weight; a self loop holds twice the weight inside


class ByCalls:
    name = "by-calls"
    version = "1"

    def group(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> list[Group]:
        labels = {node.id: node.label for node in nodes}
        linked: dict[str, set[str]] = {}
        for src, rel, dst in edges:
            if rel == "calls" and src != dst and src in labels and dst in labels:
                linked.setdefault(src, set()).add(dst)
                linked.setdefault(dst, set()).add(src)
        found = []
        for community in _communities({a: dict.fromkeys(linked[a], 1) for a in linked}):
            for members in _connected(community, linked):
                if len(members) > 1:
                    # The key is the member with the most calls inside the group, then with the most calls at all,
                    # then the smallest id: a function added at the edge leaves it.
                    key = min(members, key=lambda m: (-len(linked[m] & members), -len(linked[m]), m))
                    found.append(Group(key, labels[key], tuple(sorted(members))))
        return sorted(found)


def _communities(graph: Graph) -> list[set[str]]:
    inside = {node: {node} for node in graph}  # node of the merged graph -> the given nodes in it
    while True:
        home = _move(graph)
        if len(set(home.values())) == len(graph):
            return list(inside.values())
        merged: Graph = {}
        held: dict[str, set[str]] = {}
        for node in sorted(graph):
            to = merged.setdefault(home[node], {})
            held.setdefault(home[node], set()).update(inside[node])
            for other, weight in graph[node].items():
                to[home[other]] = to.get(home[other], 0) + weight
        graph, inside = merged, held


def _move(graph: Graph) -> dict[str, str]:
    """Each node goes to the neighbouring community that raises the modularity most, until none moves."""
    degree = {node: sum(to.values()) for node, to in graph.items()}
    all_weight = sum(degree.values())
    home = {node: node for node in graph}
    total = dict(degree)  # community -> sum of the degrees in it
    moved = True
    while moved:
        moved = False
        for node in sorted(graph):
            old = home[node]
            total[old] -= degree[node]
            shared: dict[str, int] = {}
            for other, weight in graph[node].items():
                if other != node:
                    shared[home[other]] = shared.get(home[other], 0) + weight

            def gain(community: str) -> int:
                return shared.get(community, 0) * all_weight - total[community] * degree[node]

            # Only a real gain moves a node, so the loop ends. Equal gains: the smallest id.
            best = min(sorted(shared), key=lambda c: -gain(c), default=old)
            if gain(best) <= gain(old):
                best = old
            home[node] = best
            total[best] += degree[node]
            moved = moved or best != old
    return home


def _connected(members: set[str], linked: dict[str, set[str]]) -> list[set[str]]:
    """A community can fall apart when a node between its parts has left: each part is a group of its own."""
    left, parts = set(members), []
    while left:
        part, todo = set(), [min(left)]
        while todo:
            node = todo.pop()
            if node in left:
                left.remove(node)
                part.add(node)
                todo.extend(linked[node] & members)
        parts.append(part)
    return parts
