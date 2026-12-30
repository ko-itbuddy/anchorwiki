"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from kagkit.application.code_rows import CodeRows, _Writer, extract_code_rows
from kagkit.application.design_rows import UnitsRead, draw_units
from kagkit.application.documents_uc import Row, draw_documents
from kagkit.application.drawing import Drawing
from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.application.index_uc import INDEX, calls_are_mapped, index_row
from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.law_rows import ActsRead, draw_amendments, draw_laws
from kagkit.application.locking import locks_dumps
from kagkit.application.migrate_uc import listed_held, listed_reviews
from kagkit.application.misread import drop_misread
from kagkit.application.shown_parts import link_parts
from kagkit.application.sources import chosen_sources, resolve_source
from kagkit.application.unit_links_uc import link_units
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.code_facts import SymbolFact
from kagkit.domain.code_jobs import Job, fallback, korean, python_inheritance, recompute
from kagkit.domain.chunking import chunk_markdown_sections
from kagkit.domain.doc_fences import inspect as inspect_document
from kagkit.domain.definition_text import comment_behind, plain_summary
from kagkit.domain.model import Locator, Rows, Source, canonical_json, row_pk_tuple
from kagkit.domain.node_id import evidence_by_key, new_id, pending_old_ids, place_of
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.renamed_drift import classify
from kagkit.domain.relation_values import VALUES_OF_RELATIONS
from kagkit.domain.row_hash import format_row_key, row_key_for_row
from kagkit.domain.writer_rules import attrs_of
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
    notices: tuple[str, ...] = ()


def _stored(codec: DumpCodec, dump_dir: str, rows: Rows, mark: str) -> tuple[Refusal, ...]:
    """`rows`, made from the state `mark`, become the rows of the KB. Returns those that a guard left out."""
    with codec.change(dump_dir) as unit:
        unit.become(rows, of=mark)
        return unit.keep()


def _not_begun(exit_code: int, error: str) -> ExtractOutcome:
    return ExtractOutcome(ok=False, exit_code=exit_code, nodes_written=0, edges_written=0, errors=[error])


def _draw_texts(
    drawing: Drawing, pack: Pack, sources: Iterable[Source], vcs_by_kind: Mapping[str, VersionControl],
    evidence_adapters: Mapping[str, EvidenceAdapter], acts: ActsRead, units: UnitsRead, values: bool,
) -> None:
    """The rows of laws and unit files, and the links between units. Where nothing reads a kind, its sources are passed over."""
    for src in sources:
        kind = pack.adapter_of(src.kind)
        vcs, adapter = vcs_by_kind.get(kind) or vcs_by_kind.get("none"), evidence_adapters.get(kind)
        if vcs is None or adapter is None:
            continue
        if kind == "law":
            draw_laws(drawing, pack, src, vcs, adapter, acts)
        elif kind == "design":
            draw_units(drawing, pack, src, vcs, adapter, units)
    if units.said:
        linked, only_named = link_units(drawing.rows, pack, units.said, values)
        drawing.edges += linked
        drawing.nodes += only_named


def _draw_code(
    drawing: Drawing, pack: Pack, sources: list[Source], vcs: VersionControl, adapter: EvidenceAdapter, analyzers: dict[str, CodeAnalyzer],
) -> tuple[CodeRows, list[str], list[str]]:
    """(what was read, the rows that went because they had been drawn from the wrong file)."""
    rows = drawing.rows
    mapped = frozenset(s.name for s in sources if calls_are_mapped(rows, vcs, s, vcs.head(s)))
    code = extract_code_rows(rows, pack, sources, vcs, adapter, analyzers, mapped=mapped)
    notices: list[str] = []
    if "job" in pack.node_types:
        _add_jobs(rows, pack, vcs, adapter, code, notices)
    if INDEX in pack.node_types:
        for read in code.read:
            rows.upsert("node", index_row(rows, vcs, read.source, read.commit, read.analyzers, read.coverage))
    dropped = drop_misread(rows, vcs, sources, code.made, pack)
    drawing.files += code.parsed
    drawing.unread += code.unread
    drawing.nodes += code.nodes
    drawing.edges += code.edges
    return code, dropped, notices


