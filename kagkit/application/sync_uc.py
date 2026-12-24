"""Static pre-I/O and periodic KB sync use case (zero AI calls)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from kagkit.application.build_uc import build_kb
from kagkit.application.fetch_uc import all_rows, fetch_sources, load_fetch_stamp, stored_table
from kagkit.application.ingest_uc import ingest_sources
from kagkit.application.refresh_uc import refresh_evidence
from kagkit.application.sources import own_sources
from kagkit.domain.redaction import Refusal
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.freshness import FETCH_FRESHNESS_MAX_SECONDS, require_fresh_fetch
from kagkit.domain.pack_schema import Pack
from kagkit.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    VersionControl,
    WorkspaceFS,
)


@dataclass(frozen=True)
class SyncOutcome:
    ok: bool
    exit_code: int
    mode: str
    fetched_sources: list[str] = field(default_factory=list)
    moved: int = 0
    downgraded: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    rebuilt: bool = False
    synced_at: str = ""
    store_fingerprint: str = ""
    errors: list[str] = field(default_factory=list)
    refused: tuple[Refusal, ...] = ()
    personal: list[tuple[str, str, int, str]] = field(default_factory=list)  # not stored: (source, document, line, kind)


def needs_fetch(
    source_names: list[str],
    stamp: dict[str, str] | None,
    now: datetime,
    mode: str,
    ttl_seconds: int,
) -> bool:
    if mode == "manual" or not source_names:
        return False
    if mode == "always":
        return True
    effective_ttl = max(0, min(ttl_seconds, FETCH_FRESHNESS_MAX_SECONDS))
    return not require_fresh_fetch(
        source_names, stamp, now, max_age_seconds=effective_ttl
    ).ok


def plan_sync_kb(
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    *,
    kb_dir: str,
    dump_dir: str,
    mode: str = "auto_before_io",
    ttl_seconds: int = 1800,
    refused: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Read-only sync planner: report per-source freshness and needed actions (0 writes, 0 AI calls).

    It knows only what the last fetch left behind and says so: no source is compared with its
    origin here. `refused` are sources that may not be opened, with the reason.
    """
    now = clock.now()
    rows = all_rows(codec, dump_dir)
    sources = list(own_sources(rows.table("source")))
    stamp = load_fetch_stamp(fs, kb_dir, now) or {}
    effective_ttl = max(0, min(ttl_seconds, FETCH_FRESHNESS_MAX_SECONDS))

    ev_sources = {str(e["source"]) for e in rows.table("evidence")}
    chunk_sources = {str(c["source"]) for c in rows.table("chunk")}

    expected_fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
    actual_fp = store.fingerprint()
    needs_rebuild = actual_fp is None or actual_fp != expected_fp

    items: list[dict[str, object]] = []
    for raw in sources:
        name = str(raw["name"])
        kind = str(raw["kind"])
        why = (refused or {}).get(name, "")
        ts = stamp.get(name)
        fresh = require_fresh_fetch([name], stamp, now, max_age_seconds=effective_ttl)
        actions: list[str] = []
        if mode != "manual" and (mode == "always" or not fresh.ok):
            actions.append("fetch")
        if name not in chunk_sources:
            actions.append("ingest")
        if name not in ev_sources:
            actions.append("extract")
        elif "fetch" in actions:
            actions.append("refresh")
        if needs_rebuild:
            actions.append("rebuild")
        items.append(
            {
                "source": name,
                "kind": kind,
                "last_fetched": ts or "missing",
                "fresh": fresh.ok,
                "checked": False,
                "refused": why,
                "action": "REFUSED, not read" if why else " + ".join(actions) or (
                    "nothing to do as of the last fetch, not checked now" if ts else "never fetched"
                ),
            }
        )

    return {
        "kb_dir": kb_dir,
        "mode": mode,
        "ttl_seconds": effective_ttl,
        "store_fingerprint": (actual_fp or "missing")[:12],
        "expected_fingerprint": expected_fp[:12],
        "needs_rebuild": needs_rebuild,
        "sources": items,
    }


