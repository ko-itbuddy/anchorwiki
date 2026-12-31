"""Facts whose original has changed: what the original said, what it says now, and what can be cited now."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.application.cite_uc import evidence_at
from gungye_wiki.application.cut_files import StoredPieces, _clean_detail, original_notice, screened_drift
from gungye_wiki.application.gateway import same_place
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.domain.disclosure import PEER_KIND
from gungye_wiki.domain.model import REVIEWABLE_TABLES, Anchor, Drift, DriftStatus, Locator, Rows, Source
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.row_hash import parse_row_key
from gungye_wiki.ports.protocols import EvidenceAdapter, WorkspaceFS

# Only these say that a stored piece no longer stands; every other answer, and no answer, keeps it.
NO_LONGER_STANDS = (DriftStatus.CHANGED, DriftStatus.GONE)


@dataclass(frozen=True)
class Compared:
    """One stored piece of evidence held against its source; the rest is set when it could be compared."""

    drift: Drift
    adapter: EvidenceAdapter | None = None
    adapter_name: str = ""
    src: Source | None = None
    loc: Locator | None = None
    gye: Anchor | None = None
    not_shown: str = ""


@dataclass(frozen=True)
class Piece:
    seq: int
    source: str
    kind: str
    place: str
    then: str  # "" when the earlier text cannot be read
    then_day: str
    now: str | None  # what stands at the same place; None when nothing does
    why: str
    cite: str  # what `--evidence` takes for this place as it is now; "" when it cannot be cited
    replaces: bool  # citing `cite` takes the stored piece's place; else the stored one has to be named to go


@dataclass(frozen=True)
class ChangedRow:
    row_key: str
    table: str
    pieces: tuple[Piece, ...]


@dataclass(frozen=True)
class NotCompared:
    row_key: str
    seq: int
    source: str
    why: str


@dataclass
class ChangedFacts:
    rows: list[ChangedRow] = field(default_factory=list)
    more: int = 0  # changed rows beyond the limit
    not_compared: list[NotCompared] = field(default_factory=list)
    of_tools: int = 0  # changed rows of origin `extract`, not listed: the map and extract.py write them anew


def compare(
    fs: WorkspaceFS, rows: Rows, pack: Pack, adapters: Mapping[str, EvidenceAdapter], ev: Mapping[str, Any], *, kb_dir: str,
    stored_pieces: StoredPieces | None = None,
) -> Compared:
    """As `stale_items` of evidence_gate_uc.py judges it, with the answer of the adapter kept."""

    def unchecked(why: str) -> Compared:
        return Compared(Drift(status=DriftStatus.UNCHECKED, detail=why))

    name = str(ev["source"])
    raw = rows.get("source", (name,))
    if raw is None:
        return unchecked(f"no source {name!r} is registered")
    adapter_name = pack.adapter_of(str(ev["kind"]))
    adapter = adapters.get(adapter_name)
    if adapter is None:
        return unchecked(f"nothing here reads {adapter_name!r}")
    try:
        peer = raw["kind"] == PEER_KIND
        src = Source(name, PEER_KIND, "", None, str(raw["settings_json"] or "{}")) if peer else resolve_source(raw, kb_dir, fs)
        # A folder that is not on this machine would read as if every document in it was gone.
        if not peer and not src.location.startswith(("http://", "https://")) and not fs.exists(src.location):
            return unchecked(f"the folder of source {name!r} is not there")
        loc = Locator(kind=adapter_name, data=json.loads(str(ev["locator_json"])))
        gye = Anchor(kind=adapter_name, data=json.loads(str(ev["anchor_json"])))
        drift = adapter.is_current(src, loc, gye)
        not_shown = ""
        if adapter_name not in ("code", "kb"):
            pieces = stored_pieces or StoredPieces(rows, personal_rules(fs, kb_dir), ())
            drift, not_shown = screened_drift(adapter_name, adapter, src, loc, gye, drift, pieces)
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)
        if adapter_name not in ("code", "kb"):
            detail = _clean_detail(detail, personal_rules(fs, kb_dir).patterns)
        return unchecked(detail)
    return Compared(drift, adapter, adapter_name, src, loc, gye, not_shown)


def _citable(
    fs: WorkspaceFS, rows: Rows, pack: Pack, adapters: Mapping[str, EvidenceAdapter], ev: Mapping[str, Any], adapter_name: str, kb_dir: str
) -> tuple[str, bool]:
    """A value for `--evidence` that cites this place as it is now, and whether it replaces the stored piece.

    Not the place as an answer prints it: that names the stored piece with its old hash. Each value is tried first.
    """
    source = str(ev["source"])
    where = {k: v for k, v in json.loads(str(ev["locator_json"])).items() if k != "commit"}
    values = []
    if adapter_name == "code" and where.get("path"):
        first = int(where.get("line", 1))
        values.append(f"{source}:{where['path']}:{first}-{int(where.get('line_end', first))}")
    elif adapter_name == "doc" and where.get("doc_id") and "section" in where:
        number = int(where.get("paragraph", 1))
        values.append(f"{source}:{where['doc_id']}:{where['section']}" + (f" #{number}" if number > 1 else ""))
    values.append(json.dumps({"kind": ev["kind"], "source": source, "locator_json": where}, ensure_ascii=False, sort_keys=True))
    other = ""
    for value in values:
        try:
            item = evidence_at([value], rows, pack, fs, kb_dir, adapters)[0]
        except (OSError, RuntimeError, KeyError, TypeError, ValueError):
            continue
        if item["kind"] == ev["kind"] and same_place(item) == same_place(ev):
            return value, True
        other = other or value
    return other, False


def _piece(
    fs: WorkspaceFS, rows: Rows, pack: Pack, adapters: Mapping[str, EvidenceAdapter], ev: Mapping[str, Any], found: Compared, kb_dir: str,
    stored_pieces: StoredPieces,
) -> Piece:
    adapter, src, loc, gye = found.adapter, found.src, found.loc, found.gye
    assert adapter is not None and src is not None and loc is not None and gye is not None  # it was compared
    ask = getattr(adapter, "text_then", None)
    then, day = (ask(src, loc, gye) if ask else None) or ("", "")
    bare = gye.file_alone()
    why = f"{found.drift.status.value}: {found.drift.detail}"
    now: str | None
    try:
        if found.not_shown:
            full, now = "", None
            why += f" ({found.not_shown})"
        elif found.adapter_name in ("code", "kb"):
            full, now = "", adapter.read(src, loc, bare) or None
        else:
            full, now = adapter.read_full(src, loc, bare)
            now = now or None
    except (OSError, RuntimeError, KeyError, ValueError):
        full, now = "", None
    if now is not None and (notice := original_notice(src, loc, bare, full, now, stored_pieces.settings, stored_pieces.personal, adapter=adapter)):
        now = None
        why += f" ({notice})"
    shown, _, version = adapter.format(loc, bare).rpartition("@")
    place = f"{src.name}:" + (shown if version and all(c.isalnum() or c in "_.:-" for c in version) and shown else adapter.format(loc, bare))
    cite, replaces = ("", False) if now is None else _citable(fs, rows, pack, adapters, ev, found.adapter_name, kb_dir)
    return Piece(
        int(ev["seq"]), src.name, str(ev["kind"]), place, then, day, now,
        why, cite, replaces,
    )


def changed_rows(
    fs: WorkspaceFS, rows: Rows, pack: Pack, adapters: Mapping[str, EvidenceAdapter], *, kb_dir: str,
    only: Collection[str] | None = None, limit: int | None = None,
) -> ChangedFacts:
    """The rows that rest on a text that is changed or gone, with the pieces that are."""
    linked = {str(s["name"]) for s in rows.table("source") if s["kind"] == PEER_KIND}  # another knowledge base: not shown here
    by_row: dict[str, list[dict[str, Any]]] = {}
    for ev in rows.table("evidence"):
        key = str(ev["row_key"])
        if (only is None or key in only) and str(ev["source"]) not in linked:
            by_row.setdefault(key, []).append(ev)
    stored_pieces = StoredPieces(rows, personal_rules(fs, kb_dir), ())
    facts = ChangedFacts()
    for key in sorted(by_row):
        try:
            table, pk = parse_row_key(key)
        except ValueError:
            continue
        row = rows.get(table, pk) if table in REVIEWABLE_TABLES else None
        if row is None:
            continue
        of_tool = row.get("origin") == "extract"
        changed: list[tuple[dict[str, Any], Compared]] = []
        for ev in sorted(by_row[key], key=lambda e: int(e["seq"])):
            found = compare(fs, rows, pack, adapters, ev, kb_dir=kb_dir, stored_pieces=stored_pieces)
            if found.drift.status in NO_LONGER_STANDS:
                changed.append((ev, found))
            elif found.drift.status == DriftStatus.UNCHECKED and not of_tool:
                facts.not_compared.append(NotCompared(key, int(ev["seq"]), str(ev["source"]), found.drift.detail))
        if not changed:
            continue
        if of_tool:
            facts.of_tools += 1
        elif limit is not None and len(facts.rows) >= limit:
            facts.more += 1
        else:
            facts.rows.append(ChangedRow(key, table, tuple(_piece(fs, rows, pack, adapters, ev, found, kb_dir, stored_pieces) for ev, found in changed)))
    return facts
