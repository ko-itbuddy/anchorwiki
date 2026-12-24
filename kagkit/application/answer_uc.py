"""Pure application use case for DB-first `AnswerPacket` generation."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from kagkit.application.findings import KeepsFindings
from kagkit.application.index_uc import never_read
from kagkit.application.parts_uc import waiting
from kagkit.application.wiki_reads import CitedEvidence
from kagkit.domain.found_rows import FOUND, NOTHING, UNDECIDED, QueryOutcome
from kagkit.application.source_dates_uc import chunk_as_cited, date_citations
from kagkit.application.stated_links_uc import documents_of, stated_links
from kagkit.application.view_uc import CheckedView, dates_of, drift_detail_of, drift_of, open_view, query_view, refresh_stamp, warnings_of_rows
from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.application.links_uc import OpenOriginals, ONLY_THERE, links_for
from kagkit.application.sources import all_but, own_sources, resolve_source
from kagkit.domain.decision import doubts
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.alignment import WEAK, content_words
from kagkit.domain.answer_schema import NEXT_PAGE, AnswerPacket, build_answer_packet, shown_in_text
from kagkit.domain.filters import Filtered, Page, Where
from kagkit.domain.grouping import NO_GROUPER
from kagkit.domain.logical_form import QueryPlan
from kagkit.domain.pack_schema import Pack
from kagkit.domain.read_from import repository_names
from kagkit.domain.redaction import MASK, mask_tree
from kagkit.domain.relations import edges_in, ids_on_lines
from kagkit.domain.row_hash import format_row_key
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.steps import in_step, step
from kagkit.domain.told import span, told
from kagkit.ports.protocols import (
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


@dataclass(frozen=True)
class AnswerOutcome:
    ok: bool
    exit_code: int
    packet: AnswerPacket | None = None
    errors: tuple[str, ...] = ()
    result: str = FOUND


def _missing_as(only_parts: Mapping[str, Sequence[str]]) -> Callable[[str], str]:
    return lambda word: f"{word} (조각으로만 있음: {', '.join(only_parts[word])})" if word in only_parts else word


def _beside_the_rows(found: QueryOutcome) -> list[str]:
    """What a reader must know of the search and does not see in the rows."""
    out = [f"한곳에 다 있지 않음: {'; '.join(', '.join(one['words']) + ' → ' + ', '.join(one['in']) for one in found.stands)}"] if found.stands else []
    out += [f"{name} 은(는) 여기서 이렇게 적음: {', '.join(ways)}" for name, ways in found.spelled.items()]
    out += [f"맞지만 자리가 없어 뺀 것: {found.no_place}건 (--limit 으로 더 보임)"] if found.no_place else []
    out += [f"물은 이름과 똑같은 행이 더 있음: {found.called_left_out}건 (--limit 으로 더 보임)"] if found.called_left_out else []
    return out + ([f"질문에 덜 맞아 뺀 행: {weaker}건"] if (weaker := found.left_out - found.no_place) else [])


def _filter_lines(done: Filtered, listing: bool, passages: int) -> list[str]:
    lines = [f"거른 조건: {done.said} (기록된 행 {done.matched}건, 문서 문단 {passages}건)"]
    how = "함께 보임" if done.unknown_shown else "뺌, --include-unknown 이면 보임"
    lines += [f"{name} 값이 기록되지 않은 행: {count}건 ({how})" for name, count in done.unknown.items() if count]
    if done.short:
        more = f" 외 {len(done.short) - 3}개" if len(done.short) > 3 else ""
        lines.append(f"이 목록은 모자랄 수 있음: 읽지 못하는 라이브러리 {', '.join(done.short[:3])}{more} 를 코드가 씀")
    if done.texts:
        lines.append("조건에 맞는 행은 없음. 원문 문단은 이 목록에 없음: 찾을 말을 함께 적거나, 같은 조건에 `--in-parts --every-passage` 를 붙이면 보임")
    if done.passages:
        left = "날짜를 몰라 뺌 (--include-unknown 을 붙이거나 조건 없이 물으면 보임)" if done.undated else "이 조건으로 가릴 수 없어 뺌 (조건 없이 물으면 보임)"
        lines.append(f"원문 문단 {done.passages}개는 바뀐 날짜를 몰라 가리지 못함" if listing else f"질문에 맞는 원문 문단 {done.passages}개는 {left}")
    return lines + ([f"{NEXT_PAGE} --after {quoted(done.next)}{in_powershell(done.next)}"] if done.next else [])


def about_others(view: CheckedView) -> list[str]:
    """What the answer says of rows with content of other KBs. Only how many: a name or a word would tell what was left out."""
    said = []
    if view.left_out:
        said.append(f"다른 지식 베이스의 이름이나 내용이 든 행 {view.left_out}개를 뺐습니다. 어떤 행인지는 `check.py`가 알려 줍니다.")
    if view.not_compared:
        said.append(f"목록에 있는 지식 베이스 {view.not_compared}개를 읽지 못해, 거기 내용이 섞였는지 확인하지 못했습니다.")
    return said


@in_step("answer")
def produce_answer(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    stores: Callable[[str], KnowledgeStore],
    findings: KeepsFindings,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_label: str,
    kb_dir: str,
    dump_dir: str,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    view_cache: ViewCache | None = None,
    sync_mode: str = "auto_before_io",
    ttl_seconds: int = 1800,
    unverified_badge: str = "미확인",
    latest_sources: frozenset[str] = frozenset(),
    history: SourceHistory | None = None,
    notes: tuple[str, ...] = (),
    about: Callable[[], tuple[str, ...]] = tuple,  # asked when the originals have been read
    include_stale: bool = False,
    include_refuted: bool = False,
    peers: PeerGuard | None = None,
    where: Where = Where(),
    page: Page | None = None,
    grouper: str = NO_GROUPER,
    folders: PeerKB | None = None,
    originals: OpenOriginals | None = None,
    all_warnings: bool = False,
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
    with step("search"):
        result = query_view(
            fs, codec, clock, pack, evidence_adapters, view,
            kb_dir=kb_dir, dump_dir=dump_dir, include_stale=include_stale,
            question=question, plan=plan, use_alignment=use_alignment, cache=cache, where=where, page=page, grouper=grouper,
        )
    qres = result.outcome
    if not qres.ok:
        return AnswerOutcome(False, qres.exit_code, errors=tuple(qres.errors))

    rows = result.store.load_all(without=all_but("source"))
    src_map = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))}
    source_kind_by_name = {str(s["name"]): str(s["kind"]) for s in own_sources(rows.table("source"))}
    ev_by_key = CitedEvidence(result.store)
    # The rows as they were read for the question, graded there. A masked name is no key: such an edge gets no grade from here.
    edge_by_key: dict[tuple[str, str, str], dict[str, Any]] = {
        ends: e for data in qres.bundle.values() for e in (data.get("items", []) if data.get("kind") == "edges" else data.get("edges", []))
        for ends in ((str(e["src"]), str(e["rel"]), str(e["dst"])),) if MASK not in "".join(ends)
    }
    adapter_by_kind = {k: v.adapter for k, v in pack.evidence_kinds.items()}

    excerpt_by_ev: dict[tuple[str, int], str] = {}
    error_by_ev: dict[tuple[str, int], str] = {}
    for vdata in qres.bundle.values():
        if vdata.get("kind") == "sources":
            for s in vdata.get("items", []):
                rk = str(s.get("row_key") or "")
                seq = int(s.get("seq") or 0)
                if rk and seq > 0:
                    if s.get("read_error"):
                        error_by_ev[(rk, seq)] = str(s["read_error"])
                    elif s.get("text"):
                        excerpt_by_ev[(rk, seq)] = str(s["text"])

    warnings: list[str] = []
    if qres.result == NOTHING:
        hint = f"비슷한 기록어: {', '.join(qres.near)}. 이 말로 다시 물어보세요." if qres.near else "비슷한 기록어도 없습니다."
        warnings.append("조건에 맞는 기록이 없습니다." if qres.filtered else f"맞는 기록이 없습니다. {hint}")
    elif qres.result == WEAK and any(one.passages or one.texts for one in qres.filtered) and not any(d.get("items") or d.get("chunk_hits") for d in qres.bundle.values()):
        warnings.append("조건에 맞는 기록된 행은 없지만 원문 문단은 있습니다. 없다는 뜻이 아니니 위의 '거른 조건' 줄을 보세요.")
    elif qres.result == WEAK:
        warnings.append("질문에 충분히 맞는 기록이 없습니다. 아래 행은 질문의 일부만 맞으니 다른 이야기일 수 있습니다.")
    elif qres.result == UNDECIDED:
        warnings.append("기록은 있지만 아직 정해지지 않은 내용입니다 (`undecided`).")
    listed = [str(n.get("id")) for v in qres.bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])]
    warnings.extend(doubts(listed, view.decisions))
    links, more_links = links_for(content_words(qres.question), view.links, listed, folders, originals, view.by_person)
    if links and qres.result == NOTHING:
        warnings.append(ONLY_THERE)
    warnings.extend(about_others(view))
    if unfit := sum(1 for link in links if link["status"] in ("changed", "gone") and not link["waits_for_review"]):
        warnings.append(f"다른 지식 베이스로 이어진 항목 가운데 {unfit}개가 거기서 바뀌었거나 없습니다. 3a 를 확인하세요.")
    at = len(warnings)  # here stand the warnings about rows, once it is known which rows the answer shows

    drift_by_ev = drift_detail_of(view)
    for entry in result.changed:
        warnings.append(f"원본이 바뀜 ({entry['status']}): `{span(entry['id'])}` ({told(entry['locator'])})")
    for entry in result.unchecked:
        warnings.append(f"원본을 확인하지 못함 (could not be checked): `{span(entry['id'])}` ({told(entry['locator'])})")
    warnings.extend(told(note) for note in notes)
    if qres.several_unread:
        warnings.append(f"이름 하나에 정의가 여럿인지 파일 {qres.several_unread}개에서 확인하지 못했습니다. 파서 패키지(`map`)가 이 환경에 없거나, 파일이 너무 크거나 너무 깊게 겹쳐 있거나, 저장소에서 그 커밋을 읽을 수 없습니다.")

    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    if fetched:
        synced_at = clock.now().isoformat()
    elif stamp:
        synced_at = max(stamp.values())
    else:
        synced_at = "manual(not-synced)" if sync_mode == "manual" else "never"

    cited: list[dict[str, Any]] = []
    said: list[str] = []
    ev_by_key.read_for((*qres.bundle.values(), {"kind": "nodes", "items": qres.leads}))
    for vdata in (*qres.bundle.values(), {"kind": "nodes", "items": qres.leads}):
        items = vdata.get("items", [])
        if vdata.get("kind") in ("nodes", "graph"):
            cited += [ev for n in items for ev in ev_by_key.get(f"node:{n.get('id')}", [])]
            said += [format_row_key("node", (n["id"],)) for n in items]
        elif vdata.get("kind") == "chunks":
            cited += [chunk_as_cited(ch, src_map) for ch in items]
        edges = items if vdata.get("kind") == "edges" else vdata.get("edges", [])
        cited += [ev for e in edges for ev in ev_by_key.get(f"edge:{e.get('src')}|{e.get('rel')}|{e.get('dst')}", [])[:1]]
        said += [format_row_key("edge", (e["src"], e["rel"], e["dst"])) for e in edges]
    now = clock.now()

    itself = peers.itself() if peers is not None else {}
    packet = build_answer_packet(
        kbs=[itself] if itself else [],
        record_by_key=dates_of(view, codec, dump_dir, said, now),
        stated_by_ev=stated_links(cited, result.store.passages_in(documents_of(cited)), drift_of(view)),
        date_by_ev=date_citations(cited, pack, src_map, evidence_adapters, now, drift_of(view)),
        answered_at=now.isoformat(),
        decisions=view.decisions,
        question=qres.question,
        kb=kb_label,
        bundle=qres.bundle,
        ev_by_key=ev_by_key,
        adapter_by_kind=adapter_by_kind,
        source_kind_by_name=source_kind_by_name,
        repositories=repository_names(own_sources(rows.table("source"))),
        edge_by_key=edge_by_key,
        excerpt_by_ev=excerpt_by_ev,
        error_by_ev=error_by_ev,
        drift_by_ev=drift_by_ev,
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
    passages = sum(fact.node_type == "chunk" for fact in packet.facts)  # those of the originals that are shown beside no row's own text
    named = ids_on_lines(result.relations)
    shown = {
        *said,
        *(fact.id for fact in packet.facts if fact.node_type == "chunk"),
        *(format_row_key("edge", edge) for edge in edges_in(result.relations) if {edge[0], edge[2]} <= named),
    }
    asked = {*view.downgraded.every(), *view.newer.every()} if all_warnings else set(shown)
    for found in (view.downgraded, view.newer, view.stale):
        found.read(asked)
    mine = warnings_of_rows(view.downgraded, view.stale, view.newer, asked)
    if others := view.warned - len(set(mine)):  # the packet shows equal texts once
        mine.append(f"이 답에 나오지 않은 항목의 경고가 {others}개 더 있습니다. 같은 명령에 --all-warnings 를 붙이면 모두 보입니다.")
    warnings[at:at] = mine
    packet = replace(packet, beside=result.beside, links=tuple(links), links_left_out=more_links, filter=tuple(f.to_dict() for f in qres.filtered), relations=tuple(result.relations), result=qres.result, missing=tuple(qres.missing), stands=tuple(qres.stands), near=tuple(qres.near), left_out=qres.left_out, edges_left_out=qres.edges_left_out, leads_left_out=qres.leads_left_out, about=(*((f"이 지식 베이스에 없는 낱말: {', '.join(map(_missing_as(qres.only_parts), qres.missing))}",) if qres.missing else ()), *(line for f in qres.filtered for line in _filter_lines(f, not (qres.question or "").strip(), passages)), *(f"넓혀 찾은 말: {w.replace(' as ', ' → ', 1)}" for w in qres.widened), *_beside_the_rows(qres), *about()), warnings=tuple(dict.fromkeys(warnings)))
    if unread := never_read(view.current, pack, own_sources(rows.table("source"))):
        line = f"아직 도구로 읽지 않은 저장소: {', '.join(told(u) for u in unread)} (그 코드의 함수와 관계는 답에 없음. 먼저 extract.py, 지도는 map.py)"
        packet = replace(packet, about=(*packet.about, line))
    if question and plan is None and page is None and not include_stale and not include_refuted:  # --in-parts takes neither
        if more := waiting(result.store, question, where, shown_in_text(packet)):
            packet = replace(packet, parts=more.to_dict())
    return AnswerOutcome(True, 0, packet=packet, result=qres.result)