def sync_kb(
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    mode: str = "auto_before_io",
    ttl_seconds: int = 1800,
    auto_refresh: bool = True,
    auto_rebuild: bool = True,
    latest_sources: frozenset[str] = frozenset(),
) -> SyncOutcome:
    """Mechanically synchronize git commits, document revisions, drift flags, and SQLite index."""
    now = clock.now()
    rows = all_rows(codec, dump_dir)
    source_names = [str(s["name"]) for s in own_sources(rows.table("source"))]
    stamp = load_fetch_stamp(fs, kb_dir, now)

    fetched_list: list[str] = []
    errors: list[str] = []
    refused: list[Refusal] = []
    personal: list[tuple[str, str, int, str]] = []
    moved = 0
    downgraded: list[str] = []
    superseded: list[str] = []
    rebuilt = False

    if needs_fetch(source_names, stamp, now, mode, ttl_seconds):
        fres = fetch_sources(
            fs, codec, clock, vcs_by_kind, kb_dir=kb_dir, dump_dir=dump_dir
        )
        if not fres.ok:
            return SyncOutcome(
                ok=False,
                exit_code=1,
                mode=mode,
                synced_at=now.isoformat(),
                errors=list(fres.errors),
            )
        fetched_list = sorted(fres.fetched.keys())
        if (auto_refresh or latest_sources) and rows.table("evidence"):
            rres = refresh_evidence(
                fs,
                codec,
                clock,
                pack,
                evidence_adapters,
                kb_dir=kb_dir,
                dump_dir=dump_dir,
            )
            if not rres.ok:
                errors.extend(rres.errors)
            else:
                refused.extend(rres.refused)
                moved = rres.moved
                downgraded = list(rres.downgraded)
                superseded = list(rres.superseded)

    # Stored chunk text of a remote source is a copy: re-chunk it so old text is never served.
    chunked = {str(c["source"]) for c in stored_table(codec, dump_dir, "chunk")}
    for name in sorted(latest_sources & chunked):
        ires = ingest_sources(
            fs,
            codec,
            pack,
            vcs_by_kind,
            evidence_adapters,
            kb_dir=kb_dir,
            dump_dir=dump_dir,
            source_filter=name,
            only_if_changed=True,
        )
        errors.extend(ires.errors)
        refused.extend(ires.refused)
        personal.extend(ires.personal)

    expected_fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
    actual_fp = store.fingerprint()
    if (auto_rebuild or latest_sources) and (actual_fp is None or actual_fp != expected_fp):
        bres = build_kb(codec, store, clock, dump_dir, pack)
        if not bres.ok:
            return SyncOutcome(
                ok=False,
                exit_code=1,
                mode=mode,
                fetched_sources=fetched_list,
                moved=moved,
                downgraded=downgraded,
                superseded=superseded,
                synced_at=now.isoformat(),
                errors=list(bres.errors) + errors,
                refused=tuple(refused),
                personal=personal,
            )
        rebuilt = True
        actual_fp = bres.fingerprint or store.fingerprint() or expected_fp

    if fetched_list or rebuilt:
        synced_at = now.isoformat()
    elif stamp:
        synced_at = max(stamp.values())
    elif mode == "manual":
        synced_at = "manual(not-synced)"
    else:
        synced_at = "never"

    return SyncOutcome(
        ok=not errors and not refused and not personal,
        exit_code=1 if errors or refused or personal else 0,
        mode=mode,
        fetched_sources=fetched_list,
        moved=moved,
        downgraded=downgraded,
        superseded=superseded,
        rebuilt=rebuilt,
        synced_at=synced_at,
        store_fingerprint=(actual_fp or "")[:12],
        errors=errors,
        refused=tuple(refused),
        personal=personal,
    )
