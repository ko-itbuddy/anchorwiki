"""Code that calls each other more than the rest of the program is one group.

The method is Louvain (moving nodes to raise the modularity, then the same on the merged parts). It visits the
nodes in the order of their ids and counts with integers, so it needs no seed. Only `calls` count, without
their direction and each pair once. A part with more than `MOST` members is divided again, by the calls inside it."""

from __future__ import annotations

from collections.abc import Sequence

from gungye_wiki.domain.grouping import Group, GroupEdge, GroupNode

Graph = dict[str, dict[str, int]]  # node -> neighbour -> weight; a self loop holds twice the weight inside
MOST = 30  # a larger group is about too many things to name one


class ByCalls:
    name = "by-calls"
    version = "2"

    def group(self, nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> list[Group]:
        labels = {node.id: node.label for node in nodes}
        linked: dict[str, set[str]] = {}
        for src, rel, dst in edges:
            if rel == "calls" and src != dst and src in labels and dst in labels:
                linked.setdefault(src, set()).add(dst)
                linked.setdefault(dst, set()).add(src)
        found = []
        for whole in _divided(set(linked), linked):
            for members in _small(whole, linked):
                if len(members) > 1:
                    # The key is the member with the most calls inside the group, then with the most calls at all,
                    # then the smallest id: a function added at the edge leaves it.
                    key = min(members, key=lambda m: (-len(linked[m] & members), -len(linked[m]), m))
                    found.append(Group(key, labels[key], tuple(sorted(members))))
        return sorted(found)


def _divided(members: set[str], linked: dict[str, set[str]]) -> list[set[str]]:
    """The communities among `members`, judged by the calls between them alone."""
    graph = {a: dict.fromkeys(linked[a] & members, 1) for a in members}
    return [part for community in _communities(graph) for part in _connected(community, linked)]


def _small(members: set[str], linked: dict[str, set[str]]) -> list[set[str]]:
    """`members` in parts of at most `MOST`; a part that the calls do not divide stays as it is."""
    todo, done = [members], []
    while todo:
        part = todo.pop()
        parts = _divided(part, linked) if len(part) > MOST else []
        if len(parts) > 1:
            todo += parts
        else:
            done.append(part)
    return done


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
