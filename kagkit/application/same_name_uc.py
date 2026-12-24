"""Say at the functions an answer shows when their name has several definitions in the file."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from kagkit.application.index_uc import INDEX
from kagkit.domain.model import Rows, Source
from kagkit.domain.node_id import new_id
from kagkit.domain.pack_schema import Pack
from kagkit.domain.same_name import describe_definitions
from kagkit.domain.writer_rules import attrs_of
from kagkit.ports.protocols import EvidenceAdapter

SEVERAL = "several_definitions"


def names_with_several(
    ids: Collection[str], nodes: Mapping[str, Mapping[str, Any]], rows: Rows, pack: Pack, sources: Mapping[str, Source],
    adapters: Mapping[str, EvidenceAdapter], evidence: Mapping[str, list[dict[str, Any]]],
) -> tuple[dict[str, str], int]:
    """(node id -> the sentence, files that nobody looked into: no parser, too large, too deeply nested, or a commit that cannot be read).

    The files are read as the map read them, or as the row cites them when there is no map.
    """
    wanted: dict[tuple[str, str], dict[str, tuple[str, str, str]]] = {}
    maps: dict[str, dict[str, Any] | None] = {}  # source -> the row of its map; `get` walks all nodes, so once for each source
    for node_id in sorted(set(ids)):
        node = nodes.get(node_id)
        if node is None or node["type"] not in ("function", "class"):
            continue
        attrs = attrs_of(dict(node))
        cited = next(iter(evidence.get(f"node:{node_id}", ())), None)
        if cited is None or not attrs.get("path") or not attrs.get("symbol"):
            continue
        name = str(cited["source"])
        if name not in maps:
            maps[name] = rows.get("node", (new_id(INDEX, name, ""),))
        index = maps[name]
        commit = attrs_of(index).get("commit") if index else json.loads(cited["anchor_json"]).get("commit")
        if name in sources and commit:
            wanted.setdefault((name, str(commit)), {})[node_id] = (str(attrs["path"]), str(node["type"]), str(attrs["symbol"]))
    found: dict[str, str] = {}
    unread: set[tuple[str, str]] = set()
    for (name, commit), places in wanted.items():
        kind = pack.evidence_kinds.get(sources[name].kind)
        look = getattr(adapters.get(kind.adapter), "definitions", None) if kind else None
        if look is None:
            continue
        files = look(sources[name], commit, sorted({path for path, _, _ in places.values()}))
        for node_id, (path, *key) in places.items():
            if (inside := files.get(path)) is None:
                unread.add((name, path))
            elif said := describe_definitions(inside.get(tuple(key), ())):
                found[node_id] = said
    return found, len(unread)
