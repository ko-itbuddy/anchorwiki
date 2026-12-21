"""Pure application use case for DB-first `AnswerPacket` generation."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from kagkit.application.query_uc import execute_query
from kagkit.application.sync_uc import sync_kb
from kagkit.domain.answer_schema import AnswerPacket, build_answer_packet
from kagkit.domain.logical_form import QueryPlan
from kagkit.domain.model import Anchor, DriftStatus, Locator, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import format_row_key
from kagkit.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    SourceCache,
    VersionControl,
    WorkspaceFS,
)


@dataclass(frozen=True)
class AnswerOutcome:
    ok: bool
    exit_code: int
    packet: AnswerPacket | None = None
    errors: tuple[str, ...] = ()


def _resolve_source(raw: dict[str, Any], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw.get("main_branch") is not None else None,
        settings_json=str(raw.get("settings_json") or "{}"),
    )


def produce_answer(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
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
    sync_mode: str = "auto_before_io",
    ttl_seconds: int = 1800,
    auto_refresh: bool = True,
    auto_rebuild: bool = True,
    unverified_badge: str = "미확인",
) -> AnswerOutcome:
    sres = sync_kb(
        fs,
        codec,
        store,
        clock,
        pack,
        vcs_by_kind,
        evidence_adapters,
        kb_dir=kb_dir,
        dump_dir=dump_dir,
        mode=sync_mode,
        ttl_seconds=ttl_seconds,
        auto_refresh=auto_refresh,
        auto_rebuild=auto_rebuild,
    )
    if not sres.ok:
        return AnswerOutcome(False, sres.exit_code, errors=tuple(sres.errors))

    qres = execute_query(
        fs=fs,
        codec=codec,
        store=store,
        clock=clock,
        pack=pack,
        evidence_adapters=evidence_adapters,
        kb_dir=kb_dir,
        dump_dir=dump_dir,
        question=question,
        plan=plan,
        use_alignment=use_alignment,
        cache=cache,
    )
    if not qres.ok:
        return AnswerOutcome(False, qres.exit_code, errors=tuple(qres.errors))

    rows = store.load_all()
    src_map = {str(s["name"]): _resolve_source(s, kb_dir, fs) for s in rows.table("source")}
    source_kind_by_name = {str(s["name"]): str(s["kind"]) for s in rows.table("source")}
    ev_by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ev in rows.table("evidence"):
        ev_by_key[str(ev["row_key"])].append(ev)
    edge_by_key: dict[tuple[str, str, str], dict[str, Any]] = {
        (str(e["src"]), str(e["rel"]), str(e["dst"])): e for e in rows.table("edge")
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
    for rk in sres.downgraded:
        warnings.append(f"변경 감지로 `heuristic` 강등됨: `{rk}`")
    for sup in sres.superseded:
        warnings.append(f"대체된 조항/버전: `{sup}`")

    # Evaluate live drift / superseded status for returned facts so AnswerPacket matches query.py.
    drift_by_ev: dict[tuple[str, int], tuple[str, str]] = {}
    checked_ev_keys: set[tuple[str, int]] = set()
    for vdata in qres.bundle.values():
        if vdata.get("kind") not in ("nodes", "graph"):
            continue
        for item in vdata.get("items", []):
            nid = str(item.get("id") or "")
            if not nid:
                continue
            rk = format_row_key("node", (nid,))
            for ev in ev_by_key.get(rk, []):
                seq = int(ev["seq"])
                ev_id = (rk, seq)
                if ev_id in checked_ev_keys:
                    continue
                checked_ev_keys.add(ev_id)
                ad_name = adapter_by_kind.get(str(ev["kind"]), str(ev["kind"]))
                ad = evidence_adapters.get(ad_name)
                src = src_map.get(str(ev["source"]))
                if ad is None or src is None:
                    continue
                try:
                    loc = Locator(kind=ad_name, data=json.loads(str(ev["locator_json"])))
                    anc = Anchor(kind=ad_name, data=json.loads(str(ev["anchor_json"])))
                    drift = ad.is_current(src, loc, anc)
                except Exception as exc:  # noqa: BLE001
                    error_by_ev.setdefault(ev_id, str(exc))
                    continue
                if drift.status == DriftStatus.SUPERSEDED:
                    new_cite = (
                        ad.format(drift.new_locator or loc, drift.new_anchor)
                        if drift.new_anchor is not None
                        else drift.detail
                    )
                    drift_by_ev[ev_id] = ("superseded", new_cite)
                    warnings.append(
                        f"대체된 구판 근거 포함: `{rk}#{seq}` ({ad.format(loc, anc)} -> {new_cite})"
                    )
                elif drift.status in (DriftStatus.CHANGED, DriftStatus.GONE):
                    drift_by_ev[ev_id] = (drift.status.value, drift.detail)
                    warnings.append(
                        f"변경/누락 근거 감지 ({drift.status.value}): `{rk}#{seq}` ({drift.detail})"
                    )
                elif drift.status == DriftStatus.MOVED:
                    drift_by_ev[ev_id] = ("moved", drift.detail)

    packet = build_answer_packet(
        question=qres.question,
        kb=kb_label,
        bundle=qres.bundle,
        ev_by_key=ev_by_key,
        adapter_by_kind=adapter_by_kind,
        source_kind_by_name=source_kind_by_name,
        edge_by_key=edge_by_key,
        excerpt_by_ev=excerpt_by_ev,
        error_by_ev=error_by_ev,
        drift_by_ev=drift_by_ev,
        synced_at=sres.synced_at,
        store_fingerprint=sres.store_fingerprint,
        sync_mode=sres.mode,
        sync_fetched=sres.fetched_sources,
        warnings=list(dict.fromkeys(warnings)),
        unverified_badge=unverified_badge,
    )
    return AnswerOutcome(True, 0, packet=packet)
