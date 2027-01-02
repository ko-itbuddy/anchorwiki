"""Verification checks C1-C22. Every check fails on empty input; C15 to C22 may have nothing to check.

The checks that need nothing but rows and texts are in `domain/checks.py`; here are those that read or ask something.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
import json
from typing import Any

from gungye_wiki.application.documents_behind_uc import DocumentReading, DocumentsBehind, documents_behind
from gungye_wiki.application.drawn_again_uc import drawn_again, files_now
from gungye_wiki.application.index_uc import source_status, unaccounted_calls
from gungye_wiki.application.misread import misread_rows
from gungye_wiki.application.migrate_uc import check_migrations, listed_held, listed_reviews, still_held
from gungye_wiki.application.prefetch import prefetch_cited
from gungye_wiki.application.project_uc import project_agents
from gungye_wiki.application.proof_uc import CitedCode, kept_without_call, rows_without_proof
from gungye_wiki.application.links_uc import all_states
from gungye_wiki.application.cut_files import StoredPieces, _clean_detail, screened_drift
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.application.sources import COMMIT_MISSING, LOCAL_ONLY, cited_commit_state, own_sources, resolve_source, stale_directive_notes
from gungye_wiki.application.times_check_uc import times_and_deletions, unusable_keys
from gungye_wiki.domain import checks, copied_text
from gungye_wiki.domain.checks import C3 as C3, C4 as C4, C6 as C6, C7, C8, C9 as C9, C10 as C10, CheckResult
from gungye_wiki.domain.chunking import TITLES_MODE
from gungye_wiki.domain.checks import missing_inputs as missing_inputs
from gungye_wiki.domain.documents import DOCUMENT, is_mention
from gungye_wiki.domain.decision import lost_originals, stored_problems
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.grouping import NO_GROUPER
from gungye_wiki.domain.index_type import INDEX
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.links import without_links
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source, StoreUnreadableError
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings, document_of, piece_texts, values_by_kind
from gungye_wiki.domain.redaction import can_be_masked, find_values, is_code_path, stored_values
from gungye_wiki.domain.node_id import pending_old_ids
from gungye_wiki.domain.not_seen import INSTEAD, closed_place
from gungye_wiki.domain.refuted import without_refuted
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.source_state import REMOVED
from gungye_wiki.domain.table_files import digits_of, name_of, table_of
from gungye_wiki.domain.writer_rules import FILLS_NO_GAP, unchecked_imports, unpaired_hand_rows
from gungye_wiki.ports.protocols import (
    DumpCodec,
    DumpState,
    EvidenceAdapter,
    KnowledgeStore,
    PeerGuard,
    PeerKB,
    Projection,
    RowChecker,
    VersionControl,
    WorkspaceFS,
)


def stored_personal(pieces: Collection[Mapping[str, object]], settings: Settings) -> list[tuple[str, str, str, int]]:
    """(source, document, kind, number of different values) of the personal data in stored pieces.

    Allowed documents and code are left out, and pieces whose text is not here.
    """
    found: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for piece in pieces:
        if piece["text"] is None:
            continue
        try:
            locator = json.loads(str(piece["locator_json"]))
        except ValueError:  # the checks name such a piece
            continue
        source, document = str(piece["source"]), document_of(locator)
        if (source, document) in settings.allowed or ("url" not in locator and is_code_path(document)):
            continue
        for text in piece_texts(str(piece["text"]), locator):
            found[(source, document)] |= values_by_kind(text, settings.patterns)
    counts = Counter((source, document, kind) for (source, document), values in found.items() for kind, _ in values)
    return sorted((*key, number) for key, number in counts.items())


def copied_originals(
    fs: WorkspaceFS, rows: Rows, pack: Pack, kb_dir: str, own_folder: Callable[[str], bool], only: Collection[str] | None = None,
) -> copied_text.Looked:
    """Rows and wiki pages that repeat what they cite; `own_folder` says of a place whether it lies in the KB's repository."""
    sources = {str(s["name"]): s for s in own_sources(rows.table("source"))}

    @cache
    def exempt(name: str) -> bool:
        return name in sources and own_folder(resolve_source(sources[name], kb_dir, fs).location)

    def is_page(name: str) -> bool:
        kind = str(sources[name]["kind"]) if name in sources else "code"
        spec = pack.evidence_kinds.get(kind)
        return (spec.adapter if spec else kind) != "code" and exempt(name)

    return copied_text.look(rows.table, exempt, is_page) if only is None else copied_text.look_at(rows, exempt, only)


