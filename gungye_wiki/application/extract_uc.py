"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from gungye_wiki.application.code_rows import CodeRows, _Writer, extract_code_rows
from gungye_wiki.application.design_rows import UnitsRead, draw_units
from gungye_wiki.application.documents_uc import Row, draw_documents
from gungye_wiki.application.drawing import Drawing
from gungye_wiki.application.fetch_uc import load_fetch_stamp
from gungye_wiki.application.index_uc import INDEX, JOBS, calls_are_mapped, index_inputs, index_row
from gungye_wiki.application.keep_anchors import keep_stored_anchors
from gungye_wiki.application.law_rows import ActsRead, draw_amendments, draw_laws
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.migrate_uc import listed_held, listed_reviews
from gungye_wiki.application.misread import drop_misread
from gungye_wiki.application.shown_parts import link_parts
from gungye_wiki.application.sources import chosen_sources, resolve_source
from gungye_wiki.application.unit_links_uc import link_units
from gungye_wiki.domain.freshness import require_fresh_fetch
from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.code_files import CODE_ENDINGS
from gungye_wiki.domain.code_jobs import Job, fallback, korean, python_inheritance, recompute
from gungye_wiki.domain.chunking import chunk_markdown_sections
from gungye_wiki.domain.doc_fences import inspect as inspect_document
from gungye_wiki.domain.definition_text import comment_behind, plain_summary
from gungye_wiki.domain.documents import is_mention
from gungye_wiki.domain.model import Locator, Rows, Source, canonical_json, row_pk_tuple
from gungye_wiki.domain.node_id import evidence_by_key, new_id, pending_old_ids, place_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import Refusal, mask_values
from gungye_wiki.domain.renamed_drift import classify
from gungye_wiki.domain.relation_values import VALUES_OF_RELATIONS
from gungye_wiki.domain.row_hash import compute_row_sha256, format_row_key, row_key_for_row
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.protocols import (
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
    *, jobs: bool,
) -> tuple[CodeRows, list[str], list[str]]:
    """(what was read, the rows that went because they had been drawn from the wrong file)."""
    rows = drawing.rows
    mapped = frozenset(s.name for s in sources if calls_are_mapped(rows, vcs, s, vcs.head(s)))
    code = extract_code_rows(rows, pack, sources, vcs, adapter, analyzers, mapped=mapped)
    notices: list[str] = []
    draw_jobs = jobs and "job" in pack.node_types
    if draw_jobs:
        indexes = {s.name: idx for s in sources if (idx := rows.get("node", (new_id(INDEX, s.name, ""),))) is not None}
        last_jobs = {name: index_inputs(attrs_of(idx)).get(JOBS, "") for name, idx in indexes.items()}
        jobs_commits = _add_jobs(rows, pack, sources, vcs, adapter, code, notices, last_jobs)
        if INDEX in pack.node_types:
            _checkpoint_unread_jobs(rows, code, indexes, jobs_commits)
    if INDEX in pack.node_types:
        for read in code.read:
            rows.upsert("node", index_row(rows, vcs, read.source, read.commit, read.analyzers, read.coverage,
                                          inputs={JOBS: read.commit[:12]} if draw_jobs else None))
    dropped = drop_misread(rows, vcs, sources, code.made, pack)
    drawing.files += code.parsed
    drawing.unread += code.unread
    drawing.nodes += code.nodes
    drawing.edges += code.edges
    return code, dropped, notices


def _checkpoint_unread_jobs(
    rows: Rows, code: CodeRows, indexes: Mapping[str, Row], commits: Mapping[str, str],
) -> None:
    """Advance the jobs checkpoint even when no file was parsed, keeping the last code read intact."""
    read_sources = {read.source.name for read in code.read}
    for name in indexes.keys() - read_sources:
        idx = indexes[name]
        attrs = attrs_of(idx)
        inputs = {**index_inputs(attrs), JOBS: commits[name][:12]}
        attrs["inputs"] = " ".join(f"{key}={value}" for key, value in sorted(inputs.items()))
        rows.upsert("node", {**idx, "attrs_json": canonical_json(attrs)})


