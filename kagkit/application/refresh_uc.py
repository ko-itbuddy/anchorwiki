"""Refresh use case: mechanically re-anchor moved evidence, downgrade changed/gone."""

from __future__ import annotations

import json
from dataclasses import dataclass

from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.model import Anchor, DriftStatus, Locator, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.row_hash import parse_row_key
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, WorkspaceFS


@dataclass(frozen=True)
class RefreshOutcome:
    ok: bool
    exit_code: int
    moved: int
    downgraded: list[str]
    superseded: list[str]
    errors: list[str]


def _resolve_source(raw: dict[str, object], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
        settings_json=str(raw["settings_json"]),
    )


def refresh_evidence(
    fs: WorkspaceFS,
    codec: DumpCodec,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
) -> RefreshOutcome:
    rows = codec.read(dump_dir)
    sources = rows.table("source")
    stamp = load_fetch_stamp(fs, kb_dir)
    fresh = require_fresh_fetch([s["name"] for s in sources], stamp, clock.now())
    if not fresh.ok:
        return RefreshOutcome(
            ok=False,
            exit_code=fresh.exit_code,
            moved=0,
            downgraded=[],
            superseded=[],
            errors=[fresh.message],
        )

    src_map = {s["name"]: _resolve_source(s, kb_dir, fs) for s in sources}
    working = rows.copy()
    moved = 0
    downgraded: list[str] = []
    superseded: list[str] = []

    updated_ev = []
    for ev in working.table("evidence"):
        kind_spec = pack.evidence_kinds.get(ev["kind"])
        adapter_name = kind_spec.adapter if kind_spec else ev["kind"]
        adapter = evidence_adapters.get(adapter_name)
        src = src_map.get(ev["source"])
        if adapter is None or src is None:
            updated_ev.append(ev)
            continue
        loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
        anc = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
        drift = adapter.is_current(src, loc, anc)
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
            try:
                tname, pk_parts = parse_row_key(ev["row_key"])
                trow = working.get(tname, pk_parts)
                if trow is not None and trow.get("confidence") == "confirmed":
                    trow["confidence"] = "heuristic"
                    working.upsert(tname, trow)
                    downgraded.append(ev["row_key"])
            except ValueError:
                pass
        updated_ev.append(ev)

    working.set_table("evidence", updated_ev)
    codec.write(dump_dir, working)
    return RefreshOutcome(
        ok=True,
        exit_code=0,
        moved=moved,
        downgraded=sorted(set(downgraded)),
        superseded=superseded,
        errors=[],
    )
