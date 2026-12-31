"""Pure application use case for DB-first `AnswerPacket` generation."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.entry_points_uc import relation_layers
from gungye_wiki.application.fetch_uc import load_fetch_stamp
from gungye_wiki.application.findings import KeepsFindings, read_ahead
from gungye_wiki.application.index_uc import never_read
from gungye_wiki.application.linked_uc import linked_evidence
from gungye_wiki.application.links_uc import ONLY_THERE, OpenOriginals
from gungye_wiki.application.missed_uc import note_missed
from gungye_wiki.application.missing_text_uc import missing_texts
from gungye_wiki.application.parts_uc import waiting
from gungye_wiki.application.passage_dates_uc import passage_dates
from gungye_wiki.application.relations_uc import Dates, relations_of_found
from gungye_wiki.application.running_uc import beside_rows
from gungye_wiki.application.source_dates_uc import chunk_as_cited, date_citations
from gungye_wiki.application.sources import all_but, own_sources, resolve_source
from gungye_wiki.application.stated_links_uc import documents_of, stated_links
from gungye_wiki.application.view_uc import (
    CheckedView,
    ViewQuery,
    dates_of,
    drift_detail_of,
    drift_of,
    open_view,
    query_view,
    refresh_stamp,
    unindexed_documents,
    unindexed_in_scope,
    warnings_of_rows,
)
from gungye_wiki.application.wiki_reads import CitedEvidence
from gungye_wiki.domain.alignment import content_words
from gungye_wiki.domain.answer_lines import (
    DOC_FIRST,
    about_the_search,
    excerpts_of,
    graded_edges,
    look_there,
    result_warnings,
    search_notes,
)
from gungye_wiki.domain.answer_schema import (
    AnswerPacket,
    CitedFact,
    build_answer_packet,
    not_covered,
    passages_in_answer,
    shown_in_text,
    with_ended_callers,
    with_fields,
)
from gungye_wiki.domain.decision import doubts
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.documents import DOCUMENT
from gungye_wiki.domain.filters import Page, Where
from gungye_wiki.domain.found_rows import FOUND, NOTHING, QueryOutcome
from gungye_wiki.domain.grouping import NO_GROUPER
from gungye_wiki.domain.links import render_links
from gungye_wiki.domain.links import quoted as links_quoted
from gungye_wiki.domain.logical_form import QueryPlan
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.look_at import asks_what_to_look_at, boilerplate_words
from gungye_wiki.domain.reach import can_break
from gungye_wiki.domain.read_from import repository_names
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.relations import edges_in, ids_on_lines
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.steps import in_step, step
from gungye_wiki.domain.told import one_line, plain, span, told
from gungye_wiki.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    PeerGuard,
    PeerKB,
    SourceCache,
    SourceHistory,
    VersionControl,
    ViewCache,
    WorkspaceFS,
)
from gungye_wiki.ports.running_branch import FilesOnBranch

if TYPE_CHECKING:
    from gungye_wiki.application.ask_value_uc import AskedValues


@dataclass(frozen=True)
class AnswerOutcome:
    ok: bool
    exit_code: int
    packet: AnswerPacket | None = None
    errors: tuple[str, ...] = ()
    result: str = FOUND


def about_others(view: CheckedView) -> list[str]:
    """What the answer says of rows with content of other KBs. Only how many: a name or a word would tell what was left out."""
    said = []
    if view.left_out:
        said.append(f"다른 지식 베이스의 이름이나 내용이 든 행 {view.left_out}개를 뺐습니다. 어떤 행인지는 `check.py`가 알려 줍니다.")
    if view.not_compared:
        said.append(f"목록에 있는 지식 베이스 {view.not_compared}개를 읽지 못해, 거기 내용이 섞였는지 확인하지 못했습니다.")
    return said


def _peer_citations(links: Sequence[Mapping[str, Any]]) -> list[str]:
    def safe(value: object) -> str:
        return plain(links_quoted(str(value)))

    notes = []
    for link in links:
        for ev in link.get("evidence", ()):
            place = ev["locator"]
            where = place.get("path") or place.get("doc_id") or place.get("section") or ""
            line = place.get("line") or place.get("start")
            cited = f"{safe(ev['kb'])} / {safe(ev['source'])} {safe(where)}" + (f":{safe(line)}" if line else "")
            check = "근거 확인" if ev["verified"] else f"근거 미확인 ({safe(ev['drift_status'])})"
            notes.append(one_line(f"{safe(link['item'])} · {cited} · {check}"))
    return notes


def _of_others(view: CheckedView, links: Sequence[Mapping[str, Any]], result: str) -> list[str]:
    """What is said of other knowledge bases: what is only there, what was left out, and links that no longer fit."""
    out = [ONLY_THERE] if links and result == NOTHING else []
    out += about_others(view)
    if unfit := sum(1 for link in links if link["status"] in ("changed", "gone") and not link["waits_for_review"]):
        out.append(f"다른 지식 베이스로 이어진 항목 가운데 {unfit}개가 거기서 바뀌었거나 없습니다. 3a 를 확인하세요.")
    return [*out, *_peer_citations(links)]


def _of_originals(result: ViewQuery, notes: tuple[str, ...]) -> list[str]:
    """What is said of the originals that the rows rest on."""
    out = [f"원본이 바뀜 ({entry['status']}): `{span(entry['id'])}` ({told(entry['locator'])})" for entry in result.changed]
    out += [f"원본을 확인하지 못함 (could not be checked): `{span(entry['id'])}` ({told(entry['locator'])})" for entry in result.unchecked]
    out += [told(note) for note in notes]
    if result.outcome.several_unread:
        out.append(f"이름 하나에 정의가 여럿인지 파일 {result.outcome.several_unread}개에서 확인하지 못했습니다. 파서 패키지(`map`)가 이 환경에 없거나, 파일이 너무 크거나 너무 깊게 겹쳐 있거나, 저장소에서 그 커밋을 읽을 수 없습니다.")
    return out


def _synced_at(fs: WorkspaceFS, clock: Clock, kb_dir: str, fetched: list[str], sync_mode: str) -> str:
    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    if fetched:
        return clock.now().isoformat()
    if stamp:
        return max(stamp.values())
    return "manual(not-synced)" if sync_mode == "manual" else "never"


def _cited(
    result: ViewQuery, sources: Sequence[Mapping[str, Any]], fs: WorkspaceFS, kb_dir: str,
) -> tuple[list[dict[str, Any]], list[str], CitedEvidence]:
    """(all evidence that the answer cites, the keys of its rows and relations, where the evidence of a row is read)."""
    source_map = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in sources}
    ev_by_key = CitedEvidence(result.store)
    parts: tuple[Mapping[str, Any], ...] = (*result.outcome.bundle.values(), {"kind": "nodes", "items": result.outcome.leads})
    ev_by_key.read_for(parts)
    cited: list[dict[str, Any]] = []
    said: list[str] = []
    for data in parts:
        items = data.get("items", [])
        if data.get("kind") in ("nodes", "graph"):
            cited += [ev for n in items for ev in ev_by_key.get(f"node:{n.get('id')}", [])]
            said += [format_row_key("node", (n["id"],)) for n in items]
        edges = items if data.get("kind") == "edges" else data.get("edges", [])
        cited += [ev for e in edges for ev in ev_by_key.get(f"edge:{e.get('src')}|{e.get('rel')}|{e.get('dst')}", [])[:1]]
        said += [format_row_key("edge", (e["src"], e["rel"], e["dst"])) for e in edges]
    cited += [chunk_as_cited(ch, source_map) for ch in passages_in_answer(result.outcome.bundle)]
    return cited, said, ev_by_key


def _of_rows(view: CheckedView, result: ViewQuery, packet: AnswerPacket, said: list[str], all_warnings: bool) -> list[str]:
    """The warnings about the rows that the answer shows, or about all with `all_warnings`, and how many more there are."""
    named = ids_on_lines(result.relations, full=True)
    shown = {
        *said,
        *(fact.id for fact in packet.facts if fact.node_type == "chunk"),
        *(format_row_key("edge", edge) for edge in edges_in(result.relations) if {edge[0], edge[2]} <= named),
    }
    asked = {*view.downgraded.every(), *view.newer.every()} if all_warnings else shown
    for found in (view.downgraded, view.newer, view.stale):
        found.read(asked)
    mine = warnings_of_rows(view.downgraded, view.stale, view.newer, asked)
    if others := view.warned - len(set(mine)):  # the packet shows equal texts once
        mine.append(f"이 답에 나오지 않은 항목의 경고가 {others}개 더 있습니다. 같은 명령에 --all-warnings 를 붙이면 모두 보입니다.")
    return mine


def _packet(
    *, fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, evidence_adapters: dict[str, EvidenceAdapter], view: CheckedView,
    result: ViewQuery, sources: Sequence[Mapping[str, Any]], kb_label: str, kb_dir: str, dump_dir: str, fetched: list[str], sync_mode: str,
    unverified_badge: str, peers: PeerGuard | None, files_on: FilesOnBranch | None,
) -> tuple[AnswerPacket, list[str]]:
    """(the facts and relations of what was found, with their evidence; the keys of those rows)."""
    qres = result.outcome
    synced_at = _synced_at(fs, clock, kb_dir, fetched, sync_mode)
    cited, said, ev_by_key = _cited(result, sources, fs, kb_dir)
    passages = [str(ch["chunk_id"]) for ch in passages_in_answer(result.outcome.bundle)]
    now = clock.now()
    itself = peers.itself() if peers is not None else {}
    source_map = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in sources}
    excerpt_by_ev, error_by_ev = excerpts_of(qres.bundle)
    cited_places = [(str(ev["row_key"]), int(ev["seq"])) for ev in cited]
    drift = drift_of(view)
    drift_detail = drift_detail_of(view)
    read_ahead(drift, cited_places)
    packet = build_answer_packet(
        kbs=[itself] if itself else [],
        record_by_key=dates_of(view, codec, dump_dir, said, now) | passage_dates(codec, dump_dir, passages, now),
        stated_by_ev=stated_links(cited, result.store.passages_in(documents_of(cited)), drift),
        date_by_ev=date_citations(cited, pack, source_map, evidence_adapters, now, drift),
        answered_at=now.isoformat(),
        decisions=view.decisions,
        question=qres.question,
        kb=kb_label,
        bundle=qres.bundle,
        ev_by_key=ev_by_key,
        adapter_by_kind={k: v.adapter for k, v in pack.evidence_kinds.items()},
        source_kind_by_name={str(s["name"]): str(s["kind"]) for s in sources},
        repositories=repository_names(sources),
        running_by_ev=beside_rows(cited, source_map, pack, files_on).told,
        edge_by_key=graded_edges(qres.bundle),
        excerpt_by_ev=excerpt_by_ev,
        error_by_ev=error_by_ev,
        drift_by_ev=drift_detail,
        synced_at=synced_at,
        store_fingerprint=compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))[:12],
        sync_mode=sync_mode,
        sync_fetched=mask_tree(fetched),
        stale=result.changed,
        unchecked=result.unchecked,
        gone=len({e["id"] for e in result.gone}),
        leads=qres.leads,
        unverified_badge=unverified_badge,
    )
    return packet, said


def beside_the_text(view: CheckedView, found: QueryOutcome, folders: PeerKB | None, originals: OpenOriginals | None) -> list[str]:
    """The lines of `query.py` behind what was found: rows that were left out, and links to other knowledge bases."""
    out = []
    if view.left_out:
        out.append(f"left out: {view.left_out} row(s) that name another knowledge base or hold its content; check.py says which")
    if view.not_compared:
        out.append(f"not compared: {view.not_compared} knowledge base(s) of your list cannot be read, so a row may hold their content")
    listed = [str(n.get("id")) for v in found.bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    links, more = linked_evidence(content_words(found.question), view.links, listed, folders, originals, view.by_person)
    if links:
        out.append(f"[links] {len(links)} of {len(links) + more} item(s) in other knowledge bases; no facts of this one, and in no count")
        out += [ONLY_THERE] if found.result == NOTHING else []
        out.append("\n".join(render_links(links, more)))
        out.extend(_peer_citations(links))
    return out


def completed(
    packet: AnswerPacket, *, fs: WorkspaceFS, clock: Clock, cfg: Any, kb_dir: str, ended: tuple[tuple[str, str], ...],
    keep: bool, result: str, where: Where, page: Page | None, folders: Callable[[], Mapping[str, object]],
) -> tuple[AnswerPacket, str]:
    """(the packet with what only the computer that asks knows, "" or why the question was not kept).

    `keep`: a question that finds nothing goes to the missed list; a filter that leaves nothing is no gap in the KB.
    """
    packet, warning = with_ended_callers(replace(packet, ended=ended)), ""
    if keep and result == NOTHING and not where:
        try:
            if kept_in := note_missed(fs, clock, cfg, kb_dir, packet.question):
                packet = replace(packet, about=(*packet.about, f"이 질문을 이 컴퓨터의 {kept_in} 에 남겼습니다 (kb.toml 의 missed)"))
        except OSError as exc:  # a KB folder that cannot be written still answers
            warning = f"the question was not kept in the missed list: {exc}"
    if not where and page is None and (words := not_covered(packet)) is not None and (there := folders()):
        packet = replace(packet, about=(*packet.about, look_there(words, there)))
    return packet, warning


def _without_impact_boilerplate(question: str | None, packet: AnswerPacket) -> AnswerPacket:
    if not question or not asks_what_to_look_at(question):
        return packet
    drop = boilerplate_words()
    return replace(
        packet,
        missing=tuple(w for w in packet.missing if w.lower() not in drop),
        facts=tuple(replace(f, lacks=tuple(w for w in f.lacks if w.lower() not in drop)) if f.lacks else f for f in packet.facts),
        leads=tuple(replace(f, lacks=tuple(w for w in f.lacks if w.lower() not in drop)) if f.lacks else f for f in packet.leads),
    )


def _unindexed_impact_symbol(question: str | None, packet: AnswerPacket, result: ViewQuery) -> AnswerPacket | None:
    if not question or not asks_what_to_look_at(question):
        return None
    if result.relations or result.breaks or not packet.missing:
        return None
    if any(not f.weak for f in packet.facts):
        return None
    targets = ", ".join(packet.missing)
    notice = f"변경 전 영향도 질문의 대상 심볼({targets})이 이 위키에 색인되어 있지 않습니다."
    return replace(packet, facts=(), parts={}, result=NOTHING, about=(notice, *(line for line in packet.about if line != DOC_FIRST)))


def _with_answer_tail(
    question: str | None, packet: AnswerPacket, result: ViewQuery, where: Where,
    plan: QueryPlan | None, page: Page | None, include_stale: bool, include_refuted: bool,
) -> AnswerOutcome:
    if question and plan is None and page is None and not include_stale and not include_refuted:  # --in-parts takes neither
        if more := waiting(result.store, question, where, shown_in_text(packet)):
            packet = replace(packet, parts=more.to_dict())
    if missing_symbol := _unindexed_impact_symbol(question, packet, result):
        return AnswerOutcome(True, 0, packet=missing_symbol, result=NOTHING)
    return AnswerOutcome(True, 0, packet=packet, result=result.outcome.result)


def _relations_said(
    view: CheckedView, result: ViewQuery, pack: Pack, facts: Sequence[CitedFact], dates: Dates, all_relations: bool,
) -> tuple[Mapping[str, Any], ...]:
    """Of what the question calls by name; with `all_relations` of every other item that the answer holds, too."""
    if not all_relations:
        return tuple(result.relations)
    named = {str(one.get("id")) for one in result.relations}
    rest = list(dict.fromkeys(f.id for f in facts if f.node_type != "chunk" and f.id not in named))
    return (*result.relations, *relations_of_found(view, result.store, pack, rest, result.outcome, dates))


def _with_relation_layers(packet: AnswerPacket, view: CheckedView, result: ViewQuery, budget: int) -> AnswerPacket:
    if not result.relations:
        return packet
    layers, direct, used = relation_layers(view.current, result.relations, budget)
    named = tuple(e for e in packet.edges if (e["src"], e["rel"], e["dst"]) in direct)
    other = tuple(e for e in packet.edges if (e["src"], e["rel"], e["dst"]) not in direct)
    kept = (*named, *other[:max(0, budget - used)])
    return replace(packet, relation_layers=layers, edges=kept, edges_left_out=packet.edges_left_out + len(packet.edges) - len(kept))


def _answer_from_available(final: AnswerOutcome, warning: str) -> AnswerOutcome:
    pkt = final.packet
    has_any = pkt is not None and (
        final.result != NOTHING or bool(pkt.facts or pkt.edges or pkt.relations or pkt.counts or pkt.drifts or pkt.breaks or pkt.values)
    )
    if warning and not has_any:
        return AnswerOutcome(False, 1, errors=(warning,), result=NOTHING)
    return final


@in_step("answer")
def produce_answer(
    *,
    fs: WorkspaceFS, codec: DumpCodec,
    stores: Callable[[str], KnowledgeStore],
    findings: KeepsFindings,
    clock: Clock, pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_label: str, kb_dir: str, dump_dir: str,
    question: str | None = None, plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    view_cache: ViewCache | None = None,
    sync_mode: str = "auto_before_io", ttl_seconds: int = 1800,
    unverified_badge: str = "미확인",
    latest_sources: frozenset[str] = frozenset(), history: SourceHistory | None = None,
    notes: tuple[str, ...] = (),
    about: Callable[[], tuple[str, ...]] = tuple,  # asked when the originals have been read
    own_reader: Collection[str] = (),  # sources that a program of the user reads
    files_on: FilesOnBranch | None = None,  # None: nothing is compared with a running branch
    include_stale: bool = False, include_refuted: bool = False,
    peers: PeerGuard | None = None,
    where: Where = Where(), page: Page | None = None,
    resolve_after: Callable[[CheckedView], str | None] | None = None,
    grouper: str = NO_GROUPER,
    folders: PeerKB | None = None, originals: OpenOriginals | None = None,
    all_warnings: bool = False,
    all_relations: bool = False,  # of every item of the answer, not only of what the question calls by name
    values: Callable[[], AskedValues] | None = None,
) -> AnswerOutcome:
    """Answer from an in-memory view of the KB. Dumps are never written; `stores` hold the view."""
    with step("check"):
        fetched, fetch_errors = refresh_stamp(
            fs, codec, clock, vcs_by_kind,
            kb_dir=kb_dir, dump_dir=dump_dir, mode=sync_mode, ttl_seconds=ttl_seconds,
        )
    if fetch_errors:
        return AnswerOutcome(False, 1, errors=tuple(fetch_errors))
    with step("read"):
        view, view_errors = open_view(
            fs, codec, clock, pack, vcs_by_kind, evidence_adapters,
            kb_dir=kb_dir, dump_dir=dump_dir, latest_sources=latest_sources, history=history,
            include_refuted=include_refuted, peers=peers,
            stores=stores, notes=findings, cache=view_cache,
        )
    if view is None:
        return AnswerOutcome(False, 1, errors=tuple(view_errors))
    if plan is None and page and page.after and resolve_after is not None:
        after = resolve_after(view)
        if after is None:
            return AnswerOutcome(True, 0)
        page = replace(page, after=after)
    with step("search"):
        result = query_view(
            fs, codec, clock, pack, evidence_adapters, view,
            kb_dir=kb_dir, dump_dir=dump_dir, include_stale=include_stale,
            question=question, plan=plan, use_alignment=use_alignment, cache=cache, where=where, page=page, grouper=grouper, values=values,
        )
    qres = result.outcome
    if not qres.ok:
        return AnswerOutcome(False, qres.exit_code, errors=tuple(qres.errors))
    sources = own_sources(result.store.load_all(without=all_but("source")).table("source"))
    listed = [str(n.get("id")) for v in qres.bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    warnings = [*result_warnings(qres), *doubts(listed, view.decisions)]
    unindexed = unindexed_in_scope(view, where.sources)
    warning = unindexed_documents(unindexed, kb_dir) if unindexed else ""
    if warning:
        warnings.append(told(warning))
    links, more_links = linked_evidence(content_words(qres.question), view.links, listed, folders, originals, view.by_person)
    warnings.extend(_of_others(view, links, qres.result))
    at = len(warnings)  # here stand the warnings about rows, once it is known which rows the answer shows
    warnings.extend(_of_originals(result, notes))

    packet, said = _packet(
        fs=fs, codec=codec, clock=clock, pack=pack, evidence_adapters=evidence_adapters, view=view, result=result, sources=sources,
        kb_label=kb_label, kb_dir=kb_dir, dump_dir=dump_dir, fetched=fetched, sync_mode=sync_mode, unverified_badge=unverified_badge, peers=peers, files_on=files_on,
    )
    passages = sum(fact.node_type == "chunk" for fact in packet.facts)  # those of the originals that are shown beside no row's own text
    warnings[at:at] = _of_rows(view, result, packet, said, all_warnings)
    packet = replace(
        packet, beside=result.beside, links=tuple(links), links_left_out=more_links, filter=tuple(f.to_dict() for f in qres.filtered),
        relations=_relations_said(view, result, pack, packet.facts, lambda keys: dates_of(view, codec, dump_dir, keys, clock.now()), all_relations), breaks=tuple(result.breaks), values=tuple(result.values), result=qres.result, missing=tuple(qres.missing), stands=tuple(qres.stands), near=tuple(qres.near),
        left_out=qres.left_out, edges_left_out=qres.edges_left_out, leads_left_out=qres.leads_left_out,
        about=(*about_the_search(qres, passages, document_first=_has_document_first(qres, packet.facts)), *about()),
        warnings=tuple(dict.fromkeys(warnings)),
        missing_text=missing_texts(codec, dump_dir, where.sources),
    )
    if where and not question and plan is None:  # a list: nothing was asked, rows were chosen
        packet = replace(packet, facts=with_fields(packet.facts, qres.bundle))
    packet = _without_impact_boilerplate(question, packet)
    packet = _with_relation_layers(packet, view, result, pack.max_rows)
    if unread := never_read(view.current, pack, [source for source in sources if source["name"] not in own_reader]):
        line = f"아직 도구로 읽지 않은 저장소: {', '.join(told(u) for u in unread)} (그 코드의 함수와 관계는 답에 없음. 먼저 extract.py, 지도는 map.py)"
        packet = replace(packet, about=(*packet.about, line))
    looked = [one for one in result.relations if "look" in one]
    if not result.breaks and looked and not any(can_break(pack, str(one["type"])) for one in looked):
        line = "1b 영향 추적은 코드·데이터 팩 항목에 적용됩니다 (이 팩의 해당 항목은 대상이 아닙니다)."
        packet = replace(packet, about=(*packet.about, line))
    final = _with_answer_tail(question, packet, result, where, plan, page, include_stale, include_refuted)
    return _answer_from_available(final, warning)


def _has_document_first(found: QueryOutcome, facts: Sequence[CitedFact]) -> bool:
    if DOC_FIRST not in search_notes(found):
        return False
    first = {ch["chunk_id"] for ch in passages_in_answer(found.bundle) if ch.get("document_first")}
    return any(not fact.weak and (fact.node_type == DOCUMENT or (fact.node_type == "chunk" and fact.id in first))
               for fact in facts)
