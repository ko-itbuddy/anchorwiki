"""Refuse to write a claim, or a chunk, that does not match its source as it is now."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.application.cut_files import StoredPieces, _clean_detail, original_notice, screened_drift
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.domain.disclosure import PEER_KIND
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, WorkspaceFS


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
    with codec.look(dump_dir) as look:
        rows = look.everything()
    return [said for _, said in stale_items(fs, rows, pack, evidence_adapters, evidence, kb_dir=kb_dir)]


def stale_items(
    fs: WorkspaceFS, rows: Rows, pack: Pack, evidence_adapters: Mapping[str, EvidenceAdapter], evidence: Iterable[dict[str, Any]],
    *, kb_dir: str, stored_pieces: StoredPieces | None = None,
) -> list[tuple[dict[str, Any], str]]:
    """Each evidence item that is changed, gone or cannot be checked, and why."""
    sources = {str(s["name"]): s for s in rows.table("source")}  # with PEER_KIND: it gets no place below
    stored_pieces = stored_pieces or StoredPieces(rows, personal_rules(fs, kb_dir), ())
    problems: list[tuple[dict[str, Any], str]] = []
    for ev in evidence:
        name = str(ev["source"])
        raw = sources.get(name)
        if raw is None:  # unknown source: the gateway rejects it
            continue
        # The item of a link is found by the name of the other KB, which has no place in this one.
        src = Source(name, PEER_KIND, "", None, str(raw["settings_json"] or "{}")) if raw["kind"] == PEER_KIND else resolve_source(raw, kb_dir, fs)
        adapter_name = pack.adapter_of(str(ev["kind"]))
        adapter = evidence_adapters.get(adapter_name)
        if adapter is None:
            problems.append((ev, f"source {name!r}: evidence cannot be checked (nothing here reads {adapter_name!r})"))
            continue
        try:
            loc = Locator(kind=adapter_name, data=json.loads(str(ev["locator_json"])))
            gye = Anchor(kind=adapter_name, data=json.loads(str(ev["anchor_json"])))
            drift = adapter.is_current(src, loc, gye)
            drift, notice = screened_drift(adapter_name, adapter, src, loc, gye, drift, stored_pieces, detail_with_notice=True)
            if not notice and adapter_name not in ("code", "kb") and drift.status in (DriftStatus.SAME, DriftStatus.SUPERSEDED):
                full, snippet = adapter.read_full(src, loc, gye)
                notice = original_notice(src, loc, gye, full, snippet, stored_pieces.settings, stored_pieces.personal, adapter=adapter)
            if notice:
                problems.append((ev, f"source {name!r}: {notice}"))
                continue
            if ev.get("text") is not None and adapter.read(src, loc, gye).strip() != str(ev["text"]).strip():
                problems.append((ev, f"source {name!r}: chunk text is not what the source says at its locator"))
        except Exception as exc:  # noqa: BLE001
            detail = str(exc)
            if adapter_name not in ("code", "kb"):
                detail = _clean_detail(detail, stored_pieces.settings.patterns)
            problems.append((ev, f"source {name!r}: evidence cannot be checked ({detail})"))
            continue
        if drift.status in (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED):
            problems.append((ev, f"source {name!r}: evidence is {drift.status.value} at the source ({drift.detail})"))
    return problems
