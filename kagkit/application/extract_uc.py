"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import json
from dataclasses import dataclass

from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.domain.chunking import glob_matches
from kagkit.domain.extraction import extract_code_file
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, Locator, Source, canonical_json
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import format_row_key
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS


@dataclass(frozen=True)
class ExtractOutcome:
    ok: bool
    exit_code: int
    nodes_written: int
    edges_written: int
    errors: list[str]


def _resolve_source(raw: dict[str, object], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
        settings_json=str(raw["settings_json"]),
    )


def extract_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    source_filter: str | None = None,
) -> ExtractOutcome:
    rows = codec.read(dump_dir)
    sources = rows.table("source")
    if source_filter:
        sources = [s for s in sources if s["name"] == source_filter]
    if not sources:
        return ExtractOutcome(
            ok=False, exit_code=1, nodes_written=0, edges_written=0, errors=["empty input: zero sources"]
        )

    # Enforce fetch freshness rule (§9).
    stamp = load_fetch_stamp(fs, kb_dir)
    fresh = require_fresh_fetch([s["name"] for s in sources], stamp, clock.now())
    if not fresh.ok:
        return ExtractOutcome(
            ok=False,
            exit_code=fresh.exit_code,
            nodes_written=0,
            edges_written=0,
            errors=[fresh.message],
        )

    working = rows.copy()
    nodes_added = 0
    edges_added = 0
    raw_edges: list[tuple[str, str, str, str, Locator, Anchor]] = []
    sym_to_node_id: dict[str, str] = {}
    all_node_ids: set[str] = {n["id"] for n in working.table("node")}
    chunk_by_source_loc: dict[tuple[str, str, str], str] = {}
    for ch in working.table("chunk"):
        try:
            cloc = json.loads(ch["locator_json"])
        except ValueError:
            continue
        p = str(cloc.get("path", ""))
        sym = str(cloc.get("symbol", ""))
        if p and sym:
            chunk_by_source_loc[(ch["source"], p, sym)] = ch["chunk_id"]

    # Map existing code nodes.
    for n in working.table("node"):
        sym_to_node_id[n["label"]] = n["id"]

    matches = 0
    for raw in sources:
        src = _resolve_source(raw, kb_dir, fs)
        kind_spec = pack.evidence_kinds.get(src.kind)
        adapter_name = kind_spec.adapter if kind_spec else src.kind
        if adapter_name != "code":
            continue
        vcs = vcs_by_kind.get("code")
        adapter = evidence_adapters.get("code")
        if vcs is None or adapter is None:
            continue

        code_globs = [
            g for r in pack.extractors if r.source_kind == "code" for g in r.globs
        ]
        if not code_globs:
            continue

        sha = vcs.head(src)
        for rel in vcs.list_files(src, sha):
            if not any(glob_matches(rel, g) for g in code_globs):
                continue
            text = vcs.show(src, sha, rel)
            mod_sym, syms, file_raw_edges = extract_code_file(rel, text, pack.extractors)
            if not syms and not mod_sym:
                continue
            matches += 1

            for item in [mod_sym, *syms]:
                if item.node_type not in pack.node_types:
                    continue
                loc = Locator(
                    kind="code",
                    data={
                        "path": item.rel_path,
                        "line": item.line,
                        "line_end": item.line_end,
                        "symbol": item.symbol,
                    },
                )
                anc = adapter.anchor(src, loc)
                # Preserve existing confirmed status if already reviewed and unchanged.
                existing_node = working.get("node", (item.node_id,))
                origin = existing_node["origin"] if existing_node else "extract"
                confidence = existing_node["confidence"] if existing_node else "heuristic"
                working.upsert(
                    "node",
                    {
                        "id": item.node_id,
                        "type": item.node_type,
                        "label": item.label,
                        "summary": item.summary,
                        "attrs_json": canonical_json(item.attrs),
                        "origin": origin,
                        "confidence": confidence,
                    },
                )
                rk = format_row_key("node", (item.node_id,))
                working.upsert(
                    "evidence",
                    {
                        "row_key": rk,
                        "seq": 1,
                        "kind": src.kind,
                        "source": src.name,
                        "locator_json": loc.to_json(),
                        "anchor_json": anc.to_json(),
                    },
                )
                all_node_ids.add(item.node_id)
                sym_to_node_id[item.symbol] = item.node_id
                nodes_added += 1

                # Link chunk_node if matching chunk exists.
                cid = chunk_by_source_loc.get((src.name, item.rel_path, item.symbol))
                if cid:
                    working.upsert(
                        "chunk_node",
                        {
                            "chunk_id": cid,
                            "node_id": item.node_id,
                            "origin": "extract",
                            "confidence": "heuristic",
                        },
                    )

            mod_loc = Locator(
                kind="code",
                data={"path": mod_sym.rel_path, "line": 1, "line_end": mod_sym.line_end, "symbol": mod_sym.symbol},
            )
            mod_anc = adapter.anchor(src, mod_loc)
            for src_id, rel_name, target in file_raw_edges:
                raw_edges.append((src_id, rel_name, target, src.name, mod_loc, mod_anc))

    if matches == 0 or nodes_added == 0:
        return ExtractOutcome(
            ok=False,
            exit_code=1,
            nodes_written=0,
            edges_written=0,
            errors=["empty input: zero extractor matches"],
        )

    # Pass 2: resolve raw edges against extracted nodes and pack relations.
    for src_id, rel_name, target, src_name, mod_loc, mod_anc in raw_edges:
        dst_id = target if target in all_node_ids else sym_to_node_id.get(target)
        if not dst_id or dst_id == src_id:
            continue
        rspec = pack.rels.get(rel_name)
        src_node = working.get("node", (src_id,))
        dst_node = working.get("node", (dst_id,))
        if rspec is None or src_node is None or dst_node is None:
            continue
        if src_node["type"] not in rspec.src or dst_node["type"] not in rspec.dst:
            continue
        existing_edge = working.get("edge", (src_id, rel_name, dst_id))
        working.upsert(
            "edge",
            {
                "src": src_id,
                "rel": rel_name,
                "dst": dst_id,
                "origin": existing_edge["origin"] if existing_edge else "extract",
                "confidence": existing_edge["confidence"] if existing_edge else "heuristic",
            },
        )
        rk = format_row_key("edge", (src_id, rel_name, dst_id))
        working.upsert(
            "evidence",
            {
                "row_key": rk,
                "seq": 1,
                "kind": "code",
                "source": src_name,
                "locator_json": mod_loc.to_json(),
                "anchor_json": mod_anc.to_json(),
            },
        )
        edges_added += 1

    codec.write(dump_dir, working)
    return ExtractOutcome(
        ok=True,
        exit_code=0,
        nodes_written=nodes_added,
        edges_written=edges_added,
        errors=[],
    )