def files_not_in_git(
    fs: WorkspaceFS, rows: Rows, kb_dir: str, read_in_place: Callable[[str], bool], not_committed: Callable[[Source, Collection[str]], list[str]],
) -> list[tuple[str, int]]:
    """(source, how many of the files of its passages are not committed), for the sources that are read before a commit."""
    found = []
    for raw in own_sources(rows.table("source")):
        src = resolve_source(raw, kb_dir, fs)
        if src.kind == LESSONS or not read_in_place(src.location):
            continue
        files = set()
        for piece in rows.table("chunk"):
            if piece["source"] == src.name:
                with suppress(ValueError):  # the checks name such a piece
                    files.add(document_of(json.loads(str(piece["locator_json"]))))
        if (files := files - {""}) and (apart := not_committed(src, files)):
            found.append((src.name, len(apart)))
    return found


def _migrations(fs: WorkspaceFS, kb_dir: str, rows: Rows, pack: Pack) -> CheckResult:
    """C2."""
    errors = check_migrations(rows, pack)
    stray, _ = pending_old_ids(rows, pack, listed_held(fs, kb_dir), listed_reviews(fs, kb_dir))
    if stray:
        errors.append(
            f"{len(stray)} pre-0.2.0 id(s) to migrate, e.g. {', '.join(stray[:3])}; "
            "run: uv run scripts/migrate.py --ids --apply --kb <dir>"
        )
    if errors:
        return CheckResult("C2_migrations", False, "; ".join(errors))
    held = still_held(fs, kb_dir, rows, pack)
    detail = f"{len(pack.migrations)}" + (f" (held={len(held)}: rows that wait for a choice)" if held else "")
    return CheckResult("C2_migrations", True, detail)


@dataclass
class _Looked:
    """What the originals say of the evidence: why C7 and C8 fail, and what was counted."""

    moved_on: list[str] = field(default_factory=list)  # C7
    unservable: list[str] = field(default_factory=list)  # C8
    headings: list[str] = field(default_factory=list)
    publication: list[str] = field(default_factory=list)
    warns: int = 0
    stale: int = 0
    unchecked: int = 0
    waived: int = 0  # among the unchecked: of sources that the caller lets be unread
    taken_out: int = 0  # of files that a person took out of the wiki: nobody compares them, and that is no fault
    closed: list[str] = field(default_factory=list)  # evidence in a file that is closed by its name
    elsewhere: list[str] = field(default_factory=list)  # content that is not on this computer
    unproved: list[str] = field(default_factory=list)  # of those, what a merge cannot rest on
    gone: dict[str, str] = field(default_factory=dict)  # row key -> source:path of an original that is not there
    not_there: dict[str, None] = field(default_factory=dict)  # documents that recorded facts cite and that are not there
    lessons: dict[str, _Looked] = field(default_factory=dict)  # the same of each source of lessons, until it is known whether its files were read

    def add(self, more: _Looked) -> None:
        self.moved_on += more.moved_on
        self.unservable += more.unservable
        self.headings += more.headings
        self.publication += more.publication
        self.warns += more.warns
        self.stale += more.stale
        self.unchecked += more.unchecked
        self.closed += more.closed
        self.elsewhere += more.elsewhere
        self.unproved += more.unproved
        self.gone |= more.gone
        self.not_there |= more.not_there


def _cited_row(rows: Rows, by_key: dict[str, dict[tuple[Any, ...], dict[str, Any]]], row_key: str) -> tuple[str, dict[str, Any] | None]:
    """The table and the row that evidence stands for; `by_key` keeps the tables that were looked into."""
    try:
        table, key = parse_row_key(row_key)
        if table not in by_key:
            by_key[table] = rows.by_key(table)
    except ValueError:
        return "", None
    return table, by_key[table].get(key)


