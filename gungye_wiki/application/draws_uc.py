"""Store which code draws which stored screen, as somebody stated it in the code or as stored facts of both agree.

The rows of this step have origin `extract`, and it changes or deletes no others: what a person or a model
wrote about the same pair stays as it is.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.keep_anchors import keep_stored_anchors
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.map_kb_uc import Pinned, plan_map
from gungye_wiki.application.screen_gaps_uc import proof_in_code, proof_of_screen, settled_answers
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.drawn_screens import DRAWS, Statement, pairs, stored_views
from gungye_wiki.domain.model import TOOL_CHECKED, Anchor, Change, DriftStatus, Locator, Rows, Source, canonical_json
from gungye_wiki.domain.node_id import evidence_by_key, source_of
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.screen_facts import Candidate, ScreenFacts, drawn_pairs, screen_facts
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS
from gungye_wiki.ports.route_map import SourceTree

_NOT_CURRENT = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)


class ReadsStatements(Protocol):
    def language(self, rel_path: str) -> str | None: ...

    def stated(self, source: str, files: dict[str, str]) -> tuple[list[Statement], dict[str, str]]: ...


@dataclass(frozen=True)
class DrawsOutcome:
    ok: bool = True
    errors: tuple[str, ...] = ()
    failed: Mapping[str, str] = field(default_factory=dict)  # source -> why it was not read
    unread: tuple[tuple[str, str], ...] = ()  # file with statements, and why it could not be read
    statements: int = 0
    pairs: int = 0
    by_hand: int = 0  # of the pairs: written by a person or a model, and left alone
    left: tuple[tuple[Statement, str], ...] = ()  # statements without a pair, and why
    deleted: tuple[str, ...] = ()
    lowered: tuple[str, ...] = ()
    refused: tuple[Refusal, ...] = ()
    facts: ScreenFacts = field(default_factory=ScreenFacts)  # what the stored facts say of the screens nobody stated

    @property
    def silent(self) -> bool:
        facts = self.facts.joined or self.facts.open
        return self.ok and not (self.statements or self.failed or self.unread or self.deleted or self.lowered or facts)


class _Writer:
    def __init__(self, rows: Rows, sources: Mapping[str, tuple[Source, str]], adapter: EvidenceAdapter) -> None:
        self.rows, self.sources, self.adapter = rows, sources, adapter
        self.evidence = evidence_by_key(rows)
        self.nodes, self.edges = rows.by_key("node"), rows.by_key("edge")
        self.changes: list[Change] = []

    def _code(self, source: str, path: str, line: int, line_end: int, symbol: str = "") -> dict[str, Any]:
        src, commit = self.sources[source]
        data = {"path": path, "line": line, "line_end": line_end, **({"symbol": symbol} if symbol else {})}
        anchor = self.adapter.anchor(src, Locator(kind="code", data={**data, "commit": commit}))
        return {"kind": src.kind, "source": source, "locator_json": canonical_json(data), "anchor_json": anchor.to_json()}

    def _put(self, table: str, row: dict[str, Any], proof: list[dict[str, Any]]) -> None:
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED}
        key = row_key_for_row(table, row)
        for old in self.evidence.get(key, [])[len(proof):]:
            self.changes.append(Change("delete", "evidence", old))
        self.changes.append(Change("upsert", table, row))
        self.changes += [Change("upsert", "evidence", {"row_key": key, "seq": n, **item}) for n, item in enumerate(proof, 1)]

    def component(self, at: CodePlace) -> None:
        """The map stores definitions; one is added only when it is missing."""
        if (at.node_id,) not in self.nodes:
            row = {
                "id": at.node_id, "type": at.kind, "label": at.qualname, "summary": f"{at.kind} {at.qualname} in {at.path}",
                "attrs_json": canonical_json({"path": at.path, "symbol": at.qualname}),
            }
            self._put("node", row, [self._code(at.source, at.path, at.line, at.line_end, at.qualname)])

    def _still_holds(self, key: str, proof: list[dict[str, Any]]) -> bool:
        """The stored proof is current and says all of `proof`, though perhaps in other lines."""
        def said(items: list[dict[str, Any]]) -> list[tuple[str, Any]]:
            return sorted((str(i["source"]), json.loads(i["anchor_json"]).get("sha256", "")) for i in items)

        stored = self.evidence.get(key, [])
        return said(stored) == said(proof) and all(
            self.adapter.is_current(
                self.sources[str(item["source"])][0], Locator(kind="code", data=json.loads(item["locator_json"])),
                Anchor(kind="code", data=json.loads(item["anchor_json"])),
            ).status not in _NOT_CURRENT
            for item in stored if item["source"] in self.sources
        )

    def pair(self, component: str, view: str, statements: list[Statement]) -> None:
        places = dict.fromkeys((s.source, s.path, s.line, s.line_end) for s in statements)
        self._relate(component, view, [*(self._code(*place) for place in places), proof_of_screen(self.evidence, view)])

    def agreed(self, view: str, found: Candidate) -> None:
        """A pair whose facts agree, with the stored proof of each fact."""
        self._relate(found.code, view, [*proof_in_code(self.evidence, found), proof_of_screen(self.evidence, view)])

    def _relate(self, component: str, view: str, proof: list[dict[str, Any]]) -> None:
        row = {"src": component, "rel": DRAWS, "dst": view}
        stored = self.edges.get((component, DRAWS, view))
        if stored is None or stored["confidence"] != "confirmed" or not self._still_holds(row_key_for_row("edge", row), proof):
            self._put("edge", row, proof)

    def take_away(self, stated: set[tuple[str, str]], unread: set[tuple[str, str]]) -> tuple[list[str], list[str]]:
        """Own relations that nobody states any more: (deleted, kept as unconfirmed because of a review)."""
        reviewed = {str(r["row_key"]) for r in self.rows.table("review")}
        deleted, lowered = [], []
        for row in self.rows.table("edge"):
            if row["rel"] != DRAWS or row["origin"] != "extract" or (row["src"], row["dst"]) in stated:
                continue
            key = row_key_for_row("edge", row)
            places = [
                (str(item["source"]), str(at["path"])) for item in self.evidence.get(key, [])
                if "path" in (at := json.loads(item["locator_json"]))
            ]
            if not places or any(p[0] not in self.sources or p in unread for p in places):
                continue  # not every place was looked at this time
            if key not in reviewed:
                self.changes.append(Change("delete", "edge", row))
                self.changes += [Change("delete", "evidence", item) for item in self.evidence[key]]
                deleted.append(key)
            elif row["confidence"] != "heuristic":
                self.changes.append(Change("upsert", "edge", {**row, "confidence": "heuristic"}))
                lowered.append(key)
        return deleted, lowered


@locks_dumps
def draw_screens(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    tree_at: Callable[[Pinned], SourceTree],
    reader: ReadsStatements,
    *,
    kb_dir: str,
    dump_dir: str,
    only: Sequence[str] = (),
    leave: Mapping[str, str] | None = None,
    dry_run: bool = False,
) -> DrawsOutcome:
    """Nothing is read in a KB that holds no design, or whose packs cannot say `draws`."""
    if DRAWS not in pack.rels:
        return DrawsOutcome()
    with codec.look(dump_dir) as look:
        rows, mark = look.everything(), look.mark()
    views = stored_views(rows, pack)
    if not (views or any(e["rel"] == DRAWS and e["origin"] == "extract" for e in rows.table("edge"))):
        return DrawsOutcome()
    try:
        plan = plan_map(rows, pack, vcs, fs, kb_dir, only, leave)
    except ValueError as error:
        return DrawsOutcome(False, (str(error),))
    tree, statements = tree_at(plan.sources), []
    unread: dict[tuple[str, str], str] = {}
    for name in plan.sources:
        loaded = tree.load(name, "", (reader,))
        made, not_read = reader.stated(name, loaded.files)
        statements += made
        unread |= {(name, path): why for path, why in not_read.items()}
        unread |= {(name, u.file): "" for u in loaded.unread}
    stated, left = pairs(statements, views)
    by_hand = {
        (str(e["src"]), str(e["dst"])) for e in rows.table("edge") if e["rel"] == DRAWS and e["origin"] != "extract"
    }
    facts = screen_facts(rows, [*stated, *drawn_pairs(rows, by_tool=False)])
    writer = _Writer(rows, plan.sources, adapter)
    try:
        for (component, view), said in stated.items():
            place = said[0].component  # there in every statement that has a pair
            if place is not None and (component, view) not in by_hand:
                writer.component(place)
                writer.pair(component, view, said)
        for view, agreed in facts.joined.items():
            if source_of(agreed.code) in plan.sources:
                writer.agreed(view, agreed)
    except (RuntimeError, OSError) as error:
        return DrawsOutcome(False, (str(error),), plan.failed)
    deleted, lowered = writer.take_away(set(stated) | {(c.code, view) for view, c in facts.joined.items()}, set(unread))
    writer.changes += settled_answers(rows, facts)
    refused: tuple[Refusal, ...] = ()
    if writer.changes:
        updated, result = apply_gateway_changes(rows, writer.changes, pack, check_rows, by_tool=True)
        if not result.ok:
            return DrawsOutcome(False, (result.error,), plan.failed)
        updated = keep_stored_anchors(rows, updated, {name: src for name, (src, _) in plan.sources.items()}, vcs)
        if not dry_run:
            with codec.change(dump_dir) as unit:
                unit.become(updated, of=mark)
                refused = unit.keep()
    return DrawsOutcome(
        True, (), plan.failed, tuple((f"{s}:{path}", why) for (s, path), why in sorted(unread.items()) if why),
        len(statements), len(stated), len(by_hand & set(stated)), tuple(left), tuple(deleted), tuple(lowered), refused, facts)
