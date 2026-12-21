"""Static pre-I/O and periodic KB sync use case (zero AI calls)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from kagkit.application.build_uc import build_kb
from kagkit.application.fetch_uc import fetch_sources, load_fetch_stamp
from kagkit.application.refresh_uc import refresh_evidence
from kagkit.domain.derived import compute_fingerprint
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


def _needs_fetch(
    source_names: list[str],
    stamp: dict[str, str],
    now: datetime,
    mode: str,
    ttl_seconds: int,
) -> bool:
    if mode == "manual":
        return False
    if mode == "always":
        return True
    if not source_names:
        return False
    for name in source_names:
        raw = stamp.get(name)
        if not raw:
            return True
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return True
        age = (now - dt).total_seconds()
        if age > ttl_seconds:
            return True
    return False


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
) -> SyncOutcome:
    """Mechanically synchronize git commits, document revisions, drift flags, and SQLite index."""
    now = clock.now()
    rows = codec.read(dump_dir)
    source_names = [str(s["name"]) for s in rows.table("source")]
    stamp = load_fetch_stamp(fs, kb_dir)

    fetched_list: list[str] = []
    errors: list[str] = []
    moved = 0
    downgraded: list[str] = []
    superseded: list[str] = []
    rebuilt = False

    if _needs_fetch(source_names, stamp, now, mode, ttl_seconds):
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
        if auto_refresh and rows.table("evidence"):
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
                moved = rres.moved
                downgraded = list(rres.downgraded)
                superseded = list(rres.superseded)
    elif mode != "manual" and auto_refresh and mode == "always" and rows.table("evidence"):
        rres = refresh_evidence(
            fs,
            codec,
            clock,
            pack,
            evidence_adapters,
            kb_dir=kb_dir,
            dump_dir=dump_dir,
        )
        if rres.ok:
            moved = rres.moved
            downgraded = list(rres.downgraded)
            superseded = list(rres.superseded)

    expected_fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
    actual_fp = store.fingerprint()
    if auto_rebuild and (actual_fp is None or actual_fp != expected_fp):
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
            )
        rebuilt = True
        actual_fp = expected_fp

    return SyncOutcome(
        ok=len(errors) == 0,
        exit_code=0 if not errors else 1,
        mode=mode,
        fetched_sources=fetched_list,
        moved=moved,
        downgraded=downgraded,
        superseded=superseded,
        rebuilt=rebuilt,
        synced_at=now.isoformat(),
        store_fingerprint=(actual_fp or "")[:12],
        errors=errors,
    )