def _job_inputs(rows: Rows, code: CodeRows) -> tuple[dict[str, dict[str, list[SymbolFact]]], dict[tuple[str, str], str]]:
    files: dict[str, dict[str, list[SymbolFact]]] = {}
    blobs: dict[tuple[str, str], str] = {}
    proof = evidence_by_key(rows)
    for node in list(rows.table("node")):
        key = row_key_for_row("node", node)
        at = place_of(node["id"])
        if not at or not proof.get(key):
            continue
        _, source, path, symbol = at
        evidence = proof[key][0]
        if evidence["source"] != source:
            continue
        kind = node["type"]
        if kind == "job":
            blobs[source, path] = json.loads(evidence["anchor_json"]).get("blob_sha", "")
        if key not in code.made or kind not in {"module", "function", "class"}:
            continue
        candidates = files.setdefault(source, {}).setdefault(path, [])
        if kind == "module":
            continue
        locator = json.loads(evidence["locator_json"])
        doc = comment_behind(plain_summary(kind, symbol, path), node["summary"])
        fact = SymbolFact(kind, symbol, locator["line"], locator["line_end"], doc or "",
                          signature=str(attrs_of(node).get("signature", "")))
        candidates.append(fact)
        if not doc and node["confidence"] == "heuristic" and node["origin"] == "extract" and node["summary"] == plain_summary(kind, symbol, path):
            rows.upsert("node", {**node, "summary": fallback(fact)})
    return files, blobs


def _add_jobs(
    rows: Rows, pack: Pack, vcs: VersionControl, adapter: EvidenceAdapter, code: CodeRows, notices: list[str],
) -> None:
    files, blobs = _job_inputs(rows, code)
    writer = _Writer(rows, pack, adapter, code, frozenset())
    for read in code.read:
        src, commit = read.source, read.commit
        symbols = files.get(src.name, {})
        changed = {path for path in symbols if blobs.get((src.name, path)) != vcs.blob_sha(src, commit, path)}
        gone = _job_moves(rows, src, vcs, commit, symbols.keys(), blobs, notices)
        if not changed:
            _remove_old_jobs(rows, src.name, gone, set())
            continue
        previous = set(code.made)
        for path, jobs in recompute(symbols, changed, {}).items():
            for job in jobs:
                symbol = job.symbol
                by = {"path": path, "line": symbol.line, "line_end": symbol.line_end, "symbol": symbol.qualname}
                anchor = adapter.anchor(src, Locator(kind="code", data={**by, "commit": commit}))
                evidence = {"seq": 1, "kind": src.kind, "source": src.name, "anchor_json": anchor.to_json(),
                            "locator_json": Locator(kind="code", data=by).to_json()}
                _job_rows(rows, writer, pack, src, job, evidence)
        if (spec := pack.rels.get("joined")) and spec.allows("module", "module"):
            _join_modules(writer, src, commit, vcs, symbols, changed)
        _remove_old_jobs(rows, src.name, changed | gone, code.made - previous)


def _job_moves(
    rows: Rows, src: Source, vcs: VersionControl, commit: str, paths: Collection[str],
    blobs: Mapping[tuple[str, str], str], notices: list[str],
) -> set[str]:
    missing = {path for name, path in blobs if name == src.name and path not in paths}
    if not missing:
        return set()
    try:
        gone = missing - set(vcs.list_files(src, commit))
        added = {path for path in paths if (src.name, path) not in blobs}
        old = {}
        for item in rows.table("evidence"):
            if item["source"] != src.name or not item["row_key"].startswith("node:job."):
                continue
            path = json.loads(item["locator_json"]).get("path")
            if path in gone and path not in old:
                previous = json.loads(item["anchor_json"]).get("commit", "")
                if previous:
                    old[path] = vcs.show(src, previous, path).encode()
        fresh = {path: vcs.show(src, commit, path).encode() for path in added} if old else {}
    except (OSError, RuntimeError, ValueError):
        return set()
    notices.extend(f"{src.name}/{path}: {state} → {target}" for path, (state, target) in classify(old, fresh).items())
    return gone


