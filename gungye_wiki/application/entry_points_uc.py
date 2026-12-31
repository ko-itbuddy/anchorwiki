"""Collect checked evidence for the three layers of a named relation answer."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from gungye_wiki.application.relations_uc import edge_key
from gungye_wiki.domain.entry_points import INCOMING, KINDS, OUTGOING, Edge, Walk, fit_paths, key_of, path_grade, seed_kinds, upstream
from gungye_wiki.domain.filters import Condition, Where
from gungye_wiki.domain.node_id import new_id, place_of
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.screen_titles import buttons_of, titles_of
from gungye_wiki.domain.writer_rules import GAP, OPEN
from gungye_wiki.ports.protocols import KnowledgeStore


def _location(proof: Mapping[str, Any]) -> tuple[str, str, int]:
    at = json.loads(proof["locator_json"])
    return str(proof["source"]), str(at.get("path") or ""), int(at.get("line_start") or at.get("line") or 0)


def _locations(proofs: Iterable[Mapping[str, Any]]) -> set[tuple[str, str, int]]:
    return {where for proof in proofs if (where := _location(proof))[1]}


def _open_gaps(store: KnowledgeStore, locations: set[tuple[str, str, int]]) -> list[dict[str, str]]:
    files = {(source, path) for source, path, _ in locations}
    if not files:
        return []
    gaps = store.matching(Where(types=(GAP,), conditions=(Condition("state", "=", (OPEN,), (GAP,)),)))
    evidence = store.evidence_of([f"node:{node}" for node in sorted(gaps)]) if gaps else {}
    return [
        {"source": source, "place": f"{path}:{line}"}
        for source, path, line in sorted(_locations(proof for rows in evidence.values() for proof in rows))
        if (source, path) in files and line
    ]


def _screen_modules(store: KnowledgeStore, nodes: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    modules = {
        node: new_id("module", site[1], site[2])
        for node in nodes if (site := place_of(node)) and site[3]
    }
    missing = sorted(set(modules.values()) - nodes.keys())
    files = nodes | {str(row["id"]): row for row in store.neighbours(missing, depth=0)[0]} if missing else nodes
    screens = {
        node: row for node, row in files.items()
        if row.get("type") == "module" and (titles_of(row) or buttons_of(row))
    }
    return screens | {node: screens[module] for node, module in modules.items() if module in screens}


def _entries(
    walk: Walk, nodes: dict[str, dict[str, Any]], screens: dict[str, dict[str, Any]],
    proof: Mapping[str, Sequence[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    for node, path in walk.paths.items():
        row = nodes.get(node, {})
        kind = KINDS.get(str(row.get("type")))
        if not kind and node in screens:
            row, kind = screens[node], "screen"
        if not path or not kind or row["id"] in entries:
            continue
        hops = [_shown_hop(hop.edge, hop.end, proof.get(edge_key(hop.edge), [])) for hop in path]
        entries[row["id"]] = {"id": row["id"], "label": row["label"], "kind": kind, "confidence": path_grade(path), "path": hops}
    return list(entries.values())


def relation_layers(
    store: KnowledgeStore, relations: Sequence[Mapping[str, Any]], budget: int,
) -> tuple[dict[str, Any], set[tuple[str, str, str]], int]:
    targets = {
        str(one["id"]): seed_kinds(one.get("asked_incoming", ()))
        for one in relations if not one.get("not_current") and "inside" not in one
    }
    if not relations:
        return {}, set(), 0
    direct = store.edges_of(list(targets)) if targets else []
    keys = {key_of(edge) for edge in direct}

    def adjacent(nodes: list[str]) -> list[dict[str, Any]]:
        return sorted(
            store.edges_of(nodes, INCOMING, "in") + store.edges_of(nodes, OUTGOING, "out"),
            key=key_of,
        )

    walk = upstream(targets, sorted(direct, key=key_of), adjacent)
    nodes = {str(n["id"]): n for n in store.neighbours(list(walk.paths), depth=0)[0]} if walk.paths else {}
    screens = _screen_modules(store, nodes)
    walked = {edge_key(hop.edge) for path in walk.paths.values() for hop in path}
    visited = nodes.keys() | {str(screen["id"]) for screen in screens.values()}
    proof = store.evidence_of([*sorted(walked), *(f"node:{node}" for node in sorted(visited))]) if visited else {}
    entries = _entries(walk, nodes, screens, proof)
    shown, used = fit_paths(entries, keys, budget)
    gaps = _open_gaps(store, _locations(row for rows in proof.values() for row in rows))
    direct_by_kind: dict[str, int] = {}
    for _, rel, _ in sorted(keys):
        direct_by_kind[rel] = direct_by_kind.get(rel, 0) + 1
    summary = {
        "direct": len(keys), "apis": sum(e["kind"] == "api" for e in entries),
        "screens": sum(e["kind"] == "screen" for e in entries), "unknowns": len(gaps) + len(walk.stopped),
    }
    report = {"summary": summary, "direct_by_kind": direct_by_kind, "entry_points": shown,
              "entry_points_left_out": len(entries) - len(shown), "open_gaps": gaps, "step_cap_stopped": walk.stopped}
    return mask_tree(report), keys, used


def _shown_hop(edge: Edge, end: str, proof: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    src, rel, dst = key_of(edge)
    return {"src": src, "rel": rel, "dst": dst, "upstream": end, "confidence": edge.get("confidence"),
            "places": [f"{source}:{path}:{line}" for source, path, line in sorted(_locations(proof)) if line]}
