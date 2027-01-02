"""Read side: build the current view of a KB in memory. Dumps are never written here."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from functools import lru_cache, partial
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.breaks_uc import breaks_of
from gungye_wiki.application.cut_files import StoredPieces, _clean_detail, original_notice, screened_drift
from gungye_wiki.application.fetch_uc import fetch_sources, load_fetch_stamp
from gungye_wiki.application.findings import Found, KeepsFindings, Made, read_ahead
from gungye_wiki.application.ingest_uc import chunk_rows, cut_mark
from gungye_wiki.application.links_uc import view_links
from gungye_wiki.application.look_uc import places_to_look
from gungye_wiki.application.migrate_uc import migrate_rows
from gungye_wiki.application.open_ends_uc import add_open_ends, code_not_read
from gungye_wiki.application.prefetch import prefetch_cited
from gungye_wiki.application.proven_uc import (
    Group,
    Key,
    Proven,
    group,
    key_of,
    note,
    read_note,
    still_same,
)
from gungye_wiki.application.query_uc import QueryOutcome, execute_query
from gungye_wiki.application.relations_uc import Dates, direct_relations
from gungye_wiki.application.snapshot_uc import folders_away
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.application.sync_uc import needs_fetch
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.domain.addresses import Address, addresses
from gungye_wiki.domain.answer_lines import with_notices
from gungye_wiki.domain.answer_schema import extract_version_and_locator, grade_badge
from gungye_wiki.domain.asked_value import asks_if_empty
from gungye_wiki.domain.checks import LOCAL_DOCUMENTS
from gungye_wiki.domain.can_it_be_text import lines_of_asked
from gungye_wiki.domain.chunking import TITLES_MODE, Defined, chunk_code_symbols, chunk_markdown_sections, chunk_markdown_titles
from gungye_wiki.domain.decision import (
    NOT_CHECKED,
    QUOTE_CHANGED,
    Standing,
    refuted_directly,
    standing,
)
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.disclosure import Readable
from gungye_wiki.domain.faults import RowsRefused
from gungye_wiki.domain.filters import FilterError, Page, Where
from gungye_wiki.domain.grouping import (
    GROUPING,
    NO_GROUPER,
    is_calculated,
    without_calculated,
)
from gungye_wiki.domain.links import Link, without_links
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.logical_form import QueryPlan
from gungye_wiki.domain.model import (
    REVIEWABLE_TABLES,
    TOOL_CHECKED,
    Anchor,
    Drift,
    DriftStatus,
    Locator,
    Rows,
    Source,
    row_pk_tuple,
)
from gungye_wiki.domain.not_seen import FOLDER_AWAY, closed_passage
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings, document_of
from gungye_wiki.domain.reach_text import breaks_as_dict, lines_of_breaks, with_ended_ends
from gungye_wiki.domain.record_date import RecordDate, RowTimes, all_times, filter_times
from gungye_wiki.domain.redaction import mask_tree, mask_values, refuse_rows
from gungye_wiki.domain.refuted import refuted_rows, with_doubts, without_reviewed
from gungye_wiki.domain.relations import OPENED, lines_of_relations, with_ended
from gungye_wiki.domain.row_hash import (
    checked_by_person,
    cited_subject,
    confirmed_problems,
    parse_row_key,
    row_key_for_row,
)
from gungye_wiki.domain.shown_groups import (
    Beside,
    StoredGroups,
    beside,
    lines_beside,
    rows_in,
    stored_groups,
)
from gungye_wiki.domain.source_date import in_future
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.source_state import ended_of, is_read
from gungye_wiki.domain.steps import count, step
from gungye_wiki.domain.told import span, told
from gungye_wiki.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    PeerGuard,
    SourceCache,
    SourceHistory,
    VersionControl,
    ViewCache,
    WorkspaceFS,
    codec_document_cache,
    codec_document_pack,
    codec_indexed_documents,
    of_code,
)
from gungye_wiki.ports.running_branch import FilesOnBranch

if TYPE_CHECKING:
    from gungye_wiki.application.ask_value_uc import AskedValues

_STALE = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)
_FOLDER_ABSENT = "folder_absent"
_WHOLE_FILE = 10**9


@dataclass
class View:
    rows: Rows
    stale: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    superseded: dict[tuple[str, int], str] = field(default_factory=dict)
    same: dict[Key, Group] = field(default_factory=dict)
    carried: dict[Key, tuple[str, str]] = field(default_factory=dict)
    downgraded: list[str] = field(default_factory=list)
    refuted: frozenset[str] = frozenset()  # keys; the nodes and relations among them are in `rows` only on request
    by_person: frozenset[str] = frozenset()
    addresses: list[Address] = field(default_factory=list)
    decisions: dict[str, Standing] = field(default_factory=dict)
    cut: dict[str, str] = field(default_factory=dict)  # as in `Proven`


@dataclass(frozen=True)
class CheckedView:
    """A view loaded into stores: `full` holds every row, `current` leaves the stale ones out.

    Refuted rows are in neither, unless the view was opened with `include_refuted`. What the check
    found is read by key, for the rows that a question has in hand (`findings.Found`).
    """

    full: KnowledgeStore
    current: KnowledgeStore
    stale: Found  # row key or passage -> what is wrong with its evidence
    superseded: Made  # (row key or passage, number of its evidence) -> citation of the newer version
    newer: Found  # row key or passage -> number of its evidence, as text -> that citation
    downgraded: Found  # keys of the rows that count lower than stored
    refuted: Found  # keys of what review refuted
    refuted_at: Found  # node id -> the refuted relations with this end
    by_person: Found  # keys of the rows that a person passed
    decisions: Found  # node id -> how this decision stands
    noticed: Found  # cited text -> when its change was first noticed
    warned: int = 0  # how many different warnings about rows there are in all
    addresses: list[Address] = field(default_factory=list)  # bindings that no person confirmed
    links: list[Link] = field(default_factory=list)  # to items of other KBs; the stores hold nothing of them
    timed: bool = False  # this KB stores times; those of a row lie in `full`
    history: SourceHistory | None = None  # where an old text is read again that is not kept
    groups: StoredGroups | None = None  # calculated, and in neither store: no search meets them
    left_out: int = 0  # as in `Readable`
    not_compared: int = 0
    vcs_by_kind: Mapping[str, VersionControl] = field(default_factory=dict)
    unindexed_documents: tuple[str, ...] = ()


def unindexed_in_scope(view: CheckedView, sources: Collection[str] = ()) -> tuple[str, ...]:
    if not sources:
        return view.unindexed_documents
    names = set(sources)
    return tuple(name for name in view.unindexed_documents if name in names)


@dataclass(frozen=True)
class ViewQuery:
    outcome: QueryOutcome
    store: KnowledgeStore
    changed: list[dict[str, str]]
    gone: list[dict[str, str]]
    beside: Beside = Beside()
    unchecked: list[dict[str, str]] = field(default_factory=list)  # the original may be as it was: nobody could look
    relations: list[dict[str, Any]] = field(default_factory=list)  # of what the question calls by name: all of them, in no other count
    breaks: list[dict[str, Any]] = field(default_factory=list)  # for a question about a change: what may break with each of those, however many steps away
    values: list[dict[str, Any]] = field(default_factory=list)  # for a question about an empty value: its steps, and whether it can be; see domain/can_it_be_text.py


def _stored(codec: DumpCodec, dump_dir: str, table: str) -> list[dict[str, Any]]:
    with codec.look(dump_dir, table) as seen:
        return seen.find(table)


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
    sources = own_sources(_stored(codec, dump_dir, "source"))
    # A folder that is away cannot be looked at again, and must not end a question about the others.
    away = folders_away(fs, sources, kb_dir, lambda table: _stored(codec, dump_dir, table))
    document_pack = codec_document_pack(codec)
    if mode == "manual" and document_pack is not None:
        # These readers inspect the folder or the snapshot already on disk.
        documents = local_documents(sources, document_pack)
        away.extend(str(source["name"]) for source in sources if source["name"] not in documents)
        vcs_by_kind = {"none": vcs_by_kind["none"]}
        mode = "auto_before_io"
    names = [str(s["name"]) for s in sources if s["name"] not in away]
    if away and not names:
        return [], []
    if not needs_fetch(names, load_fetch_stamp(fs, kb_dir, clock.now()), clock.now(), mode, ttl_seconds):
        return [], []
    outcome = fetch_sources(fs, codec, clock, vcs_by_kind, kb_dir=kb_dir, dump_dir=dump_dir, leave=away)
    return sorted(outcome.fetched), list(outcome.errors)


def _matches(text: str, expected: str) -> bool:
    return expected in {hashlib.sha256(t.encode("utf-8")).hexdigest() for t in (text, text.strip())}


def _recorded(
    adapter: EvidenceAdapter, src: Source, loc: Locator, gye: Anchor, history: SourceHistory | None
) -> str:
    expected = str(gye.data.get("sha256", ""))
    try:
        text = adapter.read(src, loc, gye)
        if gye.data.get("commit") or _matches(text, expected):
            return text
    except Exception:  # noqa: BLE001  # the old text may no longer be readable
        pass
    doc_id = str(loc.data.get("doc_id") or "")
    if history is not None and doc_id:
        cut = chunk_markdown_titles if src.settings.get("mode") == TITLES_MODE else getattr(adapter, "cut", chunk_markdown_sections)
        for version in history.versions(src, doc_id):
            for chunk in cut(src.name, doc_id, version):
                if _matches(chunk.text, expected):
                    return chunk.text
    return ""


def _without_old_text(entry: dict[str, str]) -> dict[str, str]:
    """As it is kept between commands: a text that left its original may have been a password, and git holds it for whoever may ask."""
    return {**entry, "recorded": "", "read_again": "yes"} if entry["recorded"] else entry


def _with_old_text(
    entry: dict[str, str], sources: Mapping[str, Source], adapters: dict[str, EvidenceAdapter], history: SourceHistory | None,
    store: KnowledgeStore,
) -> dict[str, str]:
    if "read_again" not in entry:
        if entry.get("not_shown") and not entry["recorded"]:
            locator, anchor, name = json.loads(entry["place"])
            if name in ("doc", "doc_lines", LESSONS) and (doc := document_of(json.loads(locator))):
                expected = str(json.loads(anchor).get("sha256", ""))
                for piece in store.passages_in([(entry["source"], doc)]):
                    if (text := piece["text"]) and _matches(text, expected):
                        return {**entry, "recorded": mask_values(text)}
        return entry
    entry = {k: v for k, v in entry.items() if k != "read_again"}
    locator, anchor, name = json.loads(entry["place"])
    adapter, src = adapters.get(name), sources.get(entry["source"])
    if adapter is None or src is None:
        return entry
    text = _recorded(adapter, src, Locator(kind=name, data=json.loads(locator)), Anchor(kind=name, data=json.loads(anchor)), history)
    return {**entry, "recorded": mask_values(text, code=name == "code")}


Cut = Callable[[str, str, str], dict[Any, str]]


def _symbol_texts(defined: Callable[[str, str], Sequence[Defined]], source: str, path: str, text: str) -> dict[Any, str]:
    """Symbol -> its text; of two with one name the first."""
    found: dict[Any, str] = {}
    for chunk in chunk_code_symbols(source, path, text, defined(path, text)):
        found.setdefault(chunk.locator.get("symbol"), chunk.text)
    return found


def _current(adapter: EvidenceAdapter, src: Source, loc: Locator, bare: Anchor, recorded: str, cut: Cut) -> tuple[str, str, str]:
    """Full original, text at the recorded place and version."""
    from gungye_wiki.domain.extraction import definition_span

    try:
        if loc.kind != "code":
            full, snippet = adapter.read_full(src, loc, bare)
            return full, snippet, ""
        path = str(loc.data["path"])
        whole = Locator(kind="code", data={"path": path, "line": 1, "line_end": _WHOLE_FILE})
        full = adapter.read(src, whole, bare)
        version = f"git:{adapter.anchor(src, whole).data['commit'][:12]}"
        symbol = loc.data.get("symbol")
        if symbol and "." in str(symbol) and (span := definition_span(full, str(symbol))):
            return full, "\n".join(full.split("\n")[span[0] - 1 : span[1]]), version
        if isinstance(symbol, str) and symbol and (text := cut(src.name, path, full).get(symbol)) is not None:
            return full, text, version
        line = int(loc.data.get("line", 1))
        end = int(loc.data.get("line_end", line))
        lines = full.split("\n")
        return full, "\n".join(lines[line - 1 : end]) or "\n".join(lines), version
    except Exception:  # noqa: BLE001  # reported through the drift status, not guessed here
        return "", "", ""


def _state(fs: WorkspaceFS, adapters: dict[str, EvidenceAdapter], name: str, src: Source) -> str | None:
    adapter = adapters.get(name)
    folder_exists = getattr(fs, "source_folder_exists", None)
    if folder_exists and getattr(adapter, "reads_folder", True) and not src.location.startswith(("http://", "https://")):
        present = folder_exists(src.location)
        if present is False:
            return _FOLDER_ABSENT
        if present is None:
            return None
    tell = getattr(adapter, "state", None)
    return tell(src) if tell else None


def _fill(
    full: KnowledgeStore, stores: Callable[[str], KnowledgeStore], view: View, pack: Pack, dump: Any, fingerprint: str, now: datetime,
) -> tuple[KnowledgeStore, StoredGroups | None, bool]:
    """(the store of what is not stale, the calculated groups, whether this KB stores times), after the rows are written to the stores."""
    dates = dump.dates or all_times(dump.rows, dump.times)
    known_times = dates.of_nodes()
    times = filter_times(known_times, now) if known_times else {}
    changed_at = {k: str(line[1] or "") for k, line in _grouping_times(dump.rows, dates, pack).items()} if known_times else {}
    groups = stored_groups(dump.rows, view.rows, pack, changed_at)
    given = dict(times=times, groups=groups.members if groups else {}, refuted=view.refuted, uids=dump.uids, dates=dates)
    with step("index"):
        full.rebuild(view.rows, pack, fingerprint, **given)
    if not view.stale:
        return full, groups, known_times is not None
    current = stores("current")
    with step("index"):
        current.rebuild(without_stale(view), pack, fingerprint, **given)
    return current, groups, known_times is not None


def _view_key(
    latest_sources: frozenset[str], peers: PeerGuard | None, include_refuted: bool, personal: Settings,
    restore_documents: bool, fingerprint: str, program: str, passages: Iterable[Mapping[str, Any]],
) -> str:
    screening = [list(personal.patterns), sorted(map(list, personal.allowed))]
    no_text = sorted(str(row["chunk_id"]) for row in passages if row["text"] is None)
    parts = json.dumps([fingerprint, program, sorted(latest_sources), peers.state() if peers else "", no_text, screening, restore_documents])
    return hashlib.sha256(parts.encode("utf-8")).hexdigest()[:32] + ("-refuted" if include_refuted else "")


def _source_states(
    fs: WorkspaceFS, rows: Rows, pack: Pack, sources: Mapping[str, Source], adapters: dict[str, EvidenceAdapter],
    documents: Mapping[str, str],
) -> Callable[[], list[list[str | None]]]:
    used = {(str(e["source"]), pack.adapter_of(str(e["kind"]))) for e in rows.table("evidence")}
    used |= {(n, pack.adapter_of(sources[n].kind)) for c in rows.table("chunk") if (n := str(c["source"])) in sources}
    used.update(documents.items())

    def states() -> list[list[str | None]]:
        return [[n, a, _state(fs, adapters, a, sources[n])] for n, a in sorted(used) if n in sources and a in adapters]

    return states


def local_documents(sources: Iterable[dict[str, Any]], pack: Pack) -> dict[str, str]:
    return {
        str(row["name"]): adapter for row in own_sources(sources) if is_read(row)
        and (adapter := pack.adapter_of(str(row["kind"]))) in LOCAL_DOCUMENTS
    }


def unindexed_documents(names: Collection[str], kb_dir: str) -> str:
    sources = ", ".join(repr(name) for name in sorted(names))
    return mask_values(f"could not read unindexed document sources {sources}; make them available and run gye build --kb {quoted(kb_dir)}")


def _restore_documents(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter], rows: Rows, kb_dir: str, documents: Collection[str],
) -> tuple[Rows, tuple[str, ...], list[str]]:
    if not documents:
        return rows, (), []
    restored, outcome = chunk_rows(
        fs, pack, vcs_by_kind, evidence_adapters, rows, kb_dir=kb_dir, source_filter=documents,
        only_if_changed=True, document_cache=codec_document_cache(codec),
    )
    indexed = codec_indexed_documents(codec, rows)
    unread = (outcome.away.keys() | {name for name, _ in outcome.unread}) - indexed
    return restored, tuple(sorted(unread)), list(outcome.errors)


def _restore_view(
    cache: ViewCache, view_key: Callable[[str, str, Iterable[Mapping[str, Any]]], str], codec: DumpCodec,
    dump_dir: str, pack: Pack, kb_dir: str, fs: WorkspaceFS, evidence_adapters: dict[str, EvidenceAdapter],
) -> dict[str, Any] | None:
    with codec.look(dump_dir, "source", "chunk") as seen:
        key = view_key(compute_fingerprint(pack.raw_fingerprint, seen.mark()), cache.program, seen.missing_texts())
        named = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(seen.find("source"))}
    return cache.restore(key, lambda meta: all(n in named and _state(fs, evidence_adapters, a, named[n]) == state for n, a, state in meta["inputs"]))


def open_view(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    stores: Callable[[str], KnowledgeStore],
    notes: KeepsFindings,
    cache: ViewCache | None = None,
    latest_sources: frozenset[str] = frozenset(),
    history: SourceHistory | None = None,
    include_refuted: bool = False,
    peers: PeerGuard | None = None,
) -> tuple[CheckedView | None, list[str]]:
    """The checked view: the kept one while nothing it was made from has changed, else a new one.

    The key covers the dumps, the pack, the program, what this KB may say about others, which
    sources were just fetched and which passages have no text on this computer. The
    inputs are the states of the sources that evidence was read from. Both are compared in full:
    there is no age limit and no guess, so a kept view says what checking everything again would.
    What the check finds is written to `notes`, and the view answers from there, new or kept.
    A view with the refuted rows is kept beside the one without them.
    """

    personal = personal_rules(fs, kb_dir)
    restore_documents = codec_document_pack(codec) is not None
    view_key = partial(_view_key, latest_sources, peers, include_refuted, personal, restore_documents)
    if cache is not None:
        kept = _restore_view(cache, view_key, codec, dump_dir, pack, kb_dir, fs, evidence_adapters)
        if kept is not None:
            full = stores("full")
            # The same object when nothing is stale: what is not stale is then searched once.
            return _opened(full, stores("current") if kept["current"] else full, notes, kept, history, vcs_by_kind), []

    # One read gives the rows and their fingerprint, and the states are taken before and after
    # the check: a file edited meanwhile must not pass for the state that was checked.
    full = stores("full")
    dump = codec.state(dump_dir)
    count("items", len(dump.rows.table("node")))
    count("passages", len(dump.rows.table("chunk")))
    fingerprint = compute_fingerprint(pack.raw_fingerprint, dump.fingerprint)
    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(dump.rows.table("source"))}
    documents = local_documents(own_sources(dump.rows.table("source")), pack) if restore_documents else {}
    # Links are looked at when an answer shows them: a teammate without the other KB gets the same view.
    shown = peers.compared(dump.rows) if peers else Readable(dump.rows)
    links, passed = view_links(shown.rows)
    states = _source_states(fs, dump.rows, pack, sources, evidence_adapters, documents)
    before = states() if cache is not None else []
    rules = ""
    proven = None
    if cache is not None:
        # A previous SAME result for a hashless citation depends on the screening settings too.
        inputs = [pack.raw_fingerprint, cache.program, personal.patterns, sorted(personal.allowed)]
        rules = hashlib.sha256(json.dumps(inputs).encode("utf-8")).hexdigest()
        proven = read_note(cache.last(), rules)
    known = {(str(n), str(a)): state for n, a, state in before}
    stored = without_links(shown.rows)
    restored, unindexed, errors = _restore_documents(fs, codec, pack, vcs_by_kind, evidence_adapters, stored, kb_dir, documents)
    if errors:
        return None, errors
    with step("evidence"):
        view, errors = build_view(
            fs, restored, clock, pack, vcs_by_kind, evidence_adapters,
            kb_dir=kb_dir, latest_sources=latest_sources - frozenset(documents), history=history, include_refuted=include_refuted,
            proven=proven, states=known, unbacked=confirmed_problems(dump.rows),
        )
    if errors:
        return None, errors
    try:
        current, groups, timed = _fill(full, stores, view, pack, dump, fingerprint, clock.now())
    except RowsRefused as exc:
        return None, exc.faults
    meta = _noted(view, notes, dump.notes if "note" in codec.tables else {}, passed) | {
        "inputs": before,
        "timed": timed,
        "links": [asdict(link) for link in links],
        "groups": groups.to_meta() if groups else None,
        "beside": [shown.left_out, shown.not_compared],
        "unindexed_documents": list(unindexed),
    }
    unsure = any(
        e["status"] == DriftStatus.UNCHECKED.value and e["detail"] != f"{e['source']}: {FOLDER_AWAY}"
        for entries in view.stale.values() for e in entries
    )
    same = note(view.same, view.carried, sources, evidence_adapters) if cache is not None else []
    if (
        cache is not None
        and not unsure
        and all(state is not None for _, _, state in before)
        and states() == before
        and not refuse_rows(view.rows, stored)[1]  # text that may not enter the dumps is not kept either
    ):
        cache.keep(view_key(fingerprint, cache.program, dump.rows.table("chunk")), meta, {"rules": rules, "inputs": before, "same": same, "cut": view.cut})
    return _opened(full, current, notes, meta, history, vcs_by_kind), []


def _noted(view: View, notes: KeepsFindings, noticed: Mapping[str, str], passed: Collection[str]) -> dict[str, Any]:
    """What the check found is written to `notes`; returns what a kept view holds of it beside them."""
    newer: dict[str, dict[str, str]] = {}
    for (item, seq), cite in view.superseded.items():
        newer.setdefault(item, {})[str(seq)] = cite
    downgraded = set(view.downgraded)
    notes.write_findings(_findings(view, newer, view.by_person | set(passed), noticed))
    warned = len(set(warnings_of_rows(downgraded, view.stale, newer, downgraded | newer.keys())))
    return {"current": bool(view.stale), "addresses": view.addresses, "warned": warned}


def _findings(
    view: View, newer: Mapping[str, Mapping[str, str]], by_person: Collection[str], noticed: Mapping[str, str]
) -> Iterator[tuple[str, str, Any]]:
    """What a check found, as (kind, key, what it says); a key is given once for its kind."""
    yield from (("stale", item, [_without_old_text(e) for e in entries]) for item, entries in view.stale.items())
    yield from (("superseded", item, found) for item, found in newer.items())
    for kind, keys in (("refuted", view.refuted), ("person", by_person), ("downgraded", view.downgraded)):
        yield from ((kind, key, 1) for key in sorted(set(keys)))
    ends: dict[str, set[str]] = {}
    for key in view.refuted:
        if key.startswith("edge:"):
            src, _, dst = key.removeprefix("edge:").split("|")
            ends.setdefault(src, set()).add(key)
            ends.setdefault(dst, set()).add(key)
    yield from (("refuted-at", node, sorted(keys)) for node, keys in ends.items())
    yield from (("decision", one, how) for one, how in view.decisions.items())
    yield from (("noticed", cited, when) for cited, when in noticed.items())


def _opened(
    full: KnowledgeStore, current: KnowledgeStore, notes: KeepsFindings, meta: Mapping[str, Any], history: SourceHistory | None,
    vcs_by_kind: Mapping[str, VersionControl],
) -> CheckedView:
    """The view of a new check and of a kept one: the stores, what `meta` holds, and the findings in `notes`."""
    newer = Found(notes, "superseded")
    return CheckedView(
        full=full,
        current=current,
        stale=Found(notes, "stale"),
        superseded=Made(lambda key: newer.get(key[0], {}).get(str(key[1])), lambda keys: newer.read(item for item, _ in keys)),
        newer=newer,
        downgraded=Found(notes, "downgraded"),
        refuted=Found(notes, "refuted"),
        refuted_at=Found(notes, "refuted-at"),
        by_person=Found(notes, "person"),
        decisions=Found(notes, "decision"),
        noticed=Found(notes, "noticed"),
        warned=meta["warned"],
        addresses=meta["addresses"],
        links=[Link(**link) for link in meta["links"]],
        timed=meta["timed"],
        history=history,
        vcs_by_kind=vcs_by_kind,
        groups=StoredGroups.from_meta(meta["groups"]) if meta["groups"] else None,
        left_out=meta["beside"][0],
        not_compared=meta["beside"][1],
        unindexed_documents=tuple(meta.get("unindexed_documents", ())),
    )


def warnings_of_rows(
    downgraded: Collection[str], stale: Mapping[str, Sequence[Mapping[str, str]]], newer: Mapping[str, Mapping[str, str]], keys: Iterable[str]
) -> list[str]:
    """The warnings about these rows: each that counts lower than stored, then each piece of their evidence with a newer version."""
    asked = sorted(set(keys))
    found = []
    for rk in asked:
        if rk in downgraded:
            seen = any(e["status"] != DriftStatus.UNCHECKED.value for e in stale.get(rk, ()))
            why = "원본이 바뀌어" if seen else "원본을 확인하지 못해" if rk in stale else "지금 내용은 검토를 통과한 적이 없어"
            found.append(f"{why} `heuristic` 으로 취급 (덤프는 그대로): `{span(rk)}`")
    for item in asked:
        for seq, cite in sorted(newer.get(item, {}).items(), key=lambda one: int(one[0])):
            found.append(f"대체된 구판 근거: `{span(item)}#{seq}`" + (f" -> {told(cite)}" if cite else " (새 인용 가림)"))
    return found


def _grouping_times(rows: Rows, dates: RowTimes, pack: Pack) -> dict[str, Any]:
    keys = {row_key_for_row("node", n) for n in rows.table("node") if n["type"] == GROUPING and is_calculated(pack, "node", n)}
    return {key: line for key in keys if (line := dates.rows.get(key))}


def _cut_again(
    fs: WorkspaceFS, pack: Pack, vcs_by_kind: dict[str, VersionControl], evidence_adapters: dict[str, EvidenceAdapter], rows: Rows,
    *, kb_dir: str, latest_sources: frozenset[str], proven: Proven | None, states: Mapping[tuple[str, str], str | None],
) -> tuple[Rows, dict[str, str], list[str]]:
    """(the rows with the passages of the sources that are read from a remote cut anew, unless their state is the proven one;
    the mark of each cut that changed nothing; what could not be cut)."""
    cut: dict[str, str] = {}
    errors: list[str] = []
    adapter_of = {str(s["name"]): pack.adapter_of(str(s["kind"])) for s in own_sources(rows.table("source"))}
    for name in sorted(latest_sources & {str(c["source"]) for c in rows.table("chunk")}):
        # Without a state nobody can tell whether the source is what it was: it is cut again.
        state = states.get((name, adapter_of.get(name, "")))
        if state == _FOLDER_ABSENT:
            continue
        mark = cut_mark(rows, name, state) if state else ""
        if mark and proven is not None and proven.cut.get(name) == mark:
            cut[name] = mark
            continue
        again, outcome = chunk_rows(
            fs, pack, vcs_by_kind, evidence_adapters, rows,
            kb_dir=kb_dir, source_filter=name, only_if_changed=True,
        )
        if mark and again is rows and not outcome.errors:
            cut[name] = mark
        rows = again
        errors.extend(outcome.errors)
    return rows, cut, errors


@dataclass
class _Inspection:
    """Checks one piece of evidence after another and notes in `view` what no longer holds."""

    view: View
    pack: Pack
    adapters: dict[str, EvidenceAdapter]
    sources: Mapping[str, Source]
    history: SourceHistory | None
    cut_code: Cut
    stored_pieces: StoredPieces = field(default_factory=lambda: StoredPieces(Rows(), Settings(), ()))
    absent: frozenset[tuple[str, str]] = frozenset()

    def _notice(self, adapter: EvidenceAdapter, src: Source, loc: Locator, gye: Anchor, full: str, current: str) -> str:
        return original_notice(src, loc, gye, full, current, self.stored_pieces.settings, self.stored_pieces.personal, adapter=adapter)

    def check(self, table: str, item: str, seq: int, kind: str, record: dict, precomputed_key: Key | None = None) -> dict:
        """The record as it holds now: the same one, or re-anchored when its text has moved."""
        adapter_name = self.pack.adapter_of(kind)
        adapter = self.adapters.get(adapter_name)
        src = self.sources.get(str(record["source"]))
        absent = (str(record["source"]), adapter_name) in self.absent
        key = precomputed_key if precomputed_key is not None else key_of(adapter, adapter_name, table, record)
        if key in self.view.carried:
            return record
        loc = gye = None
        not_shown = ""
        try:
            loc = Locator(kind=adapter_name, data=json.loads(str(record["locator_json"])))
            gye = Anchor(kind=adapter_name, data=json.loads(str(record["anchor_json"])))
            if adapter is None or src is None:
                raise LookupError(f"nothing here reads {adapter_name!r}" if src else "the source is not registered")
            drift = Drift(DriftStatus.UNCHECKED, f"{src.name}: {FOLDER_AWAY}") if absent else adapter.is_current(src, loc, gye)
            drift, not_shown = screened_drift(adapter_name, adapter, src, loc, gye, drift, self.stored_pieces)
            status, detail = drift.status, drift.detail
            not_shown = detail if drift.kept_elsewhere else not_shown
            if status == DriftStatus.MOVED and drift.new_locator and drift.new_anchor:
                again = adapter.is_current(src, drift.new_locator, drift.new_anchor)
                again, not_shown = screened_drift(adapter_name, adapter, src, drift.new_locator, drift.new_anchor, again, self.stored_pieces)
                if again.status in _STALE:
                    status, detail = again.status, again.detail
                else:
                    self.view.same.pop(key, None)
                    if again.status == DriftStatus.SUPERSEDED:
                        self.view.superseded[(item, seq)] = (
                            adapter.format(again.new_locator or drift.new_locator, again.new_anchor) if again.new_anchor is not None else ""
                        )
                    return dict(record, locator_json=drift.new_locator.to_json(), anchor_json=drift.new_anchor.to_json())
            if status == DriftStatus.SUPERSEDED:
                self.view.superseded[(item, seq)] = (
                    adapter.format(drift.new_locator or loc, drift.new_anchor) if drift.new_anchor is not None else ""
                )
        except Exception as exc:  # noqa: BLE001  # unverifiable is "could not check", never "gone"
            status, detail, drift = DriftStatus.UNCHECKED, str(exc), None
            if adapter_name not in ("code", "kb"):
                detail = _clean_detail(detail, self.stored_pieces.settings.patterns)
        if status != DriftStatus.SAME:
            self.view.same.pop(key, None)
        if status in _STALE:
            data = loc.data if loc else {}
            where, _ = extract_version_and_locator(adapter_name, data, gye.data if gye else {})
            recorded = _recorded(adapter, src, loc, gye, self.history) if not absent and adapter and src and loc and gye else ""
            full, current, version = "", "", ""
            if not absent and not not_shown and adapter and src and status != DriftStatus.GONE and loc and gye:
                bare = gye.file_alone()
                full, current, version = _current(adapter, src, loc, bare, recorded, self.cut_code)
                if current and adapter_name not in ("code", "kb"):
                    not_shown = self._notice(adapter, src, loc, bare, full, current)
                    if not_shown:
                        current = ""
            self.view.stale.setdefault(item, []).append(
                {
                    "id": item,
                    "seq": str(seq),
                    "source": str(record["source"]),
                    "locator": where,
                    "status": status.value,
                    "detail": detail,
                    "recorded": mask_values(recorded, code=adapter_name == "code"),
                    "current": mask_values(current, code=adapter_name == "code"),
                    "current_version": version,
                    **({"not_shown": not_shown} if not_shown else {}),
                    "place": json.dumps([record["locator_json"], record["anchor_json"], adapter_name]),
                }
            )
        return record


def _without_closed(rows: Rows) -> None:
    """A passage that was read out of a file that is closed by its name counts as one whose text is missing."""
    closed = {str(c["chunk_id"]) for c in rows.table("chunk") if c["text"] is not None and closed_passage(c)}
    if closed:
        rows.renew("chunk", [{**c, "text": None} if str(c["chunk_id"]) in closed else c for c in rows.table("chunk")])


def _check_all(
    inspection: _Inspection, rows: Rows, vcs_by_kind: dict[str, VersionControl], proven: Proven | None, states: Mapping[tuple[str, str], str | None],
) -> None:
    """Every piece of evidence and every passage that something here can read, but those that are certain to be as they were."""
    view, pack, evidence_adapters, sources = inspection.view, inspection.pack, inspection.adapters, inspection.sources
    _without_closed(rows)
    code = {
        n: s for n, s in sources.items() if pack.adapter_of(s.kind) == "code" and (n, "code") not in inspection.absent
    }
    kind_of = {name: src.kind for name, src in sources.items()}
    found = {
        "evidence": [(str(e["row_key"]), int(e["seq"]), str(e["kind"]), e) for e in rows.table("evidence")],
        "chunk": [(str(c["chunk_id"]), 0, kind_of.get(str(c["source"]), ""), c) for c in rows.table("chunk")],
    }
    keys_by_table: dict[str, list[Key | None]] = {}
    keyed: list[tuple[Key, dict[str, Any]]] = []
    for table, items in found.items():
        table_keys: list[Key | None] = []
        for _, _, kind, record in items:
            name = pack.adapter_of(kind)
            if name in evidence_adapters and str(record["source"]) in sources:
                k = key_of(evidence_adapters.get(name), name, table, record)
                table_keys.append(k)
                keyed.append((k, record))
            else:
                table_keys.append(None)
        keys_by_table[table] = table_keys
    view.same = group(keyed, {str(s["name"]): s for s in own_sources(rows.table("source"))})
    if proven is not None:
        kept = still_same(proven, view.same, sources, evidence_adapters, states)
        view.carried = {key: proven.parts[key] for key in kept}
    if (code_vcs := vcs_by_kind.get("code")) is not None:
        prefetch_cited(code_vcs, code, [record for key, record in keyed if key not in view.carried])
    for table, items in found.items():
        checked = [inspection.check(table, *item, precomputed_key=k) for item, k in zip(items, keys_by_table[table], strict=True)]
        if any(new is not item[3] for new, item in zip(checked, items, strict=True)):
            rows.renew(table, checked)


def _lower(view: View, rows: Rows, unbacked: Collection[str]) -> None:
    """A confirmed or tool-checked row counts as `heuristic` while its evidence does not hold or no review backs it."""
    by_key: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
    lowered: set[str] = set()
    for item in dict.fromkeys([*view.stale, *sorted(unbacked)]):
        if ":" not in item:
            continue
        table, key = parse_row_key(item)
        if table not in by_key:
            by_key[table] = rows.by_key(table)
        row = by_key[table].get(key)
        if row is not None and row.get("confidence") in ("confirmed", TOOL_CHECKED):
            by_key[table][key] = dict(row, confidence="heuristic")
            lowered.add(table)
            view.downgraded.append(item)
    for table in lowered:
        rows.renew(table, [by_key[table][row_pk_tuple(table, row)] for row in rows.table(table)])


def build_view(    fs: WorkspaceFS,
    stored: Rows,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    latest_sources: frozenset[str] = frozenset(),
    history: SourceHistory | None = None,
    include_refuted: bool = False,
    proven: Proven | None = None,
    states: Mapping[tuple[str, str], str | None] | None = None,
    unbacked: Collection[str] = (),
) -> tuple[View, list[str]]:
    """Check every piece of evidence, except what is certain to be the same as in `proven`.

    `states` are the source states taken before this check started. `unbacked` are the confirmed rows
    that no review backs as they stand: nobody checked what they say now.
    """
    rows, migration = migrate_rows(stored, pack, clock.now().isoformat())
    errors = list(migration.errors)
    # A migration may change what a row says, but not that review refuted it.
    states_of_rows = (stored, rows) if migration.applied else (stored,)
    refuted = frozenset().union(*map(refuted_rows, states_of_rows))
    everything, themselves = rows, frozenset().union(*map(refuted_directly, states_of_rows))
    shown = {k for k in refuted if include_refuted and k.startswith(("node:", "edge:"))}
    rows = without_calculated(without_reviewed(with_doubts(rows, refuted), refuted - shown), pack)  # a group is no fact: no answer is made of one
    rows, cut, failed = _cut_again(fs, pack, vcs_by_kind, evidence_adapters, rows, kb_dir=kb_dir, latest_sources=latest_sources, proven=proven, states=states or {})
    errors += failed

    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    view = View(rows, refuted=refuted, by_person=checked_by_person(stored), cut=cut)

    cut_code = lru_cache(maxsize=64)(partial(_symbol_texts, lambda path, text: of_code(evidence_adapters["code"]).defined(path, text)))  # many rows cite one file, and they stand together
    stored_pieces = StoredPieces(stored, personal_rules(fs, kb_dir), ())
    absent = frozenset(key for key, value in (states or {}).items() if value == _FOLDER_ABSENT)
    _check_all(_Inspection(view, pack, evidence_adapters, sources, history, cut_code, stored_pieces, absent), rows, vcs_by_kind, proven, states or {})
    _lower(view, rows, unbacked)
    view.addresses = addresses(rows, view.by_person)
    unchecked = {DriftStatus.UNCHECKED.value}
    view.decisions = standing(
        everything, pack, refuted=themselves,
        changed={k: NOT_CHECKED if {e["status"] for e in found} == unchecked else QUOTE_CHANGED for k, found in view.stale.items()},
    )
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
        "former_name": lambda r: str(r["node"]) not in nodes,
    }
    for table, wanted in keep.items():
        rows.leave(table, wanted)
    for part in [r for r in rows.table("chunk") if r["parent_id"] in chunks]:
        rows.upsert("chunk", {**part, "parent_id": None})  # a part of a passage that is hidden stands for itself
    alive = {row_key_for_row(t, r) for t in REVIEWABLE_TABLES for r in rows.table(t)}
    for table in ("evidence", "review"):
        rows.leave(table, lambda r: str(r["row_key"]) in alive)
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


def _drifted(view: CheckedView, place: tuple[str, int]) -> tuple[str, str] | None:
    """(status, detail) of a piece of evidence that no longer holds as it was recorded: what is stale of it, else its newer version."""
    item, seq = place
    for entry in reversed(view.stale.get(item, [])):
        if int(entry["seq"]) == seq:
            return entry["status"], entry["detail"]
    cite = view.superseded.get(place)
    return None if cite is None else (DriftStatus.SUPERSEDED.value, cite)


def _drifted_ahead(view: CheckedView, places: list[tuple[str, int]]) -> None:
    view.stale.read(item for item, _ in places)
    read_ahead(view.superseded, places)


def drift_of(view: CheckedView) -> Made:
    """What is wrong with a piece of evidence, for each that no longer holds as it was recorded: (row, number) -> status."""
    return Made(lambda place: found[0] if (found := _drifted(view, place)) else None, partial(_drifted_ahead, view))


def drift_detail_of(view: CheckedView) -> Made:
    """`drift_of` with the detail: (row, number) -> (status, detail)."""
    return Made(partial(_drifted, view), partial(_drifted_ahead, view))


def dates_of(view: CheckedView, codec: DumpCodec, dump_dir: str, keys: Collection[str], now: datetime) -> dict[str, RecordDate]:
    """Row key -> its dates. The view knows those of its rows; for a refuted row and a link to another wiki the dumps are read."""
    if not view.timed:
        return codec.record_dates(dump_dir, keys, now)
    known = view.full.row_times(keys)
    away = [key for key in dict.fromkeys(keys) if key not in known.rows]
    found = known.of(keys, now) | (codec.record_dates(dump_dir, away, now) if away else {})
    return {key: found[key] for key in dict.fromkeys(keys)}


def _with_outdated_since(
    entry: dict[str, str], sources: Mapping[str, Source], adapters: dict[str, EvidenceAdapter], now: datetime
) -> dict[str, str]:
    """The entry as it is shown: with the date of the commit that made it outdated, "" when nobody can tell."""
    locator, anchor, name = json.loads(entry["place"])
    since = ""
    ask = getattr(adapters.get(name), "outdated_since", None)
    if ask and entry["source"] in sources and entry["status"] != DriftStatus.UNCHECKED.value:
        try:
            since = ask(sources[entry["source"]], Locator(name, json.loads(locator)), Anchor(name, json.loads(anchor)))
        except Exception:  # noqa: BLE001  # a date is an extra: failing to get it must not fail the answer
            since = ""
    since = "" if in_future(since, now) else since
    return {**{k: v for k, v in entry.items() if k != "place"}, "outdated_since": since}


def _noticed(entries: list[dict[str, str]], found: list[dict[str, str]], view: CheckedView, codec: DumpCodec, dump_dir: str, now: datetime) -> list[dict[str, str]]:
    """Where git has no date: when `refresh` first noticed the change."""
    if not entries:
        return entries
    subjects = [
        "" if entry["outdated_since"] or entry["status"] != DriftStatus.CHANGED.value else cited_subject(entry["source"], *json.loads(raw["place"])[:2])
        for entry, raw in zip(entries, found, strict=True)
    ]
    view.noticed.read(subjects)
    keys = {e["id"] for e, s in zip(entries, subjects, strict=True) if s in view.noticed and e["id"].startswith(("node:", "edge:"))}
    since = dates_of(view, codec, dump_dir, keys, now) if keys else {}

    def at(entry: dict[str, str], subject: str) -> str:
        when = view.noticed.get(subject, "")
        # A note from before the row was written is about an earlier change, which was over by then.
        return "" if when and entry["id"] in since and when < since[entry["id"]].first_recorded_at else when

    return [{**entry, "outdated_noticed_at": at(entry, subject)} for entry, subject in zip(entries, subjects, strict=True)]


def _tell_above(outcome: QueryOutcome, relations: list[dict[str, Any]], breaks: list[dict[str, Any]], empty: list[dict[str, Any]]) -> None:
    """What is known of the names in the question, for a terminal, above what the search found."""
    out = ["[values] what becomes of the empty value, as far as the wiki knows", *lines_of_asked(empty, grade_badge, korean=False)] if empty else []
    out += ["[relations] all of what the question calls by name", *lines_of_relations(relations, grade_badge, korean=False)]
    if breaks:
        out += ["[breaks] what may break if it is removed, however many steps away", *lines_of_breaks(breaks, grade_badge, korean=False)]
    lines = outcome.rendered_text.split("\n")
    lines[outcome.body_at:outcome.body_at] = out
    outcome.rendered_text = "\n".join(lines)


def _read_on(
    view: CheckedView, store: KnowledgeStore, pack: Pack, relations: list[dict[str, Any]], question: str, outcome: QueryOutcome, dates: Dates,
    values: Callable[[], AskedValues] | None, registered: list[dict[str, Any]], code: Any, fs: WorkspaceFS, kb_dir: str, for_terminal: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """The relations of the names in the question with their open ends, what breaks with them, and which value may be empty."""
    breaks: list[dict[str, Any]] = []
    empty: list[dict[str, Any]] = []
    not_read = lru_cache(maxsize=1)(lambda: code_not_read(Rows({"source": registered}), pack, code, fs, kb_dir) if code else {})
    add_open_ends(relations, view.full, pack, not_read)
    for one in [one for one in relations if "look" in one][:OPENED]:
        if found_all := breaks_of(view, pack, one, registered, code, fs, kb_dir):
            breaks.append(breaks_as_dict(found_all))
    if values is not None and asks_if_empty(question):
        from gungye_wiki.application.ask_value_uc import (
            values_asked,  # it brings the readers of definitions with it
        )

        empty = values_asked(view, pack, relations, question, values(), registered, code, fs, kb_dir)
    relations += places_to_look(view, store, pack, relations, outcome, dates, lambda some: add_open_ends(some, view.full, pack, not_read))
    if for_terminal:  # a listing for a terminal; an answer marks its own
        relations, breaks = [*with_ended(relations, ended_of(registered))], [*with_ended_ends(breaks, ended_of(registered))]
    _tell_above(outcome, relations, breaks, empty)
    return relations, breaks, empty


def _view_labels(view: CheckedView) -> tuple[Made, Made]:
    def label(item: str) -> str | None:
        entries = view.stale.get(item)
        said = f" [{entries[0]['status']}]" if entries else ""
        return (f"{said} [refuted]" if item in view.refuted else said) or None

    def status_of(node_id: str) -> str | None:
        entries = view.stale.get(f"node:{node_id}")
        return entries[0]["status"] if entries else None

    def labels_ahead(items: list[str]) -> None:
        view.stale.read(items)
        view.refuted.read(items)

    return Made(label, labels_ahead), Made(status_of, lambda ids: view.stale.read(f"node:{i}" for i in ids))


def _missing_from_both(outcome: QueryOutcome, full: QueryOutcome) -> None:
    """Stored names can be absent from the current search while their originals are unchecked."""
    missing = [word for word in outcome.missing if word in full.missing]
    if missing == outcome.missing:
        return
    outcome.missing = missing
    outcome.only_parts = {word: outcome.only_parts[word] for word in missing if word in outcome.only_parts}
    lines = outcome.rendered_text.splitlines()
    prefix = "not in this knowledge base: "
    for at in range(outcome.body_at):
        if lines[at].startswith(prefix):
            parts = {word: f" (only in parts: {', '.join(found)})" for word, found in outcome.only_parts.items()}
            line = prefix + ", ".join(word + parts.get(word, "") for word in missing)
            lines[at:at + 1] = [" ".join(line.splitlines())] if missing else []
            outcome.body_at -= int(not missing)
            outcome.rendered_text = "\n".join(lines)
            break


def query_view(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    view: CheckedView,
    *,
    kb_dir: str,
    dump_dir: str,
    include_stale: bool = False,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    with_dates: bool = False,
    where: Where = Where(),
    page: Page | None = None,
    grouper: str = NO_GROUPER,  # the name in kb.toml
    files_on: FilesOnBranch | None = None,  # for the text that is shown: running branches and ended services
    values: Callable[[], AskedValues] | None = None,  # None: a question about an empty value gets no part of its own
) -> ViewQuery:
    """Search the view. Stale items that match are reported apart unless `include_stale`."""
    include_stale = include_stale or bool(plan and any(step.op == "Drift" for step in plan.steps))
    labels, outdated = _view_labels(view)
    store = view.full if include_stale else view.current
    if where.group:
        try:
            key, members = rows_in(view.groups, grouper, where.group, include_stale)
        except FilterError as exc:
            return ViewQuery(QueryOutcome(ok=False, exit_code=2, question=question or "", errors=[str(exc)]), store, [], [])
        where = replace(where, group=key, ids=(*where.ids, members))

    def run(searched: KnowledgeStore) -> QueryOutcome:
        return execute_query(
            fs=fs, codec=codec, store=searched, clock=clock, pack=pack,
            evidence_adapters=evidence_adapters, kb_dir=kb_dir, dump_dir=dump_dir,
            question=question, plan=plan, use_alignment=use_alignment, cache=cache,
            check_store_fresh=False, item_labels=labels, superseded=view.superseded, refuted=view.refuted,
            by_person=view.by_person, addresses=view.addresses, decisions=view.decisions,
            with_dates=with_dates and searched is store,  # only for the text that is shown
            dates_of=lambda keys, now: dates_of(view, codec, dump_dir, keys, now),
            drift=drift_of(view),
            where=where, page=page,
            files_on=files_on if searched is store else None,
            known_fields=searched is view.full,  # the rows with this field may be the ones that are stale
        )

    full = run(view.full)
    if not full.ok:
        return ViewQuery(full, view.full, [], [])
    cited = _cited_items(full.bundle)
    view.stale.read(cited)
    found = [entry for item in cited for entry in view.stale.get(item, [])]
    named = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(_stored(codec, dump_dir, "source"))} if found else {}
    matched = _noticed([
        _with_outdated_since(_with_old_text(entry, named, evidence_adapters, view.history, view.full), named, evidence_adapters, clock.now()) for entry in found], found, view, codec, dump_dir, clock.now())
    matched = mask_tree(matched)  # with the old and the new text of the original
    outcome = full if store is view.full else run(store)
    _missing_from_both(outcome, full)
    unchecked = [e for e in matched if e["status"] == DriftStatus.UNCHECKED.value]
    changed = [e for e in matched if e["status"] not in (DriftStatus.GONE.value, DriftStatus.UNCHECKED.value)]
    gone = [e for e in matched if e["status"] == DriftStatus.GONE.value]
    relations: list[dict[str, Any]] = []
    breaks: list[dict[str, Any]] = []
    empty: list[dict[str, Any]] = []
    dates: Dates = lambda keys: dates_of(view, codec, dump_dir, keys, clock.now())  # noqa: E731
    if plan is None and not (page and page.after):  # a named row whose own original has changed is found in the full view only
        relations = direct_relations(view, store, pack, question or "", {**outcome.called, **full.called}, outcome, dates)
    if relations:
        code = view.vcs_by_kind.get("code")
        registered = own_sources(_stored(codec, dump_dir, "source"))
        relations, breaks, empty = _read_on(view, store, pack, relations, question or "", outcome, dates, values, registered, code, fs, kb_dir, bool(files_on))
    if matched:
        outcome.rendered_text = with_notices(outcome.rendered_text, changed, gone, unchecked)
    answer = [str(n["id"]) for v in outcome.bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    view.stale.read(f"node:{node_id}" for node_id in answer)
    groups = beside(view.groups, grouper, answer, outdated, include_stale) if outcome.ok else Beside()
    if lines := lines_beside(groups, korean=False):
        outcome.rendered_text += "".join(f"\n{' '.join(line.splitlines())}" for line in ["[groups] calculated groups, not evidence", *(f"  - {x}" for x in lines)])
    return ViewQuery(outcome, store, changed, gone, groups, unchecked, relations, breaks, empty)