def _look_at(ev: dict[str, Any], found: _Looked, adapter_name: str, adapter: EvidenceAdapter, src: Source, stored_pieces: StoredPieces,
             table: str, row: dict[str, Any] | None, code_vcs: VersionControl | None = None) -> None:
    """Ask the original of one piece of evidence whether it still says this and may be shown."""
    loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
    gye = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
    conf = row.get("confidence", "heuristic") if row is not None else "heuristic"
    try:
        drift = adapter.is_current(src, loc, gye)
        drift, _ = screened_drift(adapter_name, adapter, src, loc, gye, drift, stored_pieces, detail_with_notice=True)
        servable = drift.kept_elsewhere or adapter.is_servable(src, gye, as_of=None)  # nothing to compare it with here
    except (RuntimeError, OSError, ValueError) as exc:
        detail = str(exc)
        if adapter_name not in ("code", "kb"):
            detail = _clean_detail(detail, stored_pieces.settings.patterns)
        drift, servable = Drift(status=DriftStatus.UNCHECKED, detail=detail), True
    if drift.status == DriftStatus.UNCHECKED and (part := closed_place(loc.data, gye.data, opens=True)):
        found.closed.append(f"{ev['row_key']}#{ev['seq']} ({part!r})")
        return
    if drift.status in (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED):
        if drift.status == DriftStatus.UNCHECKED:
            found.unchecked += 1
        else:
            found.stale += 1
        if drift.kept_elsewhere:
            found.warns += 1
            found.elsewhere.append(f"{ev['row_key']}#{ev['seq']}: {drift.detail}")
            if drift.unproved:
                found.unproved.append(found.elsewhere[-1])
        elif conf == "confirmed" or drift.unread_change:
            found.moved_on.append(f"{ev['row_key']}#{ev['seq']}: {drift.status.value} ({drift.detail})")
        else:
            found.warns += 1
            if src.settings.get("mode") == TITLES_MODE and drift.status != DriftStatus.UNCHECKED:
                found.headings.append(f"{src.name}: {drift.detail}")
    if drift.status == DriftStatus.GONE:
        found.gone[ev["row_key"]] = f"{ev['source']}:{loc.data.get('path') or loc.data.get('doc_id') or ''}"
    # The program's own row of a document that is not there, or whose folder is empty, waits for the commit or the file that settles it.
    waits = drift.status in (DriftStatus.GONE, DriftStatus.UNCHECKED) and row is not None and row.get("origin") == "extract" and conf != "confirmed" and (
        row.get("type") == DOCUMENT or is_mention(table, row))
    # the program's own rows go with the document; the facts that someone recorded stay and cite nothing
    if drift.status == DriftStatus.GONE and adapter_name not in ("code", "kb") and row is not None and row.get("origin") != "extract":
        found.not_there[f"{ev['source']}:{loc.data.get('doc_id') or loc.data.get('path') or ''}"] = None
    commit_state = cited_commit_state(code_vcs, src, str(gye.data.get("commit", ""))) if adapter_name == "code" else ""
    why = {"local_only": LOCAL_ONLY, "missing": COMMIT_MISSING}.get(commit_state, "not servable")
    if not servable and not waits or commit_state == "missing":
        detail = f"not servable ({why})" if commit_state in ("local_only", "missing") else why
        found.unservable.append(f"{ev['row_key']}#{ev['seq']}: {detail}")
    elif commit_state == "local_only":
        found.publication.append(f"{ev['row_key']}#{ev['seq']}: {why}")


def _compare_evidence(
    rows: Rows, ev_rows: list[dict[str, Any]], pack: Pack, adapters: Mapping[str, EvidenceAdapter],
    src_map: Mapping[str, Source], unreached: Mapping[str, str], may_be_unread: Collection[str], stored_pieces: StoredPieces,
    code_vcs: VersionControl | None = None,
) -> _Looked:
    found = _Looked()
    for name, why in unreached.items():
        count = sum(ev["source"] == name for ev in ev_rows)
        found.unchecked += count
        if name in may_be_unread:
            found.waived += count
            continue
        found.moved_on.append(f"source {name!r} was not checked ({count} piece(s) of evidence): {why}")
    by_key: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    for ev in ev_rows:
        if ev["source"] in unreached:
            continue
        adapter_name = pack.adapter_of(ev["kind"])
        adapter = adapters.get(adapter_name)
        src = src_map.get(ev["source"])
        if src is not None and REMOVED in src.settings:
            found.taken_out += 1
            continue
        if adapter is None or src is None:
            why = f"missing adapter {adapter_name!r}" if adapter is None else f"missing source {ev['source']!r}"
            found.moved_on.append(why)
            found.unservable.append(why)
            continue
        _look_at(ev, found.lessons.setdefault(src.name, _Looked()) if src.kind == LESSONS else found, adapter_name, adapter, src,
                 stored_pieces, *_cited_row(rows, by_key, ev["row_key"]), code_vcs)
    return found


