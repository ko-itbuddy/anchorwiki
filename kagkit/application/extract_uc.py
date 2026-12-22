"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from kagkit.application.locking import locks_dumps
from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.domain.chunking import chunk_design_units, chunk_law_articles, glob_matches
from kagkit.domain.design_unit import parse_unit_markdown, sanitize_unit_slug
from kagkit.domain.extraction import extract_code_file
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, Locator, Source, canonical_json
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.row_hash import compute_row_sha256, format_row_key
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS


@dataclass(frozen=True)
class ExtractOutcome:
    ok: bool
    exit_code: int
    nodes_written: int
    edges_written: int
    errors: list[str]
    refused: tuple[Refusal, ...] = ()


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


def _reconcile_confidence(
    table: str,
    existing_row: dict[str, object] | None,
    candidate_row: dict[str, object],
    old_ev_rows: list[dict[str, object]],
    new_ev_rows: list[dict[str, object]],
) -> str:
    """Keep `confirmed` only when row + evidence hash is strictly unchanged."""
    if existing_row is None or existing_row.get("confidence") != "confirmed":
        return "heuristic"
    old_sha = compute_row_sha256(table, existing_row, old_ev_rows)
    new_sha = compute_row_sha256(table, candidate_row, new_ev_rows)
    return "confirmed" if old_sha == new_sha else "heuristic"


def _code_namespace(src_name: str, rel_path: str, multi_code_sources: bool, dup_stems: set[str]) -> str:
    stem = rel_path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    parts: list[str] = []
    if multi_code_sources:
        parts.append(re.sub(r"[^A-Za-z0-9_-]+", "-", src_name).strip("-") or "src")
    if stem in dup_stems and "/" in rel_path.replace("\\", "/"):
        parent = rel_path.replace("\\", "/").rsplit("/", 1)[0]
        parts.append(re.sub(r"[^A-Za-z0-9_.-]+", "-", parent.replace("/", ".")).strip(".-"))
    return ".".join(p for p in parts if p)


