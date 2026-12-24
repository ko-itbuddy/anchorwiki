"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Iterable, Mapping
from typing import Any
from dataclasses import dataclass, field

from kagkit.application.code_rows import CodeRows, extract_code_rows
from kagkit.application.documents_uc import draw_documents
from kagkit.application.index_uc import INDEX, calls_are_mapped, index_row
from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.locking import locks_dumps
from kagkit.application.fetch_uc import all_rows, load_fetch_stamp
from kagkit.application.migrate_uc import listed_held, listed_reviews
from kagkit.application.misread import drop_misread
from kagkit.application.shown_parts import Shown, link_parts
from kagkit.application.sources import own_sources, resolve_source
from kagkit.application.unit_links_uc import Said, link_units
from kagkit.domain.chunking import RawChunk, chunk_design_units, chunk_law_articles
from kagkit.domain.design_unit import parse_unit_markdown, sanitize_unit_slug
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, Locator, Rows, Source, canonical_json
from kagkit.domain.node_id import pending_old_ids
from kagkit.domain.not_seen import why_unreadable
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.unit_links import links_by_line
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
    dropped: tuple[str, ...] = ()  # rows that were drawn from the wrong file
    unread: tuple[tuple[str, str, str], ...] = ()  # source, file and why it cannot be read; its rows stay
    parts_not_stored: tuple[tuple[str, str], ...] = ()  # (screen, "<file>/<node>") of a component that it shows
    nothing_matched: bool = False  # no rule of the pack reads anything in these sources
    without_code: Mapping[str, str] = field(default_factory=dict)  # code sources with nothing to extract -> a code file, when the pack takes none
    tables_only: tuple[str, ...] = ()  # the same, and the map reads their table definitions


def _draw(working: Rows, table: str, row: dict[str, Any], kind: str, source: str, where: Locator, anchor: Anchor) -> None:
    """A row that the tool read, with the place it stands on.

    A row that a hand wrote stays, and so does its evidence: with the new hash, a sentence about the old
    original would look as if it told of the new one.
    """
    key = row_key_for_row(table, row)
    stored = working.get(table, tuple(key.split(":", 1)[1].split("|")))
    if stored is not None and stored["origin"] != "extract":
        return
    working.upsert(table, {**row, "origin": "extract", "confidence": stored["confidence"] if stored else "heuristic"})
    working.upsert("evidence", {
        "row_key": key, "seq": 1, "kind": kind, "source": source, "locator_json": where.to_json(), "anchor_json": anchor.to_json()})


def _drop_unsaid(working: Rows, said: dict[tuple[str, str], set[str]]) -> None:
    """Take away the links that a unit file wrote and no longer names. What somebody confirmed or reviewed stays."""
    reviewed = {str(review["row_key"]) for review in working.table("review")}
    links = working.table("node_concept")
    kept = [
        link for link in links
        if (named := said.get((link["node_id"], link["evidence"]))) is None
        or link["concept"] in named
        or link["confidence"] != "heuristic"
        or row_key_for_row("node_concept", link) in reviewed
    ]
    if len(kept) != len(links):
        working.set_table("node_concept", kept)


def _concept_names(rows: Rows) -> dict[str, set[str]]:
    """Key or lower-case phrase -> the keys of the concepts that answer to it."""
    names: dict[str, set[str]] = {}
    for concept in rows.table("concept"):
        for name in (str(concept["key"]), str(concept["phrase"]).lower()):
            names.setdefault(name, set()).add(str(concept["key"]))
    return names


def _stored(codec: DumpCodec, dump_dir: str, rows: Rows) -> tuple[Refusal, ...]:
    """`rows` become the rows of the KB. Returns those that a guard left out."""
    with codec.change(dump_dir) as unit:
        unit.become(rows)
        return unit.keep()