def _with_lessons(found: _Looked, sources: Iterable[Source], adapter: EvidenceAdapter | None, read: Mapping[str, str] | None, kb_dir: str) -> str:
    """Puts what was found on lessons into `found` and gives what is to be done. The file of a lesson is the original and people write in it: what its
    rows say otherwise is a fault only where the file has been read as it is now. `read`: source -> the state of its files then, None: nobody knows."""
    again, waiting = f"uv run scripts/log.py index --kb {quoted(kb_dir)}", []
    for src in sources:
        part = found.lessons.get(src.name, _Looked())
        now = adapter.state(src) if adapter is not None and read is not None else None
        if now is None or read is None or read.get(src.name) == now:
            if part.unservable:
                keys = ", ".join(one.partition("#")[0] for one in part.unservable[:5])
                more = f" and {len(part.unservable) - 5} more" if len(part.unservable) > 5 else ""
                part.unservable = [f"{len(part.unservable)} row(s) of {src.name!r} have lessons that its files, read as they are now, do not say: {keys}{more}; this names what to do with each: {again}"]
            found.add(part)
            continue
        other = f"; {len(part.unservable)} row(s) are of lessons that they say otherwise or no more" if part.unservable else ""
        waiting.append(f"the files of {src.name!r} have changed since they were read here{other}. That is no error; this reads them again: {again}")
    return "; ".join(waiting)


