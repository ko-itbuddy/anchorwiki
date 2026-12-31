"""The tickets that a question names by their key, and the chain of what blocks them."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping
from typing import Any

from gungye_wiki.domain.blocking import DONE, NOT_DONE, freed_by, keys_in, state_of, waits_for
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.ports.protocols import KnowledgeStore


def named_by_key(store: KnowledgeStore, question: str) -> dict[str, str]:
    """Node id -> the key as the question writes it, of the tickets that stand under their key."""
    asked = {f"ticket.jira-{key.lower()}": key for key in keys_in(question)}
    if not asked:
        return {}
    found, _ = store.neighbours(list(asked), depth=1)
    return {nid: asked[nid] for node in found if (nid := str(node["id"])) in asked}


class _Links:
    """The relations of an order, as far as the walk asks for them: each node is looked up once, by its id."""

    def __init__(self, shown: KnowledgeStore, full: KnowledgeStore, pack: Pack, refuted: Collection[str], stale: Collection[str]) -> None:
        self.shown, self.full, self.pack, self.refuted, self.stale = shown, full, pack, refuted, stale
        self.nodes: dict[str, Mapping[str, Any]] = {}
        self.keys: dict[tuple[str, str], str] = {}  # (waiting, blocker) -> the relation that says so
        self.seen: dict[str, tuple[list[str], list[str], int]] = {}  # -> what it waits for, what waits for it, unsure links

    def of(self, nid: str) -> tuple[list[str], list[str], int]:
        if nid in self.seen:
            return self.seen[nid]
        nodes, edges = self.full.neighbours([nid], depth=1)
        self.nodes.update((str(n["id"]), n) for n in nodes)
        here = edges if self.shown is self.full else self.shown.edges_of([nid], depth=1)
        current = {(e["src"], e["rel"], e["dst"]) for e in here}
        before, after, unsure = [], [], 0
        edge_keys = [format_row_key("edge", (str(e["src"]), e["rel"], str(e["dst"]))) for e in edges]
        if callable(read_refuted := getattr(self.refuted, "read", None)):
            read_refuted(edge_keys)
        if callable(read_stale := getattr(self.stale, "read", None)):
            read_stale(edge_keys)
        for edge in edges:
            src, dst = str(edge["src"]), str(edge["dst"])
            meant = self.pack.meaning(str(edge["rel"]), *(str(self.nodes.get(end, {}).get("type", "")) for end in (src, dst)))
            if meant is None or not meant.waits:
                continue
            waiting, blocker = (dst, src) if meant.waits == "dst" else (src, dst)
            key = format_row_key("edge", (src, edge["rel"], dst))
            if key in self.refuted:
                continue
            holds = (src, edge["rel"], dst) in current and key not in self.stale
            if holds:
                self.keys[waiting, blocker] = key
            if waiting == nid:
                if holds:
                    before.append(blocker)
                else:
                    unsure += 1
            elif holds:
                after.append(waiting)
        self.seen[nid] = before, after, unsure
        return self.seen[nid]

    def attrs(self, nid: str) -> dict[str, Any]:
        self.of(nid)
        return json.loads(self.nodes.get(nid, {}).get("attrs_json") or "{}")

    def state(self, nid: str) -> str:
        return state_of(self.attrs(nid))

    def told(self, nid: str) -> dict[str, str]:
        attrs = self.attrs(nid)
        return {"id": nid, "key": str(attrs.get("ticket_key") or nid), "status": str(attrs.get("status") or ""), "state": state_of(attrs)}


def blocking_of(
    shown: KnowledgeStore, full: KnowledgeStore, pack: Pack, nid: str, refuted: Collection[str], stale: Collection[str],
    cite: Callable[[str], str], cited: Callable[[str], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Empty for a thing that waits for nothing and that nothing waits for."""
    links = _Links(shown, full, pack, refuted, stale)
    before, after, unsure = links.of(nid)
    if not (before or after or unsure):
        return {}
    def link(waiting: str, blocker: str) -> dict[str, Any]:
        """Where the relation is said. The service lists a link at both tickets: of two that were read, one that lacks it is old."""
        key = links.keys[waiting, blocker]
        told = {str(where.get("ticket_key")) for item in cited(key) if (where := json.loads(item["locator_json"])).get("link")}
        both = all(links.attrs(one).get("unit_id") for one in (waiting, blocker))
        return {"place": cite(key), **({"one_side": True} if both and len(told) == 1 else {})}

    chain = waits_for(nid, lambda one: links.of(one)[0], links.state)
    unsure = sum(links.of(one)[2] for one in {nid, *(n["id"] for n in chain if links.state(n["id"]) != DONE)})
    freed = freed_by(nid, after, lambda one: links.of(one)[0], links.state) if links.state(nid) != DONE else []
    return {
        "state": links.state(nid) if nid in links.nodes else NOT_DONE,
        "before": [{**node, **links.told(node["id"]), **link(node["of"], node["id"])} for node in chain],
        "after": [
            {**links.told(node["id"]), **link(node["id"], nid), "unsure": links.of(node["id"])[2],
             "also": [links.told(one) for one in node["also"]]} for node in freed
        ],
        "unsure": unsure,
    }