def _job_inputs(
    rows: Rows, code: CodeRows, pack: Pack | None = None,
) -> tuple[dict[str, dict[str, list[SymbolFact]]], dict[tuple[str, str], tuple[str, str]]]:
    files: dict[str, dict[str, list[SymbolFact]]] = {}
    anchors: dict[tuple[str, str], tuple[str, str]] = {}
    proof = evidence_by_key(rows)
    reviews: dict[str, set[str]] = {}
    for review in rows.table("review"):
        reviews.setdefault(review["row_key"], set()).add(review["row_sha256"])

    def adapter_of(item: Row) -> str:
        return pack.adapter_of(item["kind"]) if pack is not None else str(item["kind"])

    for node in list(rows.table("node")):
        key = row_key_for_row("node", node)
        at = place_of(node["id"])
        if not at or not proof.get(key):
            continue
        _, source, path, symbol = at
        items = proof[key]
        evidence = next((item for item in items if item["source"] == source and adapter_of(item) == "code"), None)
        if evidence is None:
            continue
        kind = node["type"]
        if kind == "job":
            anchor = json.loads(evidence["anchor_json"])
            anchors[source, path] = (anchor.get("blob_sha", ""), anchor.get("commit", ""))
        if key not in code.made or kind not in {"module", "function", "class"}:
            continue
        candidates = files.setdefault(source, {}).setdefault(path, [])
        if kind == "module":
            continue
        locator = json.loads(evidence["locator_json"])
        doc = comment_behind(plain_summary(kind, symbol, path), node["summary"])
        fact = SymbolFact(kind, symbol, locator["line"], locator["line_end"], mask_values(doc or "", code=True),
                          signature=mask_values(str(attrs_of(node).get("signature", "")), code=True))
        candidates.append(fact)
        protected = any(adapter_of(item) == "doc" for item in items) or (
            key in reviews and compute_row_sha256("node", node, items) in reviews[key])
        if (not protected and not doc and node["confidence"] == "heuristic" and node["origin"] == "extract"
                and node["summary"] == plain_summary(kind, symbol, path)):
            rows.upsert("node", {**node, "summary": fallback(fact)})
    return files, anchors


def _add_jobs(
    rows: Rows, pack: Pack, sources: list[Source], vcs: VersionControl, adapter: EvidenceAdapter,
    code: CodeRows, notices: list[str], last_jobs: Mapping[str, str],
) -> dict[str, str]:
    files, anchors = _job_inputs(rows, code, pack)
    writer = _Writer(rows, pack, adapter, code, frozenset())
    commits = {read.source.name: read.commit for read in code.read}
    for src in sources:
        commit = commits.get(src.name) or vcs.head(src)
        commits[src.name] = commit
        symbols = files.get(src.name, {})
        changed = {path for path in symbols if anchors.get((src.name, path), (None, ""))[0] != vcs.blob_sha(src, commit, path)}
        gone = _job_moves(src, vcs, commit, anchors, notices, last_jobs.get(src.name, ""))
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
    return commits


def _job_moves(
    src: Source, vcs: VersionControl, commit: str,
    anchors: Mapping[tuple[str, str], tuple[str, str]], notices: list[str], last_commit: str,
) -> set[str]:
    try:
        current = set(vcs.list_files(src, commit))
    except (OSError, RuntimeError, ValueError):
        return set()
    prior = {path: at for (name, path), (_, at) in anchors.items() if name == src.name}
    gone = prior.keys() - current
    if last_commit and commit.startswith(last_commit):
        return set(gone)

    if last_commit:
        by_commit: dict[str, set[str]] = {last_commit: set()}
    else:
        # Older rows and packs without a source index use job evidence as their baseline.
        baseline = next((at for at in prior.values() if at), "")
        by_commit = {baseline: set()}
        for path in gone:
            by_commit.setdefault(prior[path], set()).add(path)

    def code_paths(paths: Collection[str]) -> set[str]:
        return {path for path in paths if path.rpartition(".")[2].lower() in CODE_ENDINGS}

    fresh = code_paths(current)
    retired = set(gone)
    for previous, paths in by_commit.items():
        if not previous or previous == commit:
            continue
        try:
            old = code_paths(vcs.list_files(src, previous))
            disappeared = old - fresh
            retired.update(disappeared)
            if last_commit:
                paths = disappeared
            if paths & old and fresh - old:
                before = {path: vcs.blob_sha(src, previous, path).encode() for path in disappeared}
                after = {path: vcs.blob_sha(src, commit, path).encode() for path in fresh - old}
                notices.extend(f"{src.name}/{path}: {state} → {target}"
                               for path, (state, target) in classify(before, after).items() if path in paths)
        except (OSError, RuntimeError, ValueError):
            continue
    return retired