@locks_dumps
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
    raw_edges: list[tuple[str, str, str, str, str, Locator, Anchor]] = []
    sym_to_node_ids: dict[str, set[str]] = {}
    sym_to_node_ids_by_source: dict[tuple[str, str], set[str]] = {}
    all_node_ids: set[str] = {n["id"] for n in working.table("node")}
    old_ev_by_key: dict[str, list[dict[str, object]]] = {}
    for ev_r in working.table("evidence"):
        old_ev_by_key.setdefault(str(ev_r["row_key"]), []).append(ev_r)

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
        sym_to_node_ids.setdefault(str(n["label"]), set()).add(str(n["id"]))

    code_sources = [
        raw
        for raw in sources
        if (pack.evidence_kinds.get(str(raw["kind"])).adapter if pack.evidence_kinds.get(str(raw["kind"])) else str(raw["kind"])) == "code"
    ]
    design_sources = [
        raw
        for raw in sources
        if (pack.evidence_kinds.get(str(raw["kind"])).adapter if pack.evidence_kinds.get(str(raw["kind"])) else str(raw["kind"])) == "design"
    ]
    multi_code_sources = len(code_sources) > 1
    multi_design_sources = len(design_sources) > 1
    emitted_design_ids: set[str] = set()

    matches = 0
    law_reg_by_act: dict[str, str] = {}
    law_pending_amends: list[tuple[str, str, str, str, Locator, Anchor]] = []
    for raw in sources:
        src = _resolve_source(raw, kb_dir, fs)
        kind_spec = pack.evidence_kinds.get(src.kind)
        adapter_name = kind_spec.adapter if kind_spec else src.kind
        if adapter_name == "law":
            vcs_law = vcs_by_kind.get("law") or vcs_by_kind.get("none")
            ad_law = evidence_adapters.get("law")
            if vcs_law is None or ad_law is None:
                continue
            for rel in vcs_law.list_files(src):
                if not rel.endswith((".md", ".txt")):
                    continue
                full = vcs_law.show(src, "", rel)
                lchunks = chunk_law_articles(src.name, rel, full)
                if not lchunks:
                    continue
                matches += 1
                act = str(lchunks[0].locator["act"])
                eff = str(lchunks[0].locator.get("effective_from", ""))
                ver = str(lchunks[0].locator.get("version", "v1"))
                slug = re.sub(r"[^a-zA-Z0-9가-힣_]+", "_", rel.rsplit(".", 1)[0]).strip("_")
                reg_id = f"reg.{slug}"
                law_reg_by_act[act] = reg_id
                first_loc = Locator(kind="law", data=dict(lchunks[0].locator))
                first_anc = ad_law.anchor(src, first_loc)
                if "regulation" in pack.node_types:
                    ex_reg = working.get("node", (reg_id,))
                    working.upsert(
                        "node",
                        {
                            "id": reg_id,
                            "type": "regulation",
                            "label": act,
                            "summary": f"{act} (effective_from {eff}, {ver})",
                            "attrs_json": canonical_json({"effective_from": eff, "owner_team": None}),
                            "origin": ex_reg["origin"] if ex_reg else "extract",
                            "confidence": ex_reg["confidence"] if ex_reg else "heuristic",
                        },
                    )
                    working.upsert(
                        "evidence",
                        {
                            "row_key": format_row_key("node", (reg_id,)),
                            "seq": 1,
                            "kind": src.kind,
                            "source": src.name,
                            "locator_json": first_loc.to_json(),
                            "anchor_json": first_anc.to_json(),
                        },
                    )
                    all_node_ids.add(reg_id)
                    nodes_added += 1

                am = re.search(r"amends\s*[:=]\s*(.+)", full)
                if am:
                    law_pending_amends.append((reg_id, am.group(1).strip(), src.name, src.kind, first_loc, first_anc))

                for ch in lchunks:
                    art = str(ch.locator["article"])
                    title = str(ch.locator.get("title", ""))
                    art_id = f"art.{slug}.{art}"
                    aloc = Locator(kind="law", data=dict(ch.locator))
                    aanc = ad_law.anchor(src, aloc)
                    if "article" in pack.node_types:
                        ex_art = working.get("node", (art_id,))
                        first_body_line = next(
                            (ln.strip() for ln in ch.text.splitlines()[1:] if ln.strip()),
                            title,
                        )
                        working.upsert(
                            "node",
                            {
                                "id": art_id,
                                "type": "article",
                                "label": f"{art} {title}".strip(),
                                "summary": f"{first_body_line} (effective_from {eff})",
                                "attrs_json": canonical_json({"number": art}),
                                "origin": ex_art["origin"] if ex_art else "extract",
                                "confidence": ex_art["confidence"] if ex_art else "heuristic",
                            },
                        )
                        working.upsert(
                            "evidence",
                            {
                                "row_key": format_row_key("node", (art_id,)),
                                "seq": 1,
                                "kind": src.kind,
                                "source": src.name,
                                "locator_json": aloc.to_json(),
                                "anchor_json": aanc.to_json(),
                            },
                        )
                        working.upsert(
                            "chunk_node",
                            {
                                "chunk_id": ch.chunk_id,
                                "node_id": art_id,
                                "origin": "extract",
                                "confidence": "heuristic",
                            },
                        )
                        if "contains" in pack.rels and "regulation" in pack.node_types:
                            ex_e = working.get("edge", (reg_id, "contains", art_id))
                            working.upsert(
                                "edge",
                                {
                                    "src": reg_id,
                                    "rel": "contains",
                                    "dst": art_id,
                                    "origin": ex_e["origin"] if ex_e else "extract",
                                    "confidence": ex_e["confidence"] if ex_e else "heuristic",
                                },
                            )
                            working.upsert(
                                "evidence",
                                {
                                    "row_key": format_row_key("edge", (reg_id, "contains", art_id)),
                                    "seq": 1,
                                    "kind": src.kind,
                                    "source": src.name,
                                    "locator_json": aloc.to_json(),
                                    "anchor_json": aanc.to_json(),
                                },
                            )
                            edges_added += 1
                        all_node_ids.add(art_id)
                        nodes_added += 1
            continue
        if adapter_name == "design":
            vcs_des = vcs_by_kind.get("design") or vcs_by_kind.get("none")
            ad_des = evidence_adapters.get("design")
            if vcs_des is None or ad_des is None:
                continue
            unit_to_node_id: dict[str, str] = {}
            pending_parent_edges: list[tuple[str, str, str, str, Locator, Anchor]] = []
            for rel in vcs_des.list_files(src):
                if not rel.endswith(".unit.md"):
                    continue
                full = vcs_des.show(src, "", rel)
                dchunks = chunk_design_units(src.name, rel, full)
                if not dchunks:
                    continue
                fallback_id = rel.rsplit("/", 1)[-1].split(".", 1)[0]
                spec = parse_unit_markdown(full, fallback_unit_id=fallback_id)
                if spec.unit_kind == "component" and "component" in pack.node_types:
                    preferred_type = "component"
                elif spec.unit_kind == "page" and "page" in pack.node_types:
                    preferred_type = "page"
                elif spec.unit_kind == "ticket" and "ticket" in pack.node_types:
                    preferred_type = "ticket"
                elif "screen" in pack.node_types:
                    preferred_type = "screen"
                elif "page" in pack.node_types:
                    preferred_type = "page"
                elif "ticket" in pack.node_types:
                    preferred_type = "ticket"
                else:
                    continue
                ntype = preferred_type
                slug = sanitize_unit_slug(spec.unit_id)
                nid = f"{ntype}.{slug}"
                if multi_design_sources and nid in emitted_design_ids:
                    nid = f"{ntype}.{sanitize_unit_slug(src.name)}.{slug}"
                emitted_design_ids.add(nid)
                matches += 1
                loc = Locator(kind="design", data=dict(dchunks[0].locator))
                anc = ad_des.anchor(src, loc)
                tspec = pack.node_types[ntype]
                attr_pool: dict[str, object] = {
                    "unit_id": spec.unit_id,
                    "origin_url": spec.origin_url or None,
                    "file_key": spec.file_key or None,
                    "node_id": spec.node_id or None,
                    "page_id": spec.page_id or None,
                    "ticket_key": spec.ticket_key or None,
                    "status": spec.ticket_status or None,
                    "width": spec.image_width if spec.image_width > 0 else None,
                    "height": spec.image_height if spec.image_height > 0 else None,
                    "unit_kind": spec.unit_kind,
                    "version": spec.version,
                }
                attrs: dict[str, object] = {}
                for fname, fspec in tspec.fields.items():
                    if fname in attr_pool:
                        val = attr_pool[fname]
                        if val is None and fspec.required:
                            val = "" if fspec.field_type == "text" else 0
                        attrs[fname] = val
                    elif fspec.required:
                        attrs[fname] = "" if fspec.field_type == "text" else 0
                first_body_line = next(
                    (ln.strip() for ln in spec.body.splitlines() if ln.strip()),
                    spec.title,
                )
                ex_node = working.get("node", (nid,))
                working.upsert(
                    "node",
                    {
                        "id": nid,
                        "type": ntype,
                        "label": spec.title,
                        "summary": first_body_line,
                        "attrs_json": canonical_json(attrs),
                        "origin": ex_node["origin"] if ex_node else "extract",
                        "confidence": ex_node["confidence"] if ex_node else "heuristic",
                    },
                )
                working.upsert(
                    "evidence",
                    {
                        "row_key": format_row_key("node", (nid,)),
                        "seq": 1,
                        "kind": src.kind,
                        "source": src.name,
                        "locator_json": loc.to_json(),
                        "anchor_json": anc.to_json(),
                    },
                )
                working.upsert(
                    "chunk_node",
                    {
                        "chunk_id": dchunks[0].chunk_id,
                        "node_id": nid,
                        "origin": "extract",
                        "confidence": "heuristic",
                    },
                )
                all_node_ids.add(nid)
                unit_to_node_id[spec.unit_id] = nid
                nodes_added += 1
                for kw in spec.keywords:
                    kw_low = kw.lower()
                    existing_concept = next(
                        (
                            c
                            for c in working.table("concept")
                            if c["key"] == kw_low or str(c["phrase"]).lower() == kw_low
                        ),
                        None,
                    )
                    if existing_concept is not None:
                        ckey = str(existing_concept["key"])
                    else:
                        try:
                            kw_slug = sanitize_unit_slug(kw).lower()
                        except ValueError:
                            kw_slug = hashlib.sha256(kw_low.encode("utf-8")).hexdigest()[:12]
                        ckey = f"kw.{kw_slug}"
                        working.upsert(
                            "concept",
                            {"key": ckey, "phrase": kw, "confidence": "heuristic"},
                        )
                    ex_term = working.get("term", (kw_low, ckey))
                    working.upsert(
                        "term",
                        {
                            "term": kw_low,
                            "concept": ckey,
                            "origin": ex_term["origin"] if ex_term else "extract",
                            "evidence": f"{src.name}:{rel}",
                            "confidence": ex_term["confidence"] if ex_term else "heuristic",
                        },
                    )
                    ex_nc = working.get("node_concept", (nid, ckey))
                    working.upsert(
                        "node_concept",
                        {
                            "node_id": nid,
                            "concept": ckey,
                            "evidence": f"{src.name}:{rel}",
                            "confidence": ex_nc["confidence"] if ex_nc else "heuristic",
                        },
                    )
                if spec.parent_unit_id.strip():
                    pending_parent_edges.append(
                        (spec.parent_unit_id.strip(), nid, ntype, src.name, loc, anc)
                    )

            for parent_uid, child_nid, child_ntype, sname, eloc, eanc in pending_parent_edges:
                parent_nid = unit_to_node_id.get(parent_uid)
                if not parent_nid or parent_nid == child_nid:
                    continue
                parent_node = working.get("node", (parent_nid,))
                if parent_node is None:
                    continue
                chosen_rel = ""
                for candidate_rel in ("contains", "uses_component"):
                    rspec = pack.rels.get(candidate_rel)
                    if (
                        rspec is not None
                        and parent_node["type"] in rspec.src
                        and child_ntype in rspec.dst
                    ):
                        chosen_rel = candidate_rel
                        break
                if not chosen_rel:
                    continue
                ex_e = working.get("edge", (parent_nid, chosen_rel, child_nid))
                working.upsert(
                    "edge",
                    {
                        "src": parent_nid,
                        "rel": chosen_rel,
                        "dst": child_nid,
                        "origin": ex_e["origin"] if ex_e else "extract",
                        "confidence": ex_e["confidence"] if ex_e else "heuristic",
                    },
                )
                working.upsert(
                    "evidence",
                    {
                        "row_key": format_row_key("edge", (parent_nid, chosen_rel, child_nid)),
                        "seq": 1,
                        "kind": src.kind,
                        "source": sname,
                        "locator_json": eloc.to_json(),
                        "anchor_json": eanc.to_json(),
                    },
                )
                edges_added += 1
            continue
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
        matched_rels = [
            rel
            for rel in vcs.list_files(src, sha)
            if any(glob_matches(rel, g) for g in code_globs)
        ]
        stem_counts: dict[str, int] = {}
        for rel in matched_rels:
            st = rel.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
            stem_counts[st] = stem_counts.get(st, 0) + 1
        dup_stems = {st for st, cnt in stem_counts.items() if cnt > 1}

        for rel in matched_rels:
            text = vcs.show(src, sha, rel)
            ns = _code_namespace(src.name, rel, multi_code_sources, dup_stems)
            mod_sym, syms, file_raw_edges = extract_code_file(
                rel, text, pack.extractors, namespace=ns
            )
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
                anc = adapter.anchor(src, Locator(kind="code", data={**loc.data, "commit": sha}))
                existing_node = working.get("node", (item.node_id,))
                origin = existing_node["origin"] if existing_node else "extract"
                rk = format_row_key("node", (item.node_id,))
                new_ev_row = {
                    "row_key": rk,
                    "seq": 1,
                    "kind": src.kind,
                    "source": src.name,
                    "locator_json": loc.to_json(),
                    "anchor_json": anc.to_json(),
                }
                cand_node = {
                    "id": item.node_id,
                    "type": item.node_type,
                    "label": item.label,
                    "summary": item.summary,
                    "attrs_json": canonical_json(item.attrs),
                    "origin": origin,
                    "confidence": existing_node["confidence"] if existing_node else "heuristic",
                }
                cand_node["confidence"] = _reconcile_confidence(
                    "node",
                    existing_node,
                    cand_node,
                    old_ev_by_key.get(rk, []),
                    [new_ev_row],
                )
                working.upsert("node", cand_node)
                working.upsert("evidence", new_ev_row)
                all_node_ids.add(item.node_id)
                sym_to_node_ids.setdefault(item.symbol, set()).add(item.node_id)
                sym_to_node_ids_by_source.setdefault((src.name, item.symbol), set()).add(item.node_id)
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
            mod_anc = adapter.anchor(src, Locator(kind="code", data={**mod_loc.data, "commit": sha}))
            for src_id, rel_name, target in file_raw_edges:
                raw_edges.append((src_id, rel_name, target, src.name, src.kind, mod_loc, mod_anc))

    if matches == 0 or nodes_added == 0:
        return ExtractOutcome(
            ok=False,
            exit_code=1,
            nodes_written=0,
            edges_written=0,
            errors=[
                "empty input: zero extractor matches (expected for docs-only sources; "
                "use ingest.py for chunks and record.py to record facts)"
            ],
        )

    # Pass 2a: resolve cross-source law amends edges using actual source kind.
    for src_reg, target_act, sname, skind, aloc, aanc in law_pending_amends:
        dst_reg = law_reg_by_act.get(target_act)
        if dst_reg and dst_reg != src_reg and "amends" in pack.rels:
            ex_e = working.get("edge", (src_reg, "amends", dst_reg))
            working.upsert(
                "edge",
                {
                    "src": src_reg,
                    "rel": "amends",
                    "dst": dst_reg,
                    "origin": ex_e["origin"] if ex_e else "extract",
                    "confidence": ex_e["confidence"] if ex_e else "heuristic",
                },
            )
            working.upsert(
                "evidence",
                {
                    "row_key": format_row_key("edge", (src_reg, "amends", dst_reg)),
                    "seq": 1,
                    "kind": skind,
                    "source": sname,
                    "locator_json": aloc.to_json(),
                    "anchor_json": aanc.to_json(),
                },
            )
            edges_added += 1

    # Pass 2b: resolve raw code edges (prefer same-source unique match; skip ambiguous targets).
    for src_id, rel_name, target, src_name, src_kind, mod_loc, mod_anc in raw_edges:
        dst_id: str | None = None
        if target in all_node_ids:
            dst_id = target
        else:
            local_cands = sym_to_node_ids_by_source.get((src_name, target), set())
            if len(local_cands) == 1:
                dst_id = next(iter(local_cands))
            elif len(local_cands) == 0:
                global_cands = sym_to_node_ids.get(target, set())
                if len(global_cands) == 1:
                    dst_id = next(iter(global_cands))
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
        rk = format_row_key("edge", (src_id, rel_name, dst_id))
        new_ev_row = {
            "row_key": rk,
            "seq": 1,
            "kind": src_kind,
            "source": src_name,
            "locator_json": mod_loc.to_json(),
            "anchor_json": mod_anc.to_json(),
        }
        cand_edge = {
            "src": src_id,
            "rel": rel_name,
            "dst": dst_id,
            "origin": existing_edge["origin"] if existing_edge else "extract",
            "confidence": existing_edge["confidence"] if existing_edge else "heuristic",
        }
        cand_edge["confidence"] = _reconcile_confidence(
            "edge",
            existing_edge,
            cand_edge,
            old_ev_by_key.get(rk, []),
            [new_ev_row],
        )
        working.upsert("edge", cand_edge)
        working.upsert("evidence", new_ev_row)
        edges_added += 1

    refused = codec.write(dump_dir, working)
    return ExtractOutcome(
        ok=True,
        exit_code=0,
        nodes_written=nodes_added,
        edges_written=edges_added,
        errors=[],
        refused=refused,
    )
