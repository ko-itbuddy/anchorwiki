"""Relations that hold only if a binding does: a base address, a broker or a connection.

A tool drew them, but which source the address leads to was decided by a model or a person. The
grade of the relation stays; this says what it rests on, worked out from the rows and not stored.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import MODEL, TOOL_CHECKED, Rows
from gungye_wiki.domain.node_id import source_of
from gungye_wiki.domain.table_access import READ, WRITES
from gungye_wiki.domain.told import told
from gungye_wiki.domain.writer_rules import attrs_of

UNREVIEWED = "nobody"
_BASES = {"publishes": "mq:", "consumes": "mq:", **dict.fromkeys((READ, *WRITES), "db:")}
_DRAWN = ("confirmed", TOOL_CHECKED)

Address = dict[str, str]  # id, client, base, server, prefix, checked_by


def addresses(rows: Rows, by_person: Collection[str]) -> list[Address]:
    """Every binding of `rows` that no person confirmed."""
    found = []
    for node in rows.table("node"):
        if node["type"] != "binding" or f"node:{node['id']}" in by_person and node["confidence"] == "confirmed":
            continue
        found.append(address_of(node))
    return sorted(found, key=lambda a: a["id"])


def address_of(node: Mapping[str, Any]) -> Address:
    """What a binding says, and who checked it when no person did."""
    attrs = attrs_of(node)
    return {
        "id": str(node["id"]), "checked_by": MODEL if node["confidence"] == "confirmed" else UNREVIEWED,
        **{k: str(attrs.get(k) or "") for k in ("client", "base", "server", "prefix")},
    }


def base_kind(rel: str) -> str | None:
    """How the bases begin that join a relation of this kind, "" for a web address; None: no address joins it."""
    return "" if rel == "requests" else _BASES.get(rel)


def rests_on(edge: Mapping[str, Any], known: Iterable[Address]) -> list[dict[str, str]]:
    """The addresses that a relation of a tool may have been joined by, each with who checked it."""
    if edge.get("origin") != "extract" or edge.get("confidence") not in _DRAWN:
        return []
    return [{"id": one["id"], "checked_by": one["checked_by"]} for one in fitting(edge, known)]


def fitting(edge: Mapping[str, Any], known: Iterable[Address]) -> list[Address]:
    """The addresses that lead from the source of this relation to where it ends, whatever its grade."""
    from gungye_wiki.domain.route_map import split_path

    kind, dst = base_kind(str(edge["rel"])), str(edge["dst"])
    if kind is None:
        return []
    pair = source_of(str(edge["src"])), source_of(dst)
    path = () if kind else split_path(dst.partition("/")[2].partition(" ")[2])
    found = []
    for one in known:
        prefix = split_path(one["prefix"])
        fits = one["base"].startswith(kind) if kind else (
            not one["base"].startswith(tuple(_BASES.values())) and path[:len(prefix)] == prefix)
        if fits and (one["client"], one["server"]) == pair:
            found.append(one)
    return found


def address_note(edge: Mapping[str, Any]) -> str:
    """What is shown beside the relation; "" when it rests on nothing or a person confirmed it."""
    found = edge.get("rests_on") or []
    said = {MODEL: "reviewed by a model only", UNREVIEWED: "not reviewed"}
    return "".join(f" [address {said[x['checked_by']]}: {told(x['id'])}]" for x in found)
