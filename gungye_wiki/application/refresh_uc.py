"""Refresh use case: re-anchor moved evidence, revision-first doc refresh, downgrade changed/gone."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.fetch_uc import load_fetch_stamp
from gungye_wiki.application.ingest_uc import NAMES_FILE
from gungye_wiki.application.prefetch import prefetch_cited
from gungye_wiki.application.cut_files import StoredPieces, _clean_detail, screened_drift
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.chunking import TITLES_MODE, chunk_markdown_sections, chunk_markdown_titles
from gungye_wiki.domain.freshness import require_fresh_fetch
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.not_seen import FOLDER_CLOSED, why_unreadable
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.stale_note import Compared, Seen
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, RevisionedDocPort, VersionControl, WorkspaceFS
from gungye_wiki.ports.rows import Look, Why


@dataclass(frozen=True)
class RefreshOutcome:
    ok: bool
    exit_code: int
    moved: int
    downgraded: list[str]
    superseded: list[str]
    errors: list[str]
    skipped_docs: list[str] | None = None
    refetched_docs: list[str] | None = None
    refused: tuple[Refusal, ...] = ()
    unchecked: dict[str, tuple[int, str]] = field(default_factory=dict)  # source -> evidence that was not compared, and why the first was not


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _downgrade_row(working: Rows, row_key: str, downgraded: list[str]) -> None:
    try:
        tname, pk_parts = parse_row_key(row_key)
        trow = working.get(tname, pk_parts)
        if trow is not None and trow.get("confidence") == "confirmed":
            trow["confidence"] = "heuristic"
            working.upsert(tname, trow)
            downgraded.append(row_key)
    except ValueError:
        pass


def _dated_by_git(adapter: EvidenceAdapter, src: Source, loc: Locator, gye: Anchor) -> bool:
    ask = getattr(adapter, "outdated_since", None)
    try:
        return bool(ask and ask(src, loc, gye))
    except (RuntimeError, ValueError, OSError):
        return False  # a folder outside git


@dataclass
class _Run:
    """What one refresh has found so far."""

    working: Rows
    compared: Compared
    moved: int = 0
    downgraded: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    unchecked: dict[str, tuple[int, str]] = field(default_factory=dict)
    skipped_docs: list[str] = field(default_factory=list)
    refetched_docs: list[str] = field(default_factory=list)


def _doc_groups(pack: Pack, ev_list: list[dict[str, Any]], only: Collection[str] | None) -> dict[tuple[str, str], list[int]]:
    """(source, document) -> where in `ev_list` its evidence with a revision stands."""
    groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, ev in enumerate(ev_list):
        if pack.adapter_of(ev["kind"]) != "doc" or (only is not None and ev["source"] not in only):
            continue
        loc_obj = json.loads(ev["locator_json"])
        anc_obj = json.loads(ev["anchor_json"])
        if anc_obj.get("revision"):
            doc_id = str(loc_obj.get("doc_id") or anc_obj.get("doc_id") or "")
            if doc_id:
                groups[(ev["source"], doc_id)].append(idx)
    return groups


def _compare_block(run: _Run, ev: dict[str, Any], sha_to_loc: Mapping[str, Mapping[str, Any]], was_read: bool, doc_id: str, revision: str) -> dict[str, Any]:
    """The evidence of one block of a document that has a new revision: it follows an unchanged block."""
    old_sha = str(json.loads(ev["anchor_json"]).get("sha256", ""))
    section = json.loads(ev["locator_json"]).get("section")
    unchanged = old_sha in sha_to_loc and sha_to_loc[old_sha].get("section") == section
    if run.compared and was_read:
        run.compared.saw(ev, differs=not unchanged)
    if not unchanged:  # changed or removed block: drop linked confirmed row to heuristic
        _downgrade_row(run.working, ev["row_key"], run.downgraded)
        return ev
    # Unchanged block hash: mechanically update revision/locator, keep confirmed!
    new_loc = Locator(kind="doc", data=dict(sha_to_loc[old_sha]))
    new_anc = Anchor(kind="doc", data={"doc_id": doc_id, "revision": revision, "sha256": old_sha})
    run.moved += 1
    return dict(ev, locator_json=new_loc.to_json(), anchor_json=new_anc.to_json())


def _compare_revisions(
    run: _Run, rev_port: Any, src_map: Mapping[str, Source], groups: Mapping[tuple[str, str], list[int]], ev_list: list[dict[str, Any]],
    stored_pieces: StoredPieces,
) -> set[int]:
    """Revisioned documents: ONE current_revision() call per (source, doc_id). Where in `ev_list` what was settled here stands."""
    handled: set[int] = set()
    for (src_name, doc_id), indices in sorted(groups.items()):
        src = src_map.get(src_name)
        if src is None:
            continue
        cur_rev = rev_port.current_revision(src, doc_id)
        if cur_rev is None:
            continue
        anchors = {i: json.loads(ev_list[i]["anchor_json"]) for i in indices}
        anchored_revs = {str(anchor.get("revision", "")) for anchor in anchors.values()}
        if anchored_revs == {str(cur_rev)}:
            hashed = [i for i, anchor in anchors.items() if anchor.get("sha256")]
            handled.update(hashed)
            if len(hashed) == len(indices):
                run.skipped_docs.append(f"{src_name}:{doc_id}@{cur_rev}")
            if run.compared:
                for i in hashed:
                    run.compared.saw(ev_list[i], differs=False)
            continue

        # Revision changed: fetch THIS doc once, re-split deterministically, diff block hashes.
        handled.update(indices)
        run.refetched_docs.append(f"{src_name}:{doc_id}@{cur_rev}")
        try:
            raw_text = rev_port.fetch_doc(src, doc_id, str(cur_rev))
            cut = chunk_markdown_titles if src.settings.get("mode") == TITLES_MODE else chunk_markdown_sections
            new_chunks = [] if stored_pieces.personal(src_name, doc_id, raw_text) else cut(src_name, doc_id, raw_text)
            sha_to_loc = {_sha256_text(c.text): c.locator for c in new_chunks}
            was_read = True
        except FileNotFoundError:
            sha_to_loc = {}
            was_read = False
        for i in indices:
            ev_list[i] = _compare_block(run, ev_list[i], sha_to_loc, was_read, doc_id, str(cur_rev))
    return handled


def _compare_one(run: _Run, ev: dict[str, Any], adapter_name: str, adapter: EvidenceAdapter, src: Source, stored_pieces: StoredPieces) -> dict[str, Any]:
    """Ask the original of one piece of evidence; the evidence as it is kept."""
    loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
    gye = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
    try:
        drift = adapter.is_current(src, loc, gye)
        drift, _ = screened_drift(adapter_name, adapter, src, loc, gye, drift, stored_pieces, detail_with_notice=True)
    except (OSError, RuntimeError, ValueError) as exc:
        detail = why_unreadable(exc)
        if adapter_name not in ("code", "kb"):
            detail = _clean_detail(detail, stored_pieces.settings.patterns)
        drift = Drift(status=DriftStatus.UNCHECKED, detail=detail)
    if drift.status == DriftStatus.UNCHECKED:
        count, why = run.unchecked.get(src.name, (0, drift.detail))
        run.unchecked[src.name] = (count + 1, why)
    # Code is always in git. What is gone may only be missing on this machine: that gets no note.
    if run.compared and adapter_name != "code" and drift.status in (DriftStatus.SAME, DriftStatus.MOVED, DriftStatus.CHANGED):
        run.compared.saw(ev, drift.status == DriftStatus.CHANGED, lambda: _dated_by_git(adapter, src, loc, gye))
    if drift.status == DriftStatus.MOVED and drift.new_locator and drift.new_anchor:
        run.moved += 1
        return dict(ev, locator_json=drift.new_locator.to_json(), anchor_json=drift.new_anchor.to_json())
    if drift.status == DriftStatus.SUPERSEDED:
        run.superseded.append(f"{ev['row_key']}#{ev['seq']}: {drift.detail}")
    elif drift.status in (DriftStatus.CHANGED, DriftStatus.GONE):
        _downgrade_row(run.working, ev["row_key"], run.downgraded)
    return ev


def _compare(
    rows: Rows, notes: Collection[str], fs: WorkspaceFS, clock: Clock, pack: Pack, evidence_adapters: dict[str, EvidenceAdapter], *,
    kb_dir: str, revisioned_doc: RevisionedDocPort | None, only: Collection[str] | None, code_vcs: VersionControl | None,
) -> _Run | RefreshOutcome:
    """Asks the original of every piece of evidence in `rows`; an outcome when the originals were not fetched lately."""
    sources = own_sources(rows.table("source"))
    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    fresh = require_fresh_fetch([s["name"] for s in sources if only is None or s["name"] in only], stamp, clock.now())
    if not fresh.ok:
        return RefreshOutcome(
            ok=False, exit_code=fresh.exit_code, moved=0, downgraded=[], superseded=[], errors=[fresh.message],
            skipped_docs=[], refetched_docs=[])

    src_map = {s["name"]: resolve_source(s, kb_dir, fs) for s in sources}
    stored_pieces = StoredPieces(rows, personal_rules(fs, kb_dir), ())
    run = _Run(rows.copy(), Compared(notes))
    ev_list = list(run.working.table("evidence"))

    doc_adapter = evidence_adapters.get("doc")
    doc_groups = _doc_groups(pack, ev_list, only)
    rev_port: Any = revisioned_doc
    if rev_port is None and getattr(doc_adapter, "revision_port", None) is not None:
        rev_port = doc_adapter
    handled = set() if rev_port is None else _compare_revisions(run, rev_port, src_map, doc_groups, ev_list, stored_pieces)

    if code_vcs is not None:
        code_kinds = {k for k, spec in pack.evidence_kinds.items() if spec.adapter == "code"} | {"code"}
        prefetch_cited(
            code_vcs, {n: s for n, s in src_map.items() if s.kind in code_kinds and (only is None or n in only)}, ev_list)
    updated_ev = []
    for idx, ev in enumerate(ev_list):
        if idx not in handled and (only is None or ev["source"] in only):
            adapter_name = pack.adapter_of(ev["kind"])
            adapter = evidence_adapters.get(adapter_name)
            src = src_map.get(ev["source"])
            if adapter is not None and src is not None:
                ev = _compare_one(run, ev, adapter_name, adapter, src, stored_pieces)
        updated_ev.append(ev)

    run.working.set_table("evidence", updated_ev)
    return run


def refresh_evidence(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    revisioned_doc: RevisionedDocPort | None = None,
    only: Collection[str] | None = None,
    code_vcs: VersionControl | None = None,
) -> RefreshOutcome:
    """`only` limits it to the evidence from these sources; with `code_vcs` the cited code is read in one go.

    The originals are asked before the unit of work opens; again inside it when somebody wrote to the KB meanwhile."""

    def compare(unit: Look) -> _Run | RefreshOutcome:
        return _compare(unit.everything(), unit.notes(), fs, clock, pack, evidence_adapters, kb_dir=kb_dir, revisioned_doc=revisioned_doc,
                        only=only, code_vcs=code_vcs)

    with codec.look(dump_dir) as look:
        mark, run = look.mark(), compare(look)
    if isinstance(run, RefreshOutcome):
        return run
    with codec.change(dump_dir) as unit:
        if unit.mark() != mark and isinstance(run := compare(unit), RefreshOutcome):
            return run
        unit.become(run.working, of=unit.mark())
        refused = unit.keep(Why(seen=run.compared.seen() if run.compared else Seen()))
    return RefreshOutcome(
        ok=True,
        exit_code=0,
        moved=run.moved,
        downgraded=sorted(set(run.downgraded)),
        superseded=run.superseded,
        errors=[],
        refused=refused,
        skipped_docs=run.skipped_docs,
        refetched_docs=run.refetched_docs,
        unchecked=run.unchecked,
    )


def unread_originals(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, vcs_by_kind: dict[str, VersionControl], *, kb_dir: str, dump_dir: str
) -> dict[tuple[str, str], str]:
    """(source, file or folder with a / at its end) -> why it cannot be read now, of all that passages were taken from."""
    files: dict[str, set[str]] = defaultdict(set)
    adapters = {}
    with codec.look(dump_dir, "source", "chunk") as look:
        sources, chunks = look.find("source"), look.find("chunk")
    for raw in own_sources(sources):
        spec = pack.evidence_kinds.get(raw["kind"])
        adapters[raw["name"]] = (raw, spec.adapter if spec else raw["kind"])
    for chunk in chunks:
        _, adapter = adapters.get(chunk["source"], (None, ""))
        if name := json.loads(chunk["locator_json"]).get(NAMES_FILE.get(adapter, "")):
            files[chunk["source"]].add(str(name))
    unread: dict[tuple[str, str], str] = {}
    for source, wanted in sorted(files.items()):
        raw, adapter = adapters[source]
        vcs = vcs_by_kind.get(adapter) or vcs_by_kind.get("none")
        if vcs is None:
            continue
        src = resolve_source(raw, kb_dir, fs)
        try:
            sha = vcs.head(src)
            there = sorted(wanted.intersection(vcs.list_files(src, sha)))
        except (RuntimeError, OSError):
            continue  # the whole source is away or closed, and that is told already
        for folder in vcs.closed_folders(src):
            if any(name.startswith(f"{folder}/") for name in wanted):
                unread[(source, f"{folder}/")] = FOLDER_CLOSED
        vcs.prefetch(src, sha, there)
        for name in there:
            try:
                vcs.show(src, sha, name)
            except (RuntimeError, OSError, ValueError) as exc:
                unread[(source, name)] = why_unreadable(exc)
    return unread
