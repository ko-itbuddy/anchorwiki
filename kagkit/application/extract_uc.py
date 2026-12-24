"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection
from dataclasses import dataclass

from kagkit.application.code_rows import CodeRows, extract_code_rows
from kagkit.application.index_uc import INDEX, calls_are_mapped, index_row
from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.locking import locks_dumps
from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.application.migrate_uc import listed_held, listed_reviews
from kagkit.application.misread import drop_misread
from kagkit.application.shown_parts import Shown, link_parts
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.chunking import chunk_design_units, chunk_law_articles
from kagkit.domain.design_unit import parse_unit_markdown, sanitize_unit_slug
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, Locator, Source, canonical_json
from kagkit.domain.node_id import pending_old_ids
from kagkit.domain.not_seen import why_unreadable
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.row_hash import format_row_key
from kagkit.ports.protocols import (
    Clock,
    CodeAnalyzer,
    DumpCodec,
    EvidenceAdapter,
    VersionControl,
    WorkspaceFS,
)


@dataclass(frozen=True)
class ExtractOutcome:
    ok: bool
    exit_code: int
    nodes_written: int
    edges_written: int
    errors: list[str]
    refused: tuple[Refusal, ...] = ()
    unresolved: int = 0
    redefined: int = 0
    unparsed: tuple[str, ...] = ()
    downgraded: tuple[str, ...] = ()
    stranded: tuple[str, ...] = ()
    dropped: tuple[str, ...] = ()  # rows an earlier version drew from the wrong file
    unread: tuple[tuple[str, str, str], ...] = ()  # source, file and why it cannot be read; its rows stay
    parts_not_stored: tuple[tuple[str, str], ...] = ()  # (screen, "<file>/<node>") of a component that it shows
    nothing_matched: bool = False  # no rule of the pack reads anything in these sources


@locks_dumps
def extract_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    analyzers: dict[str, CodeAnalyzer],
    kb_dir: str,
    dump_dir: str,
    source_filter: str | Collection[str] | None = None,
) -> ExtractOutcome:
    rows = codec.read(dump_dir)
    sources = own_sources(rows.table("source"))
    if source_filter:
        names = {source_filter} if isinstance(source_filter, str) else source_filter
        sources = [s for s in sources if s["name"] in names]
    if not sources:
        return ExtractOutcome(
            ok=False, exit_code=1, nodes_written=0, edges_written=0, errors=["empty input: zero sources"]
        )

    # Enforce fetch freshness rule (§9).
    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    fresh = require_fresh_fetch([s["name"] for s in sources], stamp, clock.now())
    if not fresh.ok:
        return ExtractOutcome(
            ok=False,
            exit_code=fresh.exit_code,
            nodes_written=0,
            edges_written=0,
            errors=[fresh.message],
        )

    stray, _ = pending_old_ids(rows, pack, listed_held(fs, kb_dir), listed_reviews(fs, kb_dir))
    if stray:
        return ExtractOutcome(
            ok=False,
            exit_code=1,
            nodes_written=0,
            edges_written=0,
            errors=[
                f"{len(stray)} pre-0.2.0 id(s) need migrating, e.g. {', '.join(stray[:3])}; "
                "run: uv run scripts/migrate.py --ids --apply --kb <dir>"
            ],
        )

    working = rows.copy()
    nodes_added = 0
    edges_added = 0
    all_code_sources: list[Source] = []

    design_sources = [
        raw
        for raw in sources
        if (pack.evidence_kinds.get(str(raw["kind"])).adapter if pack.evidence_kinds.get(str(raw["kind"])) else str(raw["kind"])) == "design"
    ]
    multi_design_sources = len(design_sources) > 1
    emitted_design_ids: set[str] = set()

    unread: list[tuple[str, str, str]] = []

    def text_of(vcs: VersionControl, src: Source, rel: str) -> str | None:
        try:
            return vcs.show(src, "", rel)
        except (OSError, RuntimeError, ValueError) as exc:
            unread.append((src.name, rel, why_unreadable(exc)))
            return None

    matches = 0
    law_reg_by_act: dict[str, str] = {}
    law_pending_amends: list[tuple[str, str, str, str, Locator, Anchor]] = []
    shown_parts: dict[str, Shown] = {}
    for raw in sources:
        src = resolve_source(raw, kb_dir, fs)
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
                if (full := text_of(vcs_law, src, rel)) is None:
                    continue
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
                if (full := text_of(vcs_des, src, rel)) is None:
                    continue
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
                unit_to_node_id[spec.unit_id] = nid
                shown_parts[nid] = Shown(spec.file_key, spec.parts)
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
                        and rspec.allows(parent_node["type"], child_ntype)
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
        if adapter_name == "code":
            all_code_sources.append(src)

    code = CodeRows()
    dropped: list[str] = []
    vcs, adapter = vcs_by_kind.get("code"), evidence_adapters.get("code")
    if all_code_sources and vcs is not None and adapter is not None:
        mapped = frozenset(s.name for s in all_code_sources if calls_are_mapped(working, vcs, s, vcs.head(s)))
        code = extract_code_rows(working, pack, all_code_sources, vcs, adapter, analyzers, mapped=mapped)
        if INDEX in pack.node_types:
            for read in code.read:
                working.upsert(
                    "node", index_row(working, vcs, read.source, read.commit, read.analyzers, read.coverage)
                )
        dropped = drop_misread(working, vcs, all_code_sources, code.made, pack)
        matches += code.parsed
        nodes_added += code.nodes
        edges_added += code.edges

    if matches == 0 or nodes_added == 0:
        kinds = {spec.adapter if (spec := pack.evidence_kinds.get(str(raw["kind"]))) else str(raw["kind"]) for raw in sources}
        gives_rows = bool(kinds & {"code", "law", "design"})
        return ExtractOutcome(
            ok=not gives_rows,
            exit_code=int(gives_rows),
            nodes_written=0,
            edges_written=0,
            errors=["empty input: zero extractor matches; ingest.py stores the passages, and record.py records facts"] if gives_rows and not unread else [],
            unread=tuple(unread),
            nothing_matched=True,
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

    shown = link_parts(working, pack, shown_parts)
    edges_added += shown.linked
    working = keep_stored_anchors(rows, working, {s.name: s for s in all_code_sources}, vcs)
    refused = codec.write(dump_dir, working)
    return ExtractOutcome(
        ok=True,
        exit_code=0,
        nodes_written=nodes_added,
        edges_written=edges_added,
        errors=[],
        refused=refused,
        unresolved=code.unresolved,
        redefined=code.redefined,
        unparsed=tuple(code.unparsed),
        downgraded=tuple(code.downgraded),
        stranded=tuple(code.stranded),
        dropped=tuple(dropped),
        unread=tuple(unread),
        parts_not_stored=shown.not_stored,
    )