def _join_modules(
    writer: _Writer, src: Source, commit: str, vcs: VersionControl,
    symbols: Mapping[str, list[SymbolFact]], changed: set[str],
) -> None:
    files = {path: vcs.show(src, commit, path) for path in symbols if path.endswith(".py")}
    parents, protocols = python_inheritance(files)
    for (path, name), bases in parents.items():
        fact = next((s for s in symbols[path] if s.kind == "class" and s.qualname == name), None)
        if fact is None:
            continue
        for target, parent in bases:
            if path == target or (target, parent) not in protocols or not ({path, target} & changed):
                continue
            start, end = (new_id("module", src.name, p) for p in (path, target))
            if not writer.rows.get("node", (start,)) or not writer.rows.get("node", (end,)):
                continue
            by = {"path": path, "line": fact.line, "line_end": fact.line, "symbol": name}
            anchor = writer.adapter.anchor(src, Locator(kind="code", data={**by, "commit": commit}))
            for left, right in ((start, end), (end, start)):
                row = {"src": left, "rel": "joined", "dst": right, "origin": "extract", "confidence": "heuristic"}
                writer.put(src, "edge", row, {"row_key": row_key_for_row("edge", row), "seq": 1, "kind": src.kind,
                                              "source": src.name, "anchor_json": anchor.to_json(),
                                              "locator_json": Locator(kind="code", data=by).to_json()})
                writer.result.edges += 1


def _job_rows(rows: Rows, writer: _Writer, pack: Pack, src: Source, job: Job, evidence: Row) -> None:
    path, name = job.path, job.symbol.qualname
    job_id = new_id("job", src.name, path, name)
    module = new_id("module", src.name, path)
    symbol = new_id(job.symbol.kind, src.name, path, name)

    def put(table: str, row: Row) -> None:
        row.update(origin="extract", confidence="heuristic")
        writer.put(src, table, row, {**evidence, "row_key": row_key_for_row(table, row)})

    def edge(start: str, rel: str, end: str) -> None:
        a, b, spec = rows.get("node", (start,)), rows.get("node", (end,)), pack.rels.get(rel)
        if a and b and spec and spec.allows(a["type"], b["type"]):
            put("edge", {"src": start, "rel": rel, "dst": end})
            writer.result.edges += 1

    attrs = {"path": path, "summary_ko": job.summary_ko, "terms_en": " ".join(job.terms_en), "symbols": name}
    put("node", {"id": job_id, "type": "job", "label": name, "summary": job.summary_ko, "attrs_json": canonical_json(attrs)})
    writer.result.nodes += 1
    edge(module, "does", job_id)
    edge(job_id, "done_by", symbol)
    if "topic" in pack.node_types:
        for term in job.topics:
            topic = new_id("topic", src.name, path, term)
            if format_row_key("node", (topic,)) not in writer.result.made:
                synonyms = list(dict.fromkeys((term, korean(term))))
                put("node", {"id": topic, "type": "topic", "label": korean(term), "summary": " ".join(synonyms),
                             "attrs_json": canonical_json({"synonyms": " ".join(synonyms)})})
                writer.result.nodes += 1
            edge(module, "about", topic)
            edge(job_id, "about", topic)


def _remove_old_jobs(rows: Rows, source: str, changed: set[str], made: set[str]) -> None:
    reviewed = {r["row_key"] for r in rows.table("review")}
    for table in ("edge", "node"):
        for row in list(rows.table(table)):
            if row["origin"] != "extract" or row["confidence"] != "heuristic":
                continue
            ids = (row["id"],) if table == "node" else (row["src"], row["dst"])
            kinds = {"mod"} if table == "edge" and row["rel"] == "joined" else {"job", "topic"}
            if not any(place and place[0] in kinds and place[1] == source and place[2] in changed
                       for node_id in ids if (place := place_of(node_id))):
                continue
            key = row_key_for_row(table, row)
            if key in made or key in reviewed:
                continue
            if table == "node" and any(row["id"] in (e["src"], e["dst"]) for e in rows.table("edge")):
                continue
            rows.delete(table, row_pk_tuple(table, row))
            for evidence in list(rows.find("evidence", row_key=key)):
                rows.delete("evidence", row_pk_tuple("evidence", evidence))