def _evidence(
    fs: WorkspaceFS, kb_dir: str, rows: Rows, ev_rows: list[dict[str, Any]], pack: Pack,
    adapters: Mapping[str, EvidenceAdapter], code_vcs: VersionControl | None, unreached: Mapping[str, str], gone: dict[str, str],
    may_be_unread: Collection[str], lessons_read: Mapping[str, str] | None, merge_gate: bool,
) -> list[CheckResult]:
    """C7 and C8: the evidence still says what it said, and may be shown."""
    if not ev_rows:
        not_looked = "; ".join(f"source {name!r} was not checked: {why}" for name, why in unreached.items() if name not in may_be_unread)
        return [
            CheckResult(C7, False, not_looked or checks.NO_EVIDENCE_YET, empty=not not_looked),
            CheckResult(C8, False, checks.NO_EVIDENCE_YET, empty=True),
        ]
    src_map = {s["name"]: resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    code: dict[str, Source] = {}  # those that are read by git and can be reached
    if code_vcs is not None:
        code_kinds = {k for k, spec in pack.evidence_kinds.items() if spec.adapter == "code"} | {"code"}
        code = {n: s for n, s in src_map.items() if s.kind in code_kinds and n not in unreached}
        prefetch_cited(code_vcs, code, ev_rows)
    stored_pieces = StoredPieces(rows, personal_rules(fs, kb_dir), ())
    found = _compare_evidence(rows, ev_rows, pack, adapters, src_map, unreached, may_be_unread, stored_pieces, code_vcs)
    changed = _with_lessons(
        found, (s for n, s in src_map.items() if s.kind == LESSONS and n not in unreached and REMOVED not in s.settings), adapters.get(LESSONS), lessons_read, kb_dir)
    if code_vcs is not None and (wrong := misread_rows(without_refuted(rows), code_vcs, code)):
        found.moved_on.insert(
            0,
            f"{len(wrong)} row(s) hold the text of another file with a similar path, e.g. {', '.join(wrong[:3])}; "
            "run ingest.py, map.py (if this KB has a map), extract.py and build.py; "
            "what is still listed: record it again from the right file (record.py with --evidence and --instead-of <the number of its evidence>) or refute it (review.py)",
        )
    closed = f"{len(found.closed)} piece(s) of evidence stand in files that are not opened because of their names; {INSTEAD}: {', '.join(found.closed[:5])}" if found.closed else ""
    left = [f"{number} {why}" for number, why in ((found.waived, "not looked at"), (found.taken_out, "of a file that is no longer read")) if number]
    looked = f"{len(ev_rows) - found.waived - found.taken_out} of {', '.join([str(len(ev_rows)), *left])}" if left else str(len(ev_rows))
    gone_documents = (
        f"{len(found.not_there)} cited document(s) are not there: {', '.join(list(found.not_there)[:5])}; put them back, "
        "or record the fact again from where it stands now (record.py with --evidence and --instead-of <the number of its evidence>)"
    ) if found.not_there else ""
    if merge_gate:
        found.moved_on += found.unproved
    if found.moved_on:
        current = CheckResult(C7, False, "; ".join([*found.moved_on[:5], *found.headings[:5], *filter(None, [gone_documents, closed])]), stale=found.stale, unchecked=found.unchecked)
    else:
        detail = "; ".join([looked + (f" (warnings={found.warns})" if found.warns else ""), *found.headings[:5], *found.elsewhere[:5], *filter(None, [gone_documents, closed])])
        current = CheckResult(C7, True, detail, stale=found.stale, unchecked=found.unchecked, warning=bool(gone_documents or closed or found.waived or found.headings or found.elsewhere))
    unservable = found.unservable
    gone.update(found.gone)
    said = "; ".join([*(unservable[:5] or [looked]), *found.publication[:5], *filter(None, [changed])])
    return [current, CheckResult(C8, not unservable, said, warning=bool(found.waived or changed or found.publication))]


def _projection(fs: WorkspaceFS, projections: list[Projection] | None) -> CheckResult:
    """C11: as scripts/project.py --check, but what other tools added to a shared settings file is theirs."""
    if not projections:
        return CheckResult("C11_projection_current", False, "empty input")
    result = project_agents(fs, list(projections), check_only=True, shared=True)
    detail = str(result.files) if result.ok else "; ".join(result.diffs[:5])
    return CheckResult("C11_projection_current", result.ok, detail)


def _stored_values(fs: WorkspaceFS, kb_dir: str, rows: Rows, in_deletions: list[tuple[str, dict[str, Any]]]) -> CheckResult:
    """C14: no sensitive value is stored in the dumps or the committed web snapshots."""
    dumps = fs.join_path(kb_dir, "dumps")
    files = [name for path in fs.list_files(dumps, "*.sql") if (name := name_of(path[len(dumps):].replace("\\", "/").strip("/"))) is not None]
    places = stored_values(rows, in_deletions, {table_of(name): digits_of(name) for name in files})
    snap_dir = fs.join_path(kb_dir, "snapshots")
    for path in fs.list_files(snap_dir, "*.txt") + fs.list_files(snap_dir, "*.md"):
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        places += [f"snapshots/{name}:{f.line} ({f.kind})" for f in find_values(fs.read_text(path))]
    total = sum(rows.counts().values())
    if places:
        more = f"; +{len(places) - 20} more" if len(places) > 20 else ""
        if can_be_masked(rows, in_deletions):
            more += f". To write rows without the value run{in_powershell(kb_dir)}: uv run scripts/update.py --kb {quoted(kb_dir)}"
        return CheckResult("C14_stored_values", False, "; ".join(places[:20]) + more)
    return CheckResult("C14_stored_values", bool(total), str(total) if total else "empty input")


def _sources_indexed(
    fs: WorkspaceFS, kb_dir: str, rows: Rows, pack: Pack, code_vcs: VersionControl | None, unreached: Mapping[str, str],
    fallback_ok: Mapping[str, str], server_versions: Mapping[str, str], merge_gate: bool, own_reader: Mapping[str, str],
    may_be_unread: Collection[str], documents: DocumentsBehind,
) -> CheckResult:
    """C15: every code source is indexed and every committed document is read. Being behind is a failure only before a merge."""
    if code_vcs is None:
        return CheckResult("C15_sources_indexed", False, "empty input (no version control)")
    waived = sorted(unreached.keys() & set(may_be_unread))
    statuses = [s for s in source_status(rows, pack, code_vcs, fs, kb_dir, unreached, own_reader) if s.source not in waived]
    read_by_us = [s for s in statuses if not s.own_reader]
    parsed = [s.source for s in read_by_us if s.parsed]
    missing = [s.problem for s in statuses if s.problem]
    missing += [text for s in read_by_us for text in s.other_versions(server_versions)]
    missing += [
        f"{name}: read by parsing without its language server, and kb.toml [fallback_ok] gives no reason for it"
        for name in parsed
        if not fallback_ok.get(name)
    ]
    behind = [s.lag for s in statuses if not s.problem and s.lag]
    fix = (
        "run: uv run scripts/extract.py --kb <dir>"
        " and, for web, Spring, Laravel, C#, Lua and Luau code: uv run --extra map scripts/map.py --kb <dir>"
    )
    if INDEX not in pack.node_types:
        fix = f"pack {pack.name!r} has no node type {INDEX!r}; copy it from packs/code-repo/types.toml"
    n_gaps = sum(sum(s.open_gaps.values()) for s in statuses)
    found = missing + behind
    counts = f"open gaps={n_gaps}" + (f", read without a language server={len(parsed)}" if parsed else "")
    said = [*found[:5], fix] if found else []
    if documents.behind:
        said += [*documents.behind[:5], "run: uv run scripts/update.py --kb <dir>"]
    detail = "; ".join(said) if said else f"{len(statuses)} ({counts})"
    for status in statuses:
        if status.open_gaps:
            detail += f"; {status.source}: " + ", ".join(f"{reason}={n}" for reason, n in sorted(status.open_gaps.items()))
        if status.excluded:
            detail += f"; {status.source} excluded: " + ", ".join(f"{kind}={len(at)}" for kind, at in sorted(status.excluded.items()))
    look = [f"kb.toml [own_reader] names {name!r}, which is no registered code source" for name in sorted(own_reader.keys() - {s.source for s in statuses} - set(waived))]
    look += [f"source {name!r} was not looked at" for name in waived]
    look += [f"{s.source}: Gungye Wiki can read {s.left_out} of its files, and [own_reader] leaves them out" for s in statuses if s.left_out]
    if not found:
        detail += "".join(f"; {s.source} is read by {s.own_reader!r}" for s in statuses if s.own_reader)
    if not found and read_by_us and not any(rule.source_kind == "code" for rule in pack.extractors):
        detail += f"; pack {pack.name!r} has no extractor for code, so no function is known unless map.py read it"
    look += documents.not_compared
    red = bool(missing) or (merge_gate and bool(behind or documents.behind))
    detail = "; ".join([*look[:5], detail, *documents.not_kept[:5]])
    return CheckResult("C15_sources_indexed", not red, detail, warning=bool(behind or documents.behind or parsed or look))


def _hand_relations(
    fs: WorkspaceFS, kb_dir: str, own: Rows, pack: Pack, adapter: EvidenceAdapter | None, unreached: Mapping[str, str]
) -> CheckResult:
    """C16: a relation that tools draw was written by hand only to fill a gap, or on a person's word."""
    unpaired, n_hand = unpaired_hand_rows(own, pack)
    code = None if adapter is None else CitedCode(fs, own, pack, adapter, kb_dir)
    unproven = [] if code is None else rows_without_proof(own, code, unreached)
    kept = [] if code is None else kept_without_call(own, code, unreached)
    unpaired += kept
    detail = "; ".join(unpaired[:5]) or str(n_hand)
    if kept or any(p.endswith(FILLS_NO_GAP) and p.startswith("edge:") for p in unpaired):
        detail += (
            ". Is a relation right: cite the line of the call (record.py show --row '<this relation>' prints the row;"
            " record.py edge --json '<that row>' --evidence <source>:<path>:<line>),"
            " then have it reviewed (review.py next --row-key '<this relation>') and promote.py; for a relation of a person (origin owner) cite the document that says so"
            " instead (--evidence <source>:<document>:<heading>). Is it wrong: review.py add --verdict refuted")
    if unproven:
        detail += f"; {len(unproven)} row(s) do not cite the line they rest on, write them again with it: " + "; ".join(unproven[:5])
    if lost := unaccounted_calls(own):
        detail = "; ".join([*lost[:5], "a mistake of this program: report it, then draw the map again with a corrected version", detail])
    if waiting := unchecked_imports(own, pack):
        detail += (f"; {len(waiting)} came by import and nobody has checked them: {', '.join([*waiting][:5])}; map.py draws those that the code shows, "
                   "and a person confirms one with review.py add --by-person")
    return CheckResult("C16_hand_relations", not (unpaired or lost), detail, warning=bool(unproven or waiting))


def _decisions(own: Rows, pack: Pack, gone: Mapping[str, str], directives: list[str]) -> CheckResult:
    """C17: decisions say what a reader needs, replace each other in no circle, and cite what is there."""
    wrong, unclear, n_decisions = stored_problems(own, pack)
    unclear = [*lost_originals(own, pack, gone), *unclear]
    detail = "; ".join([*wrong[:5], *unclear[:5], *directives[:5]]) or str(n_decisions)
    return CheckResult("C17_decisions", not wrong, detail, warning=bool(unclear or directives))


def _other_kbs(peers: PeerGuard, rows: Rows, in_deletions: list[tuple[str, dict[str, Any]]], purged: Collection[str]) -> CheckResult:
    """C18: nothing here tells of another KB what this one may not say."""
    broken, looked, cut = peers.check(rows, in_deletions, purged)
    more = f"; +{len(broken) - 5} more" if len(broken) > 5 else ""
    return CheckResult("C18_other_kbs", not broken, "; ".join(broken[:5]) + more if broken else looked, warning=cut)


def _times(
    fs: WorkspaceFS, kb_dir: str, codec: DumpCodec, dumps: DumpState, dump_dir: str, now: datetime | None,
    code_vcs: VersionControl | None, unreached: Mapping[str, str],
) -> CheckResult:
    """C19: deletions and times agree with the rows."""
    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(dumps.rows.table("source")) if s["name"] not in unreached}
    again = drawn_again(dumps, files_now(sources, code_vcs))
    return CheckResult("C19_times_and_deletions", *times_and_deletions(fs, codec, dumps, dump_dir, now, again))


