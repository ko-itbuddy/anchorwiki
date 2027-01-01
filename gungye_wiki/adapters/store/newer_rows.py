"""Whether the database holds a row that an older gye cannot read, so that none is left to protect. Every question goes by an index."""

from __future__ import annotations

import sqlite3
from typing import Any

from gungye_wiki.adapters.store.models import MODELS
from gungye_wiki.adapters.store.opened import ask
from gungye_wiki.domain.older_readers import Newer


def holds_newer(conn: sqlite3.Connection, newer: Newer) -> bool:
    node: Any = MODELS["node"]
    edge: Any = MODELS["edge"]
    source: Any = MODELS["source"]
    evidence: Any = MODELS["evidence"]

    def found(query: Any) -> bool:
        return ask(conn, query.limit(1)).fetchone() is not None

    if found(node.select(node.uid).where(node.type.in_(sorted(newer.node_types)))):
        return True
    # a source of a newer kind is refused by an older pack, and so is all that cites it
    for one in ask(conn, source.select(source.uid).where(source.kind.in_(sorted(newer.source_kinds)))).fetchall():
        if found(evidence.select(evidence.uid).where(evidence.source == one[0])):
            return True
    for rel, start in sorted(newer.edges):
        wanted = [edge.rel == rel]
        if start:
            wanted.append(node.type == start)
            query = node.select(node.uid).join(edge, on=(edge.src == node.uid))
        else:  # by the type of where it ends: a function or a route, both found by `node_by_type`, then by `edge_by_dst`
            wanted.append(node.type.in_(_ENDS[rel]))
            query = node.select(node.uid).join(edge, on=(edge.dst == node.uid))
        if found(query.where(*wanted)):
            return True
    return False


_ENDS = {"joined": ("module", "class", "function"), "guards": ("route",)}
