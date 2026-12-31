"""Resolve the excerpts for the human review window and record its decisions."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from kagkit.application.changed_evidence_uc import NO_LONGER_STANDS, compare
from kagkit.application.cut_files import StoredPieces, original_notice
from kagkit.application.evidence_gate_uc import stale_items
from kagkit.application.review_uc import BatchDecision, apply_batch_reviews, partly_shown, review_items
from kagkit.application.texts_uc import personal_rules
from kagkit.domain.model import REVIEWABLE_TABLES, Anchor, DriftStatus, Locator, Rows, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import mask_values
from kagkit.domain.review_window import Excerpt, WindowItem, validate_verdicts
from kagkit.domain.row_hash import compute_row_sha256, row_key_for_row
from kagkit.domain.text_hash import sha256_text
from kagkit.ports.protocols import Clock, DumpCodec, EvidenceAdapter, RowChecker, WorkspaceFS


def _statement(table: str, key: str, row: Mapping[str, Any]) -> str:
    words = dict.fromkeys(str(row[field]) for field in (
        "label", "name", "title", "phrase", "statement", "summary", "description", "note", "text", "surface",
    ) if row.get(field))
    if table == "edge":
        relation = f"{row['src']} — {row['rel']} → {row['dst']}"
        return "\n".join((relation, *words))
    return "\n".join(words) or key


def _matches_quote(anc: Anchor, text: str, full: str = "") -> bool:
    if not text.strip():
        return False
    paragraph_sha = anc.data.get("paragraph_sha256")
    expected = paragraph_sha or anc.data.get("sha256")
    if not expected:
        return False
    if anc.kind == "code":
        return expected in (sha256_text(text), sha256_text(text.strip("\n")))
    if expected == sha256_text(text.strip()):
        return True
    # Web and older paper anchors can record the whole page rather than the excerpt.
    return bool(full and not paragraph_sha and anc.kind in ("web", "paper") and expected == sha256_text(full.strip()))


def _historical_quote(
    adapter: EvidenceAdapter, src: Source, loc: Locator, anc: Anchor, stored: StoredPieces,
) -> str | None:
    def visible(full: str, text: str) -> bool:
        return not original_notice(src, loc, anc, full, text, stored.settings, stored.personal, adapter=adapter)

    try:
        full, text = adapter.read_full(src, loc, anc)
    except (OSError, RuntimeError, KeyError, TypeError, ValueError):
        full, text = "", ""
    try:
        # The KB reader checks its item digest during the anchored read.
        if _matches_quote(anc, text, full) or (loc.kind == "kb" and anc.data.get("sha256") and text.strip()):
            return text if visible(full, text) else None
        if (then := getattr(adapter, "text_then", None)) is not None:
            previous = then(src, loc, anc)
            if previous and previous[0].strip() and visible("", previous[0]):
                # The code adapter can also prove a projected excerpt against a blob-and-range digest.
                if _matches_quote(anc, previous[0]) or (loc.kind == "code" and anc.data.get("sha256")):
                    return str(previous[0])
    except (OSError, RuntimeError, KeyError, TypeError, ValueError):
        pass
    return None


@dataclass(frozen=True)
class ReviewWindow:
    fs: WorkspaceFS
    pack: Pack
    adapters: Mapping[str, EvidenceAdapter]
    kb_dir: str
    codec: DumpCodec
    dump_dir: str
    clock: Clock
    check_rows: RowChecker
    readable: Callable[[Rows], Rows]

    def _excerpt(self, rows: Rows, evidence: dict[str, Any], stored: StoredPieces) -> Excerpt:
        source = mask_values(str(evidence["source"]))
        found = compare(self.fs, rows, self.pack, self.adapters, evidence, kb_dir=self.kb_dir, stored_pieces=stored)
        changed = found.drift.status in NO_LONGER_STANDS
        needs_proof = found.drift.status in (DriftStatus.SAME, DriftStatus.MOVED)
        adapter, src, loc, anc = found.adapter, found.src, found.loc, found.anc
        if adapter is None or src is None or loc is None or anc is None or found.not_shown:
            return Excerpt(source, changed=changed or needs_proof)
        if found.drift.status == DriftStatus.UNCHECKED:
            return Excerpt(source)
        here = found.drift.new_locator or loc
        anchor = found.drift.new_anchor or anc.file_alone()
        full, text = "", ""
        if found.drift.status != DriftStatus.GONE:
            try:
                full, text = adapter.read_full(src, here, anchor)
                if not text.strip() or original_notice(src, here, anchor, full, text, stored.settings, stored.personal, adapter=adapter):
                    text = ""
            except (OSError, RuntimeError, KeyError, TypeError, ValueError):
                text = ""

        previous = None
        if changed or (needs_proof and not _matches_quote(anc, text, full if here == loc else "")):
            previous = _historical_quote(adapter, src, loc, anc, stored)
            changed = changed or not text or text != previous
        code = loc.kind == "code"
        old = mask_values(previous, code=code) if changed and previous else None
        safe = mask_values(text, code=code)
        return Excerpt(source, text=safe, old_text=old, current_text=(safe or None) if changed else None, changed=changed)

    def _queue(self, saved: Rows, only: Collection[str] | None = None) -> list[WindowItem]:
        rows = self.readable(saved)
        cut = partly_shown(saved, rows)
        pending = {
            item.row_key for table in REVIEWABLE_TABLES for item in review_items(rows, table)
            if only is None or item.row_key in only
        }
        evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
        rounds: dict[str, int] = defaultdict(int)
        for entry in rows.table("evidence"):
            evidence[entry["row_key"]].append(entry)
        for review in rows.table("review"):
            key = review["row_key"]
            rounds[key] = max(rounds[key], int(review["round"]))
        stored = StoredPieces(rows, personal_rules(self.fs, self.kb_dir), ())
        items: list[WindowItem] = []
        for table in sorted(REVIEWABLE_TABLES):
            for row in rows.table(table):
                key = row_key_for_row(table, row)
                if key in cut or (only is not None and key not in only) or mask_values(key) != key:
                    continue
                if key not in pending and (row.get("origin") == "extract" or not evidence[key]):
                    continue
                evs = sorted(evidence[key], key=lambda entry: int(entry["seq"]))
                pieces = tuple(self._excerpt(rows, ev, stored) for ev in evs)
                if key not in pending and not any(piece.changed for piece in pieces):
                    continue
                evidence_ok = bool(pieces) and all(piece.text.strip() and not piece.changed for piece in pieces)
                if evidence_ok and stale_items(self.fs, rows, self.pack, self.adapters, evs, kb_dir=self.kb_dir, stored_pieces=stored):
                    evidence_ok = False
                items.append(WindowItem(
                    key, compute_row_sha256(table, row, evs), rounds[key] + 1,
                    mask_values(_statement(table, key, row)), pieces, evidence_ok,
                ))
        return items

    def queue(self) -> list[WindowItem]:
        with self.codec.look(self.dump_dir) as unit:
            return self._queue(unit.everything())

    def apply(
        self, raw: object, queue: Sequence[WindowItem], env: Mapping[str, str], *, stdin_tty: bool, display: bool,
    ) -> dict[str, Any]:
        verdicts = validate_verdicts(raw, queue, env, stdin_tty=stdin_tty, display=display)
        wanted = {verdict.row_key for verdict in verdicts}
        if not wanted:
            return {"recorded": 0, "rejected": 0}
        shown = {item.row_key: item for item in queue if item.row_key in wanted}
        with self.codec.locked(self.dump_dir):
            with self.codec.look(self.dump_dir) as unit:
                current = {item.row_key: item for item in self._queue(unit.everything(), wanted)}
            if current != shown:
                raise ValueError("검토 중에 항목이나 근거가 바뀌었습니다. 창을 다시 열어 주세요.")
            return apply_batch_reviews(
                self.codec, self.clock, self.dump_dir, self.pack, self.check_rows,
                [BatchDecision(v.row_key, v.verdict, v.reason, expected_sha256=v.row_sha256) for v in verdicts],
                by_person=True,
            )
