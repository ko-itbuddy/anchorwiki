"""Refresh use case: re-anchor moved evidence, revision-first doc refresh, downgrade changed/gone."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import Any

from kagkit.application.locking import locks_dumps
from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.application.ingest_uc import NAMES_FILE
from kagkit.application.prefetch import prefetch_cited
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.chunking import chunk_markdown_sections
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, Drift, DriftStatus, Locator, Source
from kagkit.domain.not_seen import FOLDER_CLOSED, why_unreadable
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import Refusal
from kagkit.domain.row_hash import parse_row_key
from kagkit.domain.stale_note import Seen, subject_of
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, RevisionedDocPort, VersionControl, WorkspaceFS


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


def _downgrade_row(working: Any, row_key: str, downgraded: list[str]) -> None:
    try:
        tname, pk_parts = parse_row_key(row_key)
        trow = working.get(tname, pk_parts)
        if trow is not None and trow.get("confidence") == "confirmed":
            trow["confidence"] = "heuristic"
            working.upsert(tname, trow)
            downgraded.append(row_key)
    except ValueError:
        pass


class _Compared:
    """Which cited texts still hold and which changed, of those whose original was read just now."""

    def __init__(self, known: Collection[str]) -> None:
        self.known = known  # texts whose change was noticed before
        self.differs: set[str] = set()
        self.holds: set[str] = set()

    def saw(self, ev: dict[str, Any], differs: bool, git_knows: Callable[[], bool] = lambda: False) -> None:
        subject = subject_of(ev)
        if not differs:
            self.holds.add(subject)
        elif subject in self.known or not git_knows():
            self.differs.add(subject)

    def seen(self) -> Seen:
        # Two sources can hold one text in the same place: what differs anywhere is noted.
        return Seen(frozenset(self.differs), frozenset(self.holds - self.differs))


def _dated_by_git(adapter: EvidenceAdapter, src: Source, loc: Locator, anc: Anchor) -> bool:
    ask = getattr(adapter, "outdated_since", None)
    try:
        return bool(ask and ask(src, loc, anc))
    except (RuntimeError, ValueError, OSError):
        return False  # a folder outside git


@locks_dumps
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
    """`only` limits it to the evidence from these sources; with `code_vcs` the cited code is read in one go."""
    rows = codec.read(dump_dir)
    sources = own_sources(rows.table("source"))
    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    fresh = require_fresh_fetch([s["name"] for s in sources if only is None or s["name"] in only], stamp, clock.now())
    if not fresh.ok:
        return RefreshOutcome(
            ok=False,
            exit_code=fresh.exit_code,
            moved=0,
            downgraded=[],
            superseded=[],
            errors=[fresh.message],
            skipped_docs=[],
            refetched_docs=[],
        )

    src_map = {s["name"]: resolve_source(s, kb_dir, fs) for s in sources}
    working = rows.copy()
    compared = _Compared(codec.notes(dump_dir)) if "note" in codec.tables else None
    moved = 0
    downgraded: list[str] = []
    superseded: list[str] = []
    unchecked: dict[str, tuple[int, str]] = {}
    skipped_docs: list[str] = []
    refetched_docs: list[str] = []

    # Pre-check revisioned doc sources: ONE current_revision() call per (source, doc_id).
    doc_adapter = evidence_adapters.get("doc")
    doc_ev_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
    ev_list = list(working.table("evidence"))
    for idx, ev in enumerate(ev_list):
        kind_spec = pack.evidence_kinds.get(ev["kind"])
        ad_name = kind_spec.adapter if kind_spec else ev["kind"]
        if ad_name != "doc" or (only is not None and ev["source"] not in only):
            continue
        loc_obj = json.loads(ev["locator_json"])
        anc_obj = json.loads(ev["anchor_json"])
        if anc_obj.get("revision"):
            doc_id = str(loc_obj.get("doc_id") or anc_obj.get("doc_id") or "")
            if doc_id:
                doc_ev_groups[(ev["source"], doc_id)].append(idx)

    handled_ev_indices: set[int] = set()
    rev_port: Any = revisioned_doc
    if rev_port is None and getattr(doc_adapter, "revision_port", None) is not None:
        rev_port = doc_adapter
    if rev_port is not None:
        for (src_name, doc_id), indices in sorted(doc_ev_groups.items()):
            src = src_map.get(src_name)
            if src is None:
                continue
            cur_rev = rev_port.current_revision(src, doc_id)
            if cur_rev is None:
                continue
            handled_ev_indices.update(indices)
            anchored_revs = {
                str(json.loads(ev_list[i]["anchor_json"]).get("revision", ""))
                for i in indices
            }
            if anchored_revs == {str(cur_rev)}:
                skipped_docs.append(f"{src_name}:{doc_id}@{cur_rev}")
                if compared:
                    for i in indices:
                        compared.saw(ev_list[i], differs=False)
                continue

            # Revision changed: fetch THIS doc once, re-split deterministically, diff block hashes.
            refetched_docs.append(f"{src_name}:{doc_id}@{cur_rev}")
            try:
                raw_text = rev_port.fetch_doc(src, doc_id, str(cur_rev))
                new_chunks = chunk_markdown_sections(src_name, doc_id, raw_text)
                sha_to_loc = {_sha256_text(c.text): c.locator for c in new_chunks}
                was_read = True
            except FileNotFoundError:
                sha_to_loc = {}
                was_read = False

            for i in indices:
                ev = ev_list[i]
                anc_obj = json.loads(ev["anchor_json"])
                old_sha = str(anc_obj.get("sha256", ""))
                section = json.loads(ev["locator_json"]).get("section")
                unchanged = old_sha in sha_to_loc and sha_to_loc[old_sha].get("section") == section
                if compared and was_read:
                    compared.saw(ev, differs=not unchanged)
                if unchanged:
                    # Unchanged block hash: mechanically update revision/locator, keep confirmed!
                    new_loc = Locator(kind="doc", data=dict(sha_to_loc[old_sha]))
                    new_anc = Anchor(
                        kind="doc",
                        data={"doc_id": doc_id, "revision": str(cur_rev), "sha256": old_sha},
                    )
                    ev_list[i] = dict(
                        ev,
                        locator_json=new_loc.to_json(),
                        anchor_json=new_anc.to_json(),
                    )
                    moved += 1
                else:
                    # Changed or removed block: drop linked confirmed row to heuristic.
                    _downgrade_row(working, ev["row_key"], downgraded)

    if code_vcs is not None:
        code_kinds = {k for k, spec in pack.evidence_kinds.items() if spec.adapter == "code"} | {"code"}
        prefetch_cited(
            code_vcs,
            {n: s for n, s in src_map.items() if s.kind in code_kinds and (only is None or n in only)},
            ev_list,
        )
    updated_ev = []
    for idx, ev in enumerate(ev_list):
        if idx in handled_ev_indices or (only is not None and ev["source"] not in only):
            updated_ev.append(ev)
            continue
        kind_spec = pack.evidence_kinds.get(ev["kind"])
        adapter_name = kind_spec.adapter if kind_spec else ev["kind"]
        adapter = evidence_adapters.get(adapter_name)
        src = src_map.get(ev["source"])
        if adapter is None or src is None:
            updated_ev.append(ev)
            continue
        loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
        anc = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
        try:
            drift = adapter.is_current(src, loc, anc)
        except (OSError, RuntimeError, ValueError) as exc:
            drift = Drift(status=DriftStatus.UNCHECKED, detail=why_unreadable(exc))
        if drift.status == DriftStatus.UNCHECKED:
            count, why = unchecked.get(src.name, (0, drift.detail))
            unchecked[src.name] = (count + 1, why)
        # Code is always in git. What is gone may only be missing on this machine: that gets no note.
        if compared and adapter_name != "code" and drift.status in (DriftStatus.SAME, DriftStatus.MOVED, DriftStatus.CHANGED):
            compared.saw(ev, drift.status == DriftStatus.CHANGED, lambda: _dated_by_git(adapter, src, loc, anc))
        if drift.status == DriftStatus.MOVED and drift.new_locator and drift.new_anchor:
            ev = dict(
                ev,
                locator_json=drift.new_locator.to_json(),
                anchor_json=drift.new_anchor.to_json(),
            )
            moved += 1
        elif drift.status == DriftStatus.SUPERSEDED:
            superseded.append(f"{ev['row_key']}#{ev['seq']}: {drift.detail}")
        elif drift.status in (DriftStatus.CHANGED, DriftStatus.GONE):
            _downgrade_row(working, ev["row_key"], downgraded)
        updated_ev.append(ev)

    working.set_table("evidence", updated_ev)
    refused = codec.write(dump_dir, working, seen=compared.seen() if compared else Seen())
    return RefreshOutcome(
        ok=True,
        exit_code=0,
        moved=moved,
        downgraded=sorted(set(downgraded)),
        superseded=superseded,
        errors=[],
        refused=refused,
        skipped_docs=skipped_docs,
        refetched_docs=refetched_docs,
        unchecked=unchecked,
    )


def unread_originals(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, vcs_by_kind: dict[str, VersionControl], *, kb_dir: str, dump_dir: str
) -> dict[tuple[str, str], str]:
    """(source, file or folder with a / at its end) -> why it cannot be read now, of all that passages were taken from."""
    files: dict[str, set[str]] = defaultdict(set)
    adapters = {}
    for raw in own_sources(codec.read_table(dump_dir, "source")):
        spec = pack.evidence_kinds.get(raw["kind"])
        adapters[raw["name"]] = (raw, spec.adapter if spec else raw["kind"])
    for chunk in codec.read_table(dump_dir, "chunk"):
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
        for folder in vcs.closed_folders(src) if hasattr(vcs, "closed_folders") else ():
            if any(name.startswith(f"{folder}/") for name in wanted):
                unread[(source, f"{folder}/")] = FOLDER_CLOSED
        vcs.prefetch(src, sha, there)
        for name in there:
            try:
                vcs.show(src, sha, name)
            except (RuntimeError, OSError, ValueError) as exc:
                unread[(source, name)] = why_unreadable(exc)
    return unread