def _should_give_rows(pack: Pack, kinds: Iterable[str], code_sources: Iterable[str], code: CodeRows) -> bool:
    """Whether some source is of a kind that rows are drawn from, and is not known to hold nothing for them."""
    read_by = {spec.adapter if (spec := pack.evidence_kinds.get(kind)) else kind for kind in kinds}
    return bool(read_by & {"law", "design"}) or any(name not in code.without_code and name not in code.tables_only for name in code_sources)


def _document_targets(rows: Rows) -> dict[str, list[tuple[str, str]]]:
    targets: dict[str, list[tuple[str, str]]] = {}
    for node in rows.table("node"):
        if node["type"] == "module" and (place := place_of(node["id"])):
            targets.setdefault(place[2], []).append((place[1], node["id"]))
    return targets


def _document_extras(
    fs: WorkspaceFS, pack: Pack, texts: VersionControl, code: VersionControl | None, rows: Rows,
    kb_dir: str, notices: list[str],
) -> int:
    if not ({"references", "documents"} & pack.rels.keys() and "document" in pack.node_types):
        return 0
    targets = _document_targets(rows)
    sources = {raw["name"]: resolve_source(raw, kb_dir, fs) for raw in rows.table("source")}
    citations = evidence_by_key(rows)
    lengths: dict[tuple[str, str], int] = {}
    chunks = {chunk["chunk_id"]: chunk for chunk in rows.table("chunk")}
    written = 0
    for node in rows.table("node"):
        if node["type"] != "document" or not (at := place_of(node["id"])):
            continue
        _, name, path, _ = at
        src, proof = sources.get(name), citations.get(format_row_key("node", (node["id"],)), [])
        if src is None or not proof:
            continue
        try:
            data = texts.show(src, texts.head(src), path)
        except (OSError, RuntimeError, ValueError):
            continue
        refs, open_line = inspect_document(data, dict.fromkeys(targets, 999_999_999))
        if open_line is not None:
            notices.append(f"{name}/{path}:{open_line}: 닫히지 않은 코드 블록")
        passages = {line: chunks[chunk.chunk_id] for chunk in chunk_markdown_sections(name, path, data)
                    if chunk.chunk_id in chunks for line in chunk.lines} if refs else {}
        for ref in refs:
            matches = targets[ref.path]
            if code is None or len(matches) != 1 or (chunk := passages.get(ref.document_line)) is None:
                continue
            owner, other = matches[0]
            key = owner, ref.path
            if key not in lengths:
                try:
                    lengths[key] = len(code.show(sources[owner], code.head(sources[owner]), ref.path).splitlines())
                except (KeyError, OSError, RuntimeError, ValueError):
                    lengths[key] = 0
            if ref.line <= lengths[key]:
                written += _cite_document_reference(rows, pack, node["id"], other, {**proof[0],
                    "locator_json": chunk["locator_json"], "anchor_json": chunk["anchor_json"]})
    return written


