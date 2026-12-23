"""Relations that hold only if a binding does: a base address, a broker or a connection.

A tool drew them, but which source the address leads to was decided by a model or a person. The
grade of the relation stays; this says what it rests on, worked out from the rows and not stored.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any

from kagkit.domain.model import MODEL, TOOL_CHECKED, Rows
from kagkit.domain.node_id import source_of
from kagkit.domain.route_map import split_path
from kagkit.domain.told import told
from kagkit.domain.writer_rules import attrs_of

UNREVIEWED = "nobody"
_BASES = {"publishes": "mq:", "consumes": "mq:", "reads": "db:", "writes": "db:"}
_DRAWN = ("confirmed", TOOL_CHECKED)

Address = dict[str, str]  # id, client, base, server, prefix, checked_by


def addresses(rows: Rows, by_person: Collection[str]) -> list[Address]:
    """Every binding of `rows` that no person confirmed."""
    found = []
    for node in rows.table("node"):
        if node["type"] != "binding" or f"node:{node['id']}" in by_person and node["confidence"] == "confirmed":
            continue
        attrs = attrs_of(node)
        found.append({
            "id": str(node["id"]), "checked_by": MODEL if node["confidence"] == "confirmed" else UNREVIEWED,
            **{k: str(attrs.get(k) or "") for k in ("client", "base", "server", "prefix")},
        })
    return sorted(found, key=lambda a: a["id"])


def rests_on(edge: Mapping[str, Any], known: Iterable[Address]) -> list[dict[str, str]]:
    """The addresses that a relation of a tool may have been joined by, each with who checked it."""
    if edge.get("origin") != "extract" or edge.get("confidence") not in _DRAWN:
        return []
    rel, src, dst = str(edge["rel"]), str(edge["src"]), str(edge["dst"])
    if rel != "requests" and rel not in _BASES:
        return []
    kind = _BASES.get(rel, "")
    pair = source_of(src), source_of(dst)
    path = split_path(dst.partition("/")[2].partition(" ")[2]) if rel == "requests" else ()
    found = []
    for one in known:
        prefix = split_path(one["prefix"])
        fits = one["base"].startswith(kind) if kind else (
            not one["base"].startswith(tuple(_BASES.values())) and path[:len(prefix)] == prefix)
        if fits and (one["client"], one["server"]) == pair:
            found.append({"id": one["id"], "checked_by": one["checked_by"]})
    return found


def address_note(edge: Mapping[str, Any]) -> str:
    """What is shown beside the relation; "" when it rests on nothing or a person confirmed it."""
    found = edge.get("rests_on") or []
    said = {MODEL: "reviewed by a model only", UNREVIEWED: "not reviewed"}
    return "".join(f" [address {said[x['checked_by']]}: {told(x['id'])}]" for x in found)