def _links(rows: Rows, folders: PeerKB | None) -> CheckResult:
    """C20: what the links lead to is still there and says what it said."""
    links = [] if folders is None else all_states(rows, folders)
    mixed = [f"{x.link.row_key}: {x.why}" for x in links if x.link.mixed_up]
    lost = [f"{x.link.row_key} -> {x.kb}: {x.status} ({x.why})" for x in links if x.status in ("changed", "gone") and not x.link.waits]
    unseen = [f"{x.link.row_key}: not looked at ({x.why})" for x in links if x.status == "unchecked" and not x.link.mixed_up]
    unseen += [f"{x.link.row_key}: found by a scan, not reviewed, and {x.status} there since; link.py scan {quoted(x.link.kb)} --apply brings it up to date"
               for x in links if x.link.waits and x.status in ("changed", "gone")]
    detail = "; ".join([*mixed[:5], *lost[:5], *unseen[:5]]) or (str(len(links)) if links else "no links to other knowledge bases")
    if lost:
        detail += ". Look at the item there, then link it again (link.py add) or take the link away (link.py remove)"
    if mixed:
        detail += (
            ". Two knowledge bases got one name here, often by a merge. For each link: put the right one on your list (peers.py add), "
            "link.py add <node> <its name on your list> <item> --as <a new name here>, then link.py remove <node> <the old name> <item> --reason <why>")
    return CheckResult("C20_links", not (lost or mixed), detail, warning=bool(unseen))