def _cite_document_reference(rows: Rows, pack: Pack, document: str, module: str, proof: Row) -> int:
    written = 0
    for rel in ("references", "documents"):
        spec = pack.rels.get(rel)
        if spec is None:
            continue
        if spec.allows("document", "module"):
            start, end = document, module
        elif spec.allows("module", "document"):
            start, end = module, document
        else:
            continue
        if rows.get("edge", (start, rel, end)):
            continue
        row = {"src": start, "rel": rel, "dst": end, "origin": "extract", "confidence": "heuristic"}
        rows.upsert("edge", row)
        rows.upsert("evidence", {**proof, "row_key": row_key_for_row("edge", row), "seq": 1})
        written += 1
    return written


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
    with codec.look(dump_dir) as look:
        rows, mark = look.everything(), look.mark()
    chosen = chosen_sources(rows, source_filter)
    if not chosen:
        return _not_begun(1, "empty input: zero sources")
    now = clock.now()
    fresh = require_fresh_fetch([s["name"] for s in chosen], load_fetch_stamp(fs, kb_dir, now), now)
    if not fresh.ok:
        return _not_begun(fresh.exit_code, fresh.message)
    stray, _ = pending_old_ids(rows, pack, listed_held(fs, kb_dir), listed_reviews(fs, kb_dir))
    if stray:
        return _not_begun(1, f"{len(stray)} pre-0.2.0 id(s) need migrating, e.g. {', '.join(stray[:3])}; "
                             "run: uv run scripts/migrate.py --ids --apply --kb <dir>")

    sources = [resolve_source(raw, kb_dir, fs) for raw in chosen]
    read_by = [pack.adapter_of(s.kind) for s in sources]
    code_sources = [s for s, adapter in zip(sources, read_by) if adapter == "code"]
    drawing = Drawing(rows.copy(), {str(c["chunk_id"]) for c in rows.table("chunk")})
    acts, units = ActsRead(), UnitsRead(several=read_by.count("design") > 1)
    _draw_texts(drawing, pack, sources, vcs_by_kind, evidence_adapters, acts, units, codec.dump_format in VALUES_OF_RELATIONS)
    code = CodeRows()
    dropped: list[str] = []
    notices: list[str] = []
    vcs, adapter = vcs_by_kind.get("code"), evidence_adapters.get("code")
    if code_sources and vcs is not None and adapter is not None:
        code, dropped, notices = _draw_code(drawing, pack, code_sources, vcs, adapter, analyzers)

    texts = vcs_by_kind.get("doc") or vcs_by_kind.get("none")

    def with_documents_drawn(before: Rows) -> tuple[Rows, int, int]:
        if texts is None:
            return before, 0, 0
        drawn, documents, relations = draw_documents(fs, pack, texts, before, kb_dir=kb_dir)
        relations += _document_extras(fs, pack, texts, vcs, drawn, kb_dir, notices)
        return drawn, documents, relations

    failed: list[str] = []
    if drawing.files == 0 or drawing.nodes == 0:
        # What a document names may be new although nothing was read here, as when the map drew the code of this source.
        drawn, documents, relations = with_documents_drawn(rows)
        only_documents = documents > 0 and "doc" in read_by
        gives_rows = _should_give_rows(pack, [s.kind for s in sources], [s.name for s in code_sources], code)
        if gives_rows and not drawing.unread and not only_documents:
            failed += [f"source {name!r}: {why}" for name, why in code.nothing_read.items()]
            failed.append("empty input: zero extractor matches; ingest.py stores the passages, and record.py records facts")
        if not code.without_code:  # else that such a source was read is kept below, with the documents
            refused = _stored(codec, dump_dir, drawn, mark) if documents and drawn.to_dict() != rows.to_dict() else ()
            if only_documents:
                return ExtractOutcome(
                    ok=True, exit_code=0, nodes_written=documents, edges_written=relations, errors=[], refused=refused,
                    unread=tuple(drawing.unread), notices=tuple(notices))
            return ExtractOutcome(
                ok=not gives_rows, exit_code=int(gives_rows), nodes_written=0, edges_written=0, errors=failed,
                unread=tuple(drawing.unread), refused=refused, nothing_matched=True, tables_only=tuple(code.tables_only), notices=tuple(notices))

    draw_amendments(drawing, pack, acts)
    shown = link_parts(drawing.rows, pack, units.shown)
    kept = keep_stored_anchors(rows, drawing.rows, {s.name: s for s in code_sources}, vcs)
    written, documents, relations = with_documents_drawn(kept)
    refused = _stored(codec, dump_dir, written, mark)
    return ExtractOutcome(
        ok=not failed,
        exit_code=int(bool(failed)),
        nodes_written=drawing.nodes + documents,
        edges_written=drawing.edges + shown.linked + relations,
        errors=failed,
        nothing_matched=bool(failed),
        refused=refused,
        unresolved=code.unresolved,
        redefined=code.redefined,
        unparsed=tuple(code.unparsed),
        downgraded=tuple(code.downgraded),
        stranded=tuple(code.stranded),
        dropped=tuple(dropped),
        unread=tuple(drawing.unread),
        parts_not_stored=shown.not_stored,
        without_code=code.without_code,
        tables_only=tuple(code.tables_only),
        notices=tuple(notices),
    )
