"""Extract use case: deterministic symbol/edge/evidence extraction with fetch freshness."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field

from kagkit.application.code_rows import CodeRows, extract_code_rows
from kagkit.application.design_rows import UnitsRead, draw_units
from kagkit.application.documents_uc import draw_documents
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
from kagkit.domain.model import Rows, Source
from kagkit.domain.node_id import pending_old_ids
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.relation_values import VALUES_OF_RELATIONS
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
) -> tuple[CodeRows, list[str]]:
    """(what was read, the rows that went because they had been drawn from the wrong file)."""
    rows = drawing.rows
    mapped = frozenset(s.name for s in sources if calls_are_mapped(rows, vcs, s, vcs.head(s)))
    code = extract_code_rows(rows, pack, sources, vcs, adapter, analyzers, mapped=mapped)
    if INDEX in pack.node_types:
        for read in code.read:
            rows.upsert("node", index_row(rows, vcs, read.source, read.commit, read.analyzers, read.coverage))
    dropped = drop_misread(rows, vcs, sources, code.made, pack)
    drawing.files += code.parsed
    drawing.unread += code.unread
    drawing.nodes += code.nodes
    drawing.edges += code.edges
    return code, dropped


def _should_give_rows(pack: Pack, kinds: Iterable[str], code_sources: Iterable[str], code: CodeRows) -> bool:
    """Whether some source is of a kind that rows are drawn from, and is not known to hold nothing for them."""
    read_by = {spec.adapter if (spec := pack.evidence_kinds.get(kind)) else kind for kind in kinds}
    return bool(read_by & {"law", "design"}) or any(name not in code.without_code and name not in code.tables_only for name in code_sources)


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
    vcs, adapter = vcs_by_kind.get("code"), evidence_adapters.get("code")
    if code_sources and vcs is not None and adapter is not None:
        code, dropped = _draw_code(drawing, pack, code_sources, vcs, adapter, analyzers)

    texts = vcs_by_kind.get("doc") or vcs_by_kind.get("none")

    def with_documents_drawn(before: Rows) -> tuple[Rows, int, int]:
        return draw_documents(fs, pack, texts, before, kb_dir=kb_dir) if texts is not None else (before, 0, 0)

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
                    ok=True, exit_code=0, nodes_written=documents, edges_written=relations, errors=[], refused=refused, unread=tuple(drawing.unread))
            return ExtractOutcome(
                ok=not gives_rows, exit_code=int(gives_rows), nodes_written=0, edges_written=0, errors=failed,
                unread=tuple(drawing.unread), refused=refused, nothing_matched=True, tables_only=tuple(code.tables_only))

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
    )