def run_checks(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore | None,
    pack: Pack | None,
    check_rows: RowChecker,
    kb_dir: str,
    dump_dir: str,
    evidence_adapters: dict[str, EvidenceAdapter] | None = None,
    projections: list[Projection] | None = None,
    enable_evidence_checks: bool = False,
    enable_review_checks: bool = False,
    enable_projection_check: bool = False,
    enable_index_check: bool = False,
    code_vcs: VersionControl | None = None,
    merge_gate: bool = False,
    fallback_ok: Mapping[str, str] | None = None,
    defer_promotion: str = "",  # why `kb.toml` says that nothing is confirmed for now
    own_reader: Mapping[str, str] | None = None,  # source -> the program of the user that reads it
    server_versions: Mapping[str, str] | None = None,  # the pinned language servers
    unreached: Mapping[str, str] | None = None,  # sources that could not be reached: named, never opened
    peers: PeerGuard | None = None,
    now: datetime | None = None,
    grouper: str = NO_GROUPER,  # the name in kb.toml; no check loads the algorithm
    folders: PeerKB | None = None,
    may_be_unread: Collection[str] = (),  # sources that fail no check when they are among the unreached: their evidence is counted as not looked at
    lessons_read: Mapping[str, str] | None = None,  # source of lessons -> the state of its files when the index of this computer read them last
    documents: DocumentReading | None = None,  # none: sources of documents are not compared
) -> list[CheckResult]:
    unreached = unreached or {}
    results = [checks.pack_valid(pack)]
    if pack is None:
        return results

    with codec.look(dump_dir) as look:
        dumps = look.whole()
    rows = dumps.rows
    if bad := unusable_keys(codec, rows):
        more = f"; +{len(bad) - 5} more" if len(bad) > 5 else ""
        results.append(CheckResult("C5_rows_match_pack", False, f"{'; '.join(bad[:5])}{more}. This program never writes such a row; nothing else was checked"))
        return results
    deletions = codec.settled(dumps)
    in_deletions = list(deletions.held())  # C14 and C18 look at what is deleted as well, it is in the files
    own = without_links(rows)  # a link has a check of its own: C20
    results.append(_migrations(fs, kb_dir, rows, pack))

    gone: dict[str, str] = {}
    unreadable = ""
    try:
        term_rules = store.term_rules() if store is not None else []
    except StoreUnreadableError as exc:
        unreadable, store, term_rules = str(exc), None, []
    stored = store.fingerprint() if store is not None else None
    results.append(checks.inputs_present(own, rows, pack, len(term_rules), bool(unreadable) or stored is None, unreached))
    c4 = checks.store_fresh(pack, dumps.fingerprint, stored, unreadable)
    results.append(c4)
    expected_fp = compute_fingerprint(pack.raw_fingerprint, dumps.fingerprint)
    if (
        c4.ok
        and store is not None
        and bool(own.table("node") or own.table("source"))
        and own.counts() == rows.counts()
        and getattr(check_rows, "uses_sqlite_store", False)
        and callable(verified := getattr(store, "verified_for", None))
        and verified(expected_fp, pack)
    ):
        results.append(CheckResult(checks.C5, True, str(sum(rows.counts().values()))))
    else:
        results.append(checks.rows_match_pack(own, rows, pack, check_rows))
    results.append(checks.references(own, rows, store.integrity_check if store is not None and stored is not None else None))

    if enable_evidence_checks:
        results += _evidence(fs, kb_dir, rows, own.table("evidence"), pack, evidence_adapters or {}, code_vcs, unreached, gone, may_be_unread, lessons_read, merge_gate)
    if enable_review_checks:
        results += [checks.confirmed_reviewed(rows, defer_promotion), checks.no_isa_cycles(rows)]
    if enable_projection_check:
        results.append(_projection(fs, projections))
    results.append(checks.dump_format(rows, dumps.format_errors))
    fast_layers = getattr(fs, "check_layers", None)
    results.append(checks.layers_outcome(*fast_layers()) if fast_layers else checks.layers(fs.load_layer_sources()))
    results.append(_stored_values(fs, kb_dir, rows, in_deletions))
    if enable_index_check:
        behind = DocumentsBehind() if documents is None else documents_behind(fs, pack, rows, evidence_adapters or {}, documents, kb_dir=kb_dir)
        results.append(_sources_indexed(fs, kb_dir, rows, pack, code_vcs, unreached, fallback_ok or {}, server_versions or {}, merge_gate, own_reader or {},
                                        may_be_unread, behind))
    results.append(_hand_relations(fs, kb_dir, own, pack, (evidence_adapters or {}).get("code"), unreached))
    results.append(_decisions(own, pack, gone, stale_directive_notes(fs, kb_dir, own, pack, skipped=unreached)))
    if peers is not None:
        results.append(_other_kbs(peers, rows, in_deletions, deletions.purged_keys()))
    results.append(_times(fs, kb_dir, codec, dumps, dump_dir, now, code_vcs, unreached))
    results.append(_links(rows, folders))
    results.append(checks.groups(rows, pack, grouper, merge_gate))
    results.append(checks.function_names(rows))
    return results
