"""Read side: build the current view of a KB in memory. Dumps are never written here."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from kagkit.application.fetch_uc import fetch_sources, load_fetch_stamp
from kagkit.application.ingest_uc import chunk_rows
from kagkit.application.migrate_uc import migrate_rows
from kagkit.application.query_uc import QueryOutcome, execute_query
from kagkit.application.sync_uc import needs_fetch
from kagkit.application.prefetch import prefetch_cited
from kagkit.domain.answer_schema import extract_version_and_locator, render_stale
from kagkit.domain.chunking import chunk_code_symbols, chunk_markdown_sections
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.extraction import definition_span
from kagkit.domain.logical_form import QueryPlan
from kagkit.domain.model import REVIEWABLE_TABLES, TOOL_CHECKED, Anchor, DriftStatus, Locator, Rows, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import mask_values
from kagkit.domain.row_hash import parse_row_key, row_key_for_row
from kagkit.domain.validator import validate_rows
from kagkit.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    SourceCache,
    SourceHistory,
    VersionControl,
    WorkspaceFS,
)

_STALE = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)
_WHOLE_FILE = 10**9


@dataclass
class View:
    rows: Rows
    stale: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    superseded: dict[tuple[str, int], str] = field(default_factory=dict)
    downgraded: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ViewQuery:
    outcome: QueryOutcome
    changed: list[dict[str, str]]
    gone: list[dict[str, str]]


def refresh_stamp(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    vcs_by_kind: dict[str, VersionControl],
    *,
    kb_dir: str,
    dump_dir: str,
    mode: str,
    ttl_seconds: int,
) -> tuple[list[str], list[str]]:
    """Fetch sources when the mode asks for it. Returns (fetched names, errors)."""
    names = [str(s["name"]) for s in codec.read(dump_dir).table("source")]
    if not needs_fetch(names, load_fetch_stamp(fs, kb_dir), clock.now(), mode, ttl_seconds):
        return [], []
    outcome = fetch_sources(fs, codec, clock, vcs_by_kind, kb_dir=kb_dir, dump_dir=dump_dir)
    return sorted(outcome.fetched), list(outcome.errors)


def _matches(text: str, expected: str) -> bool:
    return expected in {hashlib.sha256(t.encode("utf-8")).hexdigest() for t in (text, text.strip())}


def _recorded(
    adapter: EvidenceAdapter, src: Source, loc: Locator, anc: Anchor, history: SourceHistory | None
) -> str:
    expected = str(anc.data.get("sha256", ""))
    try:
        text = adapter.read(src, loc, anc)
        if anc.data.get("commit") or _matches(text, expected):
            return text
    except Exception:  # noqa: BLE001  # the old text may no longer be readable
        pass
    doc_id = str(loc.data.get("doc_id") or "")
    if history is not None and doc_id:
        for version in history.versions(src, doc_id):
            for chunk in chunk_markdown_sections(src.name, doc_id, version):
                if _matches(chunk.text, expected):
                    return chunk.text
    return ""


def _current(adapter: EvidenceAdapter, src: Source, loc: Locator, recorded: str) -> tuple[str, str]:
    """Text at the recorded symbol or place as it is now, plus its version ("" text: unreadable)."""
    bare = Anchor(kind=loc.kind, data={})
    try:
        if loc.kind != "code":
            return adapter.read(src, loc, bare), ""
        path = str(loc.data["path"])
        whole = Locator(kind="code", data={"path": path, "line": 1, "line_end": _WHOLE_FILE})
        full = adapter.read(src, whole, bare)
        version = f"git:{adapter.anchor(src, whole).data['commit'][:12]}"
        symbol = loc.data.get("symbol")
        if symbol and "." in str(symbol) and (span := definition_span(full, str(symbol))):
            return "\n".join(full.split("\n")[span[0] - 1 : span[1]]), version
        for chunk in chunk_code_symbols(src.name, path, full):
            if symbol and chunk.locator.get("symbol") == symbol:
                return chunk.text, version
        line = int(loc.data.get("line", 1))
        end = int(loc.data.get("line_end", line))
        lines = full.split("\n")
        return "\n".join(lines[line - 1 : end]) or "\n".join(lines), version
    except Exception:  # noqa: BLE001  # reported through the drift status, not guessed here
        return "", ""


def build_view(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    latest_sources: frozenset[str] = frozenset(),
    history: SourceHistory | None = None,
) -> tuple[View, list[str]]:
    rows, migration = migrate_rows(codec.read(dump_dir), pack, clock.now().isoformat())
    errors = list(migration.errors)
    rows = rows.copy()
    for name in sorted(latest_sources & {str(c["source"]) for c in rows.table("chunk")}):
        rows, outcome = chunk_rows(
            fs, pack, vcs_by_kind, evidence_adapters, rows,
            kb_dir=kb_dir, source_filter=name, only_if_changed=True,
        )
        errors.extend(outcome.errors)

    sources = {
        str(s["name"]): Source(
            name=str(s["name"]),
            kind=str(s["kind"]),
            location=str(s["location"])
            if str(s["location"]).startswith(("http://", "https://"))
            else fs.resolve_path(kb_dir, str(s["location"])),
            main_branch=str(s["main_branch"]) if s.get("main_branch") is not None else None,
            settings_json=str(s.get("settings_json") or "{}"),
        )
        for s in rows.table("source")
    }
    view = View(rows)

    def inspect(item: str, seq: int, kind: str, record: dict) -> dict:
        """Check one piece of evidence; record it when stale, re-anchor it when moved."""
        spec = pack.evidence_kinds.get(kind)
        adapter_name = spec.adapter if spec else kind
        adapter = evidence_adapters.get(adapter_name)
        src = sources.get(str(record["source"]))
        if adapter is None or src is None:
            return record
        loc = anc = None
        try:
            loc = Locator(kind=adapter_name, data=json.loads(str(record["locator_json"])))
            anc = Anchor(kind=adapter_name, data=json.loads(str(record["anchor_json"])))
            drift = adapter.is_current(src, loc, anc)
            status, detail = drift.status, drift.detail
        except Exception as exc:  # noqa: BLE001  # unverifiable is "could not check", never "gone"
            status, detail, drift = DriftStatus.UNCHECKED, str(exc), None
        if status == DriftStatus.MOVED and drift and drift.new_locator and drift.new_anchor:
            return dict(record, locator_json=drift.new_locator.to_json(), anchor_json=drift.new_anchor.to_json())
        if status == DriftStatus.SUPERSEDED and drift:
            new = adapter.format(loc, drift.new_anchor) if drift.new_anchor else detail
            view.superseded[(item, seq)] = new
        if status in _STALE:
            data = loc.data if loc else {}
            where, _ = extract_version_and_locator(adapter_name, data, anc.data if anc else {})
            recorded = _recorded(adapter, src, loc, anc, history) if loc and anc else ""
            current, version = ("", "")
            if status != DriftStatus.GONE and loc:
                current, version = _current(adapter, src, loc, recorded)
            view.stale.setdefault(item, []).append(
                {
                    "id": item,
                    "seq": str(seq),
                    "source": src.name,
                    "locator": where,
                    "status": status.value,
                    "detail": detail,
                    "recorded": mask_values(recorded, code=adapter_name == "code"),
                    "current": mask_values(current, code=adapter_name == "code"),
                    "current_version": version,
                }
            )
        return record

    code = {
        n: s for n, s in sources.items()
        if ((k := pack.evidence_kinds.get(s.kind)) and k.adapter or s.kind) == "code"
    }
    if (code_vcs := vcs_by_kind.get("code")) is not None:
        prefetch_cited(code_vcs, code, [*rows.table("evidence"), *rows.table("chunk")])
    checked = [inspect(str(e["row_key"]), int(e["seq"]), str(e["kind"]), e) for e in rows.table("evidence")]
    rows.set_table("evidence", checked)
    chunks = [
        inspect(str(c["chunk_id"]), 0, sources[str(c["source"])].kind if str(c["source"]) in sources else "", c)
        for c in rows.table("chunk")
    ]
    rows.set_table("chunk", chunks)
    for item in view.stale:
        if ":" not in item:
            continue
        table, key = parse_row_key(item)
        row = rows.get(table, key)
        if row is not None and row.get("confidence") in ("confirmed", TOOL_CHECKED):
            rows.upsert(table, dict(row, confidence="heuristic"))
            view.downgraded.append(item)
    errors.extend(validate_rows(rows, pack))
    return view, errors


def without_stale(view: View) -> Rows:
    """The rows a default search may see: changed, gone and unchecked items are left out."""
    rows = view.rows.copy()
    stale = set(view.stale)
    nodes = {str(n["id"]) for n in rows.table("node") if row_key_for_row("node", n) in stale}
    chunks = {str(c["chunk_id"]) for c in rows.table("chunk") if str(c["chunk_id"]) in stale}
    keep = {
        "node": lambda r: str(r["id"]) not in nodes,
        "edge": lambda r: row_key_for_row("edge", r) not in stale
        and str(r["src"]) not in nodes
        and str(r["dst"]) not in nodes,
        "chunk": lambda r: str(r["chunk_id"]) not in chunks,
        "chunk_node": lambda r: row_key_for_row("chunk_node", r) not in stale
        and str(r["chunk_id"]) not in chunks
        and str(r["node_id"]) not in nodes,
        "node_concept": lambda r: str(r["node_id"]) not in nodes,
    }
    for table, wanted in keep.items():
        rows.set_table(table, [r for r in rows.table(table) if wanted(r)])
    alive = {row_key_for_row(t, r) for t in REVIEWABLE_TABLES for r in rows.table(t)}
    for table in ("evidence", "review"):
        rows.set_table(table, [r for r in rows.table(table) if str(r["row_key"]) in alive])
    return rows


def _cited_items(bundle: dict) -> list[str]:
    items: list[str] = []
    for data in bundle.values():
        kind = data.get("kind")
        entries = list(data.get("items", []))
        edges = entries if kind == "edges" else list(data.get("edges", []))
        items += [f"edge:{e.get('src')}|{e.get('rel')}|{e.get('dst')}" for e in edges]
        if kind == "edges":
            continue
        for entry in entries + list(data.get("chunk_hits", [])):
            if entry.get("row_key"):
                items.append(str(entry["row_key"]))
            elif entry.get("chunk_id"):
                items.append(str(entry["chunk_id"]))
            elif entry.get("id"):
                identifier = str(entry["id"])
                items.append(identifier if kind == "sources" else f"node:{identifier}")
    return list(dict.fromkeys(items))


def query_view(
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    view: View,
    *,
    kb_dir: str,
    dump_dir: str,
    include_stale: bool = False,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
) -> ViewQuery:
    """Search the view. Stale items that match are reported apart unless `include_stale`."""
    include_stale = include_stale or bool(plan and any(step.op == "Drift" for step in plan.steps))
    fingerprint = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
    labels = {item: f" [{entries[0]['status']}]" for item, entries in view.stale.items()}

    def run(rows: Rows) -> QueryOutcome:
        store.rebuild(rows, pack, fingerprint)
        return execute_query(
            fs=fs, codec=codec, store=store, clock=clock, pack=pack,
            evidence_adapters=evidence_adapters, kb_dir=kb_dir, dump_dir=dump_dir,
            question=question, plan=plan, use_alignment=use_alignment, cache=cache,
            check_store_fresh=False, item_labels=labels,
        )

    full = run(view.rows)
    if not full.ok:
        return ViewQuery(full, [], [])
    cited = _cited_items(full.bundle)
    matched = [entry for item in cited for entry in view.stale.get(item, [])]
    outcome = full if include_stale or not view.stale else run(without_stale(view))
    changed = [e for e in matched if e["status"] != DriftStatus.GONE.value]
    gone = [e for e in matched if e["status"] == DriftStatus.GONE.value]
    if matched:
        lines = outcome.rendered_text.split("\n")
        lines.insert(1, f"NOTICE: the original has changed for {len(matched)} evidence item(s)")
        if changed:
            lines.append(f"[Changed originals] {len(changed)} item(s), not verified")
            lines.extend(render_stale(changed))
        if gone:
            count = len({e["id"] for e in gone})
            lines.append(f"gone: {count} item(s) whose source no longer exists (--include-stale lists them)")
        outcome.rendered_text = "\n".join(lines)
    return ViewQuery(outcome, changed, gone)