def _join_modules(
    writer: _Writer, src: Source, commit: str, vcs: VersionControl,
    symbols: Mapping[str, list[SymbolFact]], changed: set[str],
) -> None:
    def read(path: str) -> str:
        return vcs.show(src, commit, path)

    proof = evidence_by_key(writer.rows)
    needed = set(changed)
    module = ("mod", src.name)
    for edge in writer.rows.table("edge"):
        rel = edge["rel"]
        if rel not in {"imports", "joined"}:
            continue
        source_place, target_place = place_of(edge["src"]), place_of(edge["dst"])
        if rel == "imports":
            if (source_place and source_place[:2] == module
                    and target_place and target_place[:2] == module and target_place[2] in changed
                    and any(s.kind == "class" for s in symbols.get(source_place[2], ()))):
                needed.add(source_place[2])
        elif len(proof.get(row_key_for_row("edge", edge), [])) == 1:
            paths = {p[2] for p in (source_place, target_place) if p and p[:2] == module}
            if paths & changed:
                needed.update(paths)
    files = {path: read(path) for path in sorted(needed & symbols.keys()) if path.endswith(".py")}
    parents, protocols = python_inheritance(files, available=symbols, read=read)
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
                key = row_key_for_row("edge", row)
                if len(proof.get(key, [])) > 1:
                    continue
                writer.put(src, "edge", row, {"row_key": key, "seq": 1, "kind": src.kind,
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
            items = list(rows.find("evidence", row_key=key))
            if key in made or key in reviewed or (table == "edge" and row["rel"] == "joined" and len(items) > 1):
                continue
            if table == "node" and any(row["id"] in (e["src"], e["dst"]) for e in rows.table("edge")):
                continue
            rows.delete(table, row_pk_tuple(table, row))
            for evidence in items:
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


class _DocumentReferences:
    def __init__(self, fs: WorkspaceFS, pack: Pack, rows: Rows, kb_dir: str, notices: list[str]) -> None:
        spec = pack.rels.get("references")
        enabled = "document" in pack.node_types and spec is not None and spec.allows("document", "module")
        self.targets = _document_targets(rows) if enabled else {}
        self.limits = dict.fromkeys(self.targets, 999_999_999)
        self.sources = {raw["name"]: resolve_source(raw, kb_dir, fs) for raw in chosen_sources(rows, None)
                        if pack.adapter_of(raw["kind"]) == "code"} if enabled else {}
        self.notices = notices
        self.listed: dict[str, set[str]] = {}
        self.read: set[str] = set()
        self.refs: list[tuple[str, str, Row, str, str, int]] = []

    def read_doc(self, source: Source, path: str, text: str, stored: Mapping[str, Row]) -> None:
        refs, open_line = inspect_document(text, self.limits)
        if open_line is not None:
            self.notices.append(f"{source.name}/{path}:{open_line}: 닫히지 않은 코드 블록")
        nid = new_id("document", source.name, path)
        self.read.add(nid)
        if not refs or not stored:
            return
        wanted = {ref.document_line for ref in refs}
        passages = {line: stored[chunk.chunk_id] for chunk in chunk_markdown_sections(source.name, path, text)
                    if chunk.chunk_id in stored for line in wanted.intersection(chunk.lines)}
        for ref in refs:
            matches = self.targets[ref.path]
            if len(matches) == 1 and (chunk := passages.get(ref.document_line)) is not None:
                owner, module = matches[0]
                proof = {"kind": source.kind, "source": source.name, "locator_json": chunk["locator_json"],
                         "anchor_json": chunk["anchor_json"]}
                self.refs.append((nid, module, proof, owner, ref.path, ref.line))

    def draw(self, rows: Rows, code: VersionControl, adapter: EvidenceAdapter) -> int:
        cited = evidence_by_key(rows)
        reviewed = {r["row_key"] for r in rows.table("review")}
        owned = self._owned(rows, cited)
        lengths: dict[tuple[str, str], int] = {}
        commits: dict[str, str] = {}
        kept: set[tuple[str, str, str]] = set()
        written = 0
        for nid, module, doc_proof, owner, path, line in self.refs:
            src = self.sources.get(owner)
            pk = (nid, "references", module)
            key = format_row_key("edge", pk)
            existing = rows.get("edge", pk)
            if src is None or pk in kept or key in reviewed:
                continue
            if existing and pk not in owned and not is_mention("edge", existing):
                continue
            if not rows.get("node", (nid,)):
                continue
            try:
                if owner not in commits:
                    commits[owner] = code.head(src)
                if (owner, path) not in lengths:
                    lengths[owner, path] = len(code.show(src, commits[owner], path).splitlines())
                if line > lengths[owner, path]:
                    continue
                loc = {"path": path, "line": line, "line_end": line}
                anchor = adapter.anchor(src, Locator("code", {**loc, "commit": commits[owner]}))
            except (OSError, RuntimeError, ValueError):
                continue
            proof = {"kind": src.kind, "source": owner, "locator_json": Locator("code", loc).to_json(),
                     "anchor_json": anchor.to_json()}
            written += int(pk not in owned)
            rows.upsert("edge", {"src": nid, "rel": "references", "dst": module,
                                 "origin": "extract", "confidence": "heuristic"})
            for seq, item in enumerate((doc_proof, proof), 1):
                rows.upsert("evidence", {**item, "row_key": key, "seq": seq})
            kept.add(pk)
        for pk in owned - kept:
            key = format_row_key("edge", pk)
            if key not in reviewed and self._was_read(pk[0]):
                rows.delete("edge", pk)
                for item in cited.get(key, []):
                    rows.delete("evidence", row_pk_tuple("evidence", item))
        return written

    def _was_read(self, nid: str) -> bool:
        at = place_of(nid)
        return nid in self.read or bool(at and at[1] in self.listed and at[2] not in self.listed[at[1]])

    def _owned(self, rows: Rows, cited: Mapping[str, list[Row]]) -> set[tuple[str, str, str]]:
        owned: set[tuple[str, str, str]] = set()
        for row in rows.table("edge"):
            if row["rel"] != "references" or row["origin"] != "extract":
                continue
            pk = (str(row["src"]), str(row["rel"]), str(row["dst"]))
            start, end = place_of(pk[0]), place_of(pk[2])
            proofs = cited.get(format_row_key("edge", pk), [])
            if (start and start[0] == "document" and end and end[0] == "mod" and len(proofs) == 2
                    and proofs[0]["source"] == start[1]
                    and proofs[1]["source"] == end[1]):
                owned.add(pk)
        return owned


def _with_documents_drawn(
    fs: WorkspaceFS, pack: Pack, before: Rows, kb_dir: str, notices: list[str],
    texts: VersionControl | None, vcs: VersionControl | None, adapter: EvidenceAdapter | None,
) -> tuple[Rows, int, int]:
    if texts is None:
        return before, 0, 0
    refs = _DocumentReferences(fs, pack, before, kb_dir, notices)
    drawn, documents, relations = draw_documents(
        fs, pack, texts, before, kb_dir=kb_dir, observe=refs.read_doc, listed=refs.listed)
    if vcs is not None and adapter is not None:
        relations += refs.draw(drawn, vcs, adapter)
    return drawn, documents, relations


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
    jobs: bool = False,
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
        code, dropped, notices = _draw_code(drawing, pack, code_sources, vcs, adapter, analyzers, jobs=jobs)

    texts = vcs_by_kind.get("doc") or vcs_by_kind.get("none")
    failed: list[str] = []
    # A source that gave no fact is named, as a failure when nothing at all was read and as a note when others were.
    left = [f"source {name!r}: {why}" for name, why in code.nothing_read.items()]
    if drawing.files == 0 or drawing.nodes == 0:
        # What a document names may be new although nothing was read here, as when the map drew the code of this source.
        drawn, documents, relations = _with_documents_drawn(fs, pack, drawing.rows, kb_dir, notices, texts, vcs, adapter)
        only_documents = documents > 0 and "doc" in read_by
        retired_jobs = jobs and any(node["type"] == "job" and drawn.get("node", (node["id"],)) is None
                                    for node in rows.table("node"))
        gives_rows = _should_give_rows(pack, [s.kind for s in sources], [s.name for s in code_sources], code)
        if gives_rows and not drawing.unread and not (only_documents or retired_jobs):
            failed += [*left, "empty input: zero extractor matches; ingest.py stores the passages, and record.py records facts"]
            left = []
        if retired_jobs:
            failed.extend(f"source {name!r}: no file that the pack takes could be read, as {path}"
                          for name, _, path in (item.partition(":") for item in code.unparsed))
            failed.extend(f"source {name!r}: {path} cannot be read: {why}" for name, path, why in drawing.unread)
        if not code.without_code:  # else that such a source was read is kept below, with the documents
            refused = _stored(codec, dump_dir, drawn, mark) if drawn.to_dict() != rows.to_dict() else ()
            if only_documents or retired_jobs:
                return ExtractOutcome(
                    ok=not failed, exit_code=int(bool(failed)), nodes_written=documents, edges_written=relations,
                    errors=failed, refused=refused, unparsed=tuple(code.unparsed),
                    unread=tuple(drawing.unread), notices=(*notices, *left))
            return ExtractOutcome(
                ok=not gives_rows, exit_code=int(gives_rows), nodes_written=0, edges_written=0, errors=failed,
                unread=tuple(drawing.unread), dropped=tuple(dropped), refused=refused, nothing_matched=True, tables_only=tuple(code.tables_only), notices=(*notices, *left))

    draw_amendments(drawing, pack, acts)
    shown = link_parts(drawing.rows, pack, units.shown)
    kept = keep_stored_anchors(rows, drawing.rows, {s.name: s for s in code_sources}, vcs)
    written, documents, relations = _with_documents_drawn(fs, pack, kept, kb_dir, notices, texts, vcs, adapter)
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
        notices=(*notices, *left),
    )