def _has_text(passages: Collection[str], cut: Iterable[RawChunk], source: str, file: str, unread: list[tuple[str, str, str]]) -> bool:
    """Whether the passages that rows of this file link to are stored; else the file goes to `unread` with what to run."""
    if all(chunk.chunk_id in passages for chunk in cut):
        return True
    unread.append((source, file, "its text is not stored yet, run ingest.py first and then extract.py again"))
    return False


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
    rows = all_rows(codec, dump_dir)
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

    design_sources = [raw for raw in sources if pack.adapter_of(str(raw["kind"])) == "design"]
    passages = {str(c["chunk_id"]) for c in rows.table("chunk")}
    multi_design_sources = len(design_sources) > 1
    emitted_design_ids: set[str] = set()

    unread: list[tuple[str, str, str]] = []
    said_by_units: list[Said] = []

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
        adapter_name = pack.adapter_of(src.kind)
        if adapter_name == "law":
            vcs_law = vcs_by_kind.get("law") or vcs_by_kind.get("none")
            ad_law = evidence_adapters.get("law")
            if vcs_law is None or ad_law is None:
                continue
            for rel in one_by_one(vcs_law.list_files(src), src.name):
                if not rel.endswith((".md", ".txt")):
                    continue
                if (full := text_of(vcs_law, src, rel)) is None:
                    continue
                lchunks = chunk_law_articles(src.name, rel, full)
                if not lchunks or "article" in pack.node_types and not _has_text(passages, lchunks, src.name, rel, unread):
                    continue
                matches += 1
                act = str(lchunks[0].locator["act"])
                eff = str(lchunks[0].locator.get("effective_from", ""))
                ver = str(lchunks[0].locator.get("version", "v1"))
                kept = (c if c == "_" or c.isascii() and c.isalnum() or "가" <= c <= "힣" else " " for c in rel.rsplit(".", 1)[0])
                slug = "_".join("".join(kept).split()).strip("_")
                reg_id = f"reg.{slug}"
                law_reg_by_act[act] = reg_id
                first_loc = Locator(kind="law", data=dict(lchunks[0].locator))
                first_anc = ad_law.anchor(src, first_loc)
                if "regulation" in pack.node_types:
                    _draw(
                        working, "node",
                        {"id": reg_id, "type": "regulation", "label": act, "summary": f"{act} (effective_from {eff}, {ver})", "attrs_json": canonical_json({"effective_from": eff, "owner_team": None})},
                        src.kind, src.name, first_loc, first_anc,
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
                        first_body_line = next(
                            (ln.strip() for ln in ch.text.splitlines()[1:] if ln.strip()),
                            title,
                        )
                        _draw(
                            working, "node",
                            {"id": art_id, "type": "article", "label": f"{art} {title}".strip(), "summary": f"{first_body_line} (effective_from {eff})", "attrs_json": canonical_json({"number": art})},
                            src.kind, src.name, aloc, aanc,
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
                            _draw(
                                working, "edge",
                                {"src": reg_id, "rel": "contains", "dst": art_id},
                                src.kind, src.name, aloc, aanc,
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
            concepts = _concept_names(working)
            said: dict[tuple[str, str], set[str]] = {}  # (unit's row, its file) -> the concepts it names now
            for rel in one_by_one(vcs_des.list_files(src), src.name):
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
                if not _has_text(passages, dchunks[:1], src.name, rel, unread):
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
                    "space_key": spec.space_key or None,
                    "ticket_key": spec.ticket_key or None,
                    "status": spec.ticket_status or None,
                    "state": spec.ticket_state or None,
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
                _draw(
                    working, "node",
                    {"id": nid, "type": ntype, "label": spec.title, "summary": first_body_line, "attrs_json": canonical_json(attrs)},
                    src.kind, src.name, loc, anc,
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
                named = said.setdefault((nid, f"{src.name}:{rel}"), set())
                for kw in spec.keywords:
                    kw_low = kw.lower()
                    if known := concepts.get(kw_low):
                        ckey = min(known)  # the first by key, as the table holds them
                    else:
                        try:
                            kw_slug = sanitize_unit_slug(kw).lower()
                        except ValueError:
                            kw_slug = hashlib.sha256(kw_low.encode("utf-8")).hexdigest()[:12]
                        ckey = f"kw.{kw_slug}"
                        if replaced := working.get("concept", (ckey,)):  # two spellings, one short name
                            concepts[str(replaced["phrase"]).lower()].discard(ckey)
                        for name in (ckey, kw_low):
                            concepts.setdefault(name, set()).add(ckey)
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
                    named.add(ckey)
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
                said_by_units.append(Said(nid, spec.ticket_key.upper(), spec.space_key, src.name, src.kind, loc, anc, links_by_line(full)))
                if spec.parent_unit_id.strip():
                    pending_parent_edges.append(
                        (spec.parent_unit_id.strip(), nid, ntype, src.name, loc, anc)
                    )

            _drop_unsaid(working, said)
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
                _draw(
                    working, "edge",
                    {"src": parent_nid, "rel": chosen_rel, "dst": child_nid},
                    src.kind, sname, eloc, eanc,
                )
                edges_added += 1
            continue
        if adapter_name == "code":
            all_code_sources.append(src)

    linked, names = link_units(working, pack, said_by_units) if said_by_units else (0, 0)
    edges_added += linked
    nodes_added += names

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
        unread += code.unread
        nodes_added += code.nodes
        edges_added += code.edges

    failed: list[str] = []
    texts = vcs_by_kind.get("doc") or vcs_by_kind.get("none")
    of_documents = {str(raw["name"]) for raw in sources if pack.adapter_of(str(raw["kind"])) == "doc"}

    def with_documents_drawn(before: Rows) -> tuple[Rows, int, int]:
        return draw_documents(fs, pack, texts, before, kb_dir=kb_dir) if texts is not None else (before, 0, 0)

    if matches == 0 or nodes_added == 0:
        # What a document names may be new although nothing was read here, as when the map drew the code of this source.
        drawn, documents, named = with_documents_drawn(rows)
        ends_here = not code.without_code  # else that such a source was read is kept below, with the documents
        refused = _stored(codec, dump_dir, drawn) if ends_here and documents and drawn.to_dict() != rows.to_dict() else ()
        if ends_here and of_documents and documents:
            return ExtractOutcome(
                ok=True, exit_code=0, nodes_written=documents, edges_written=named, errors=[], refused=refused, unread=tuple(unread))
        kinds = {spec.adapter if (spec := pack.evidence_kinds.get(str(raw["kind"]))) else str(raw["kind"]) for raw in sources}
        whole = {*code.without_code, *code.tables_only}
        gives_rows = bool(kinds & {"law", "design"}) or any(s.name not in whole for s in all_code_sources)
        if gives_rows and not unread and not (of_documents and documents):
            failed += [f"source {name!r}: {why}" for name, why in code.nothing_read.items()]
            failed.append("empty input: zero extractor matches; ingest.py stores the passages, and record.py records facts")
        if ends_here:
            return ExtractOutcome(
                ok=not gives_rows,
                exit_code=int(gives_rows),
                nodes_written=0,
                edges_written=0,
                errors=failed,
                unread=tuple(unread),
                refused=refused,
                nothing_matched=True,
                tables_only=tuple(code.tables_only),
            )

    # Pass 2a: resolve cross-source law amends edges using actual source kind.
    for src_reg, target_act, sname, skind, aloc, aanc in law_pending_amends:
        dst_reg = law_reg_by_act.get(target_act)
        if dst_reg and dst_reg != src_reg and "amends" in pack.rels:
            _draw(
                working, "edge",
                {"src": src_reg, "rel": "amends", "dst": dst_reg},
                skind, sname, aloc, aanc,
            )
            edges_added += 1

    shown = link_parts(working, pack, shown_parts)
    edges_added += shown.linked
    working = keep_stored_anchors(rows, working, {s.name: s for s in all_code_sources}, vcs)
    working, documents, named = with_documents_drawn(working)
    nodes_added += documents
    edges_added += named
    refused = _stored(codec, dump_dir, working)
    return ExtractOutcome(
        ok=not failed,
        exit_code=int(bool(failed)),
        nodes_written=nodes_added,
        edges_written=edges_added,
        errors=failed,
        nothing_matched=bool(failed),
        refused=refused,
        unresolved=code.unresolved,
        redefined=code.redefined,
        unparsed=tuple(code.unparsed),
        downgraded=tuple(code.downgraded),
        stranded=tuple(code.stranded),
        dropped=tuple(dropped),
        unread=tuple(unread),
        parts_not_stored=shown.not_stored,
        without_code=code.without_code,
        tables_only=tuple(code.tables_only),
    )
