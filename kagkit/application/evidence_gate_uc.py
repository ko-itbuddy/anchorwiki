"""Refuse to write a claim, or a chunk, that does not match its source as it is now."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from kagkit.application.sources import resolve_source
from kagkit.domain.disclosure import PEER_KIND
from kagkit.domain.model import Anchor, DriftStatus, Locator, Source
from kagkit.domain.pack_schema import Pack
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, WorkspaceFS


def stale_evidence(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    evidence: Iterable[dict[str, Any]],
    *,
    kb_dir: str,
    dump_dir: str,
) -> list[str]:
    """Return one message per evidence item that is changed, gone or cannot be checked."""
    sources = {str(s["name"]): s for s in codec.read(dump_dir).table("source")}
    problems: list[str] = []
    for ev in evidence:
        name = str(ev["source"])
        raw = sources.get(name)
        if raw is None:  # unknown source: the gateway rejects it
            continue
        # The item of a link is found by the name of the other KB, which has no place in this one.
        src = Source(name, PEER_KIND, "", None, str(raw["settings_json"] or "{}")) if raw["kind"] == PEER_KIND else resolve_source(raw, kb_dir, fs)
        spec = pack.evidence_kinds.get(str(ev["kind"]))
        adapter_name = spec.adapter if spec else str(ev["kind"])
        adapter = evidence_adapters.get(adapter_name)
        if adapter is None:
            problems.append(f"source {name!r}: evidence cannot be checked (nothing here reads {adapter_name!r})")
            continue
        try:
            loc = Locator(kind=adapter_name, data=json.loads(str(ev["locator_json"])))
            anc = Anchor(kind=adapter_name, data=json.loads(str(ev["anchor_json"])))
            drift = adapter.is_current(src, loc, anc)
            if "text" in ev and adapter.read(src, loc, anc).strip() != str(ev["text"]).strip():
                problems.append(f"source {name!r}: chunk text is not what the source says at its locator")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"source {name!r}: evidence cannot be checked ({exc})")
            continue
        if drift.status in (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED):
            problems.append(f"source {name!r}: evidence is {drift.status.value} at the source ({drift.detail})")
    return problems
