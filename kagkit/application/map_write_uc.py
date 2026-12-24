"""Write a drawn map into the KB: routes, links, gaps and the index of every source that was read."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.application.gateway import apply_gateway_changes, open_again
from kagkit.application.index_uc import INDEX, index_row
from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.locking import locks_dumps
from kagkit.application.migrate_uc import new_table
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.code_facts import USES_COMPONENT
from kagkit.domain.code_map import (
    CodeMap, CodePlace, MapCall, MapGap, MapLink, MapRoute, MapScreen, MapUse, OpenCall, SourceIndex,
)
from kagkit.domain.definition_text import MOST_ALIKE, comment_behind, plain_summary, with_comment
from kagkit.domain.grouping import holds_nothing, stored_rows
from kagkit.domain.model import TOOL_CHECKED, Anchor, Change, DriftStatus, DumpState, Locator, Rows, Source, canonical_json
from kagkit.domain.node_id import NODE_REFERENCES, evidence_by_key, gap_id, new_id, source_of
from kagkit.domain.pack_schema import Pack
from kagkit.domain.qualified_name import without_types
from kagkit.domain.redaction import Refusal, find_values
from kagkit.domain.renamed import find_renames, take_along
from kagkit.domain.row_hash import compute_row_sha256, confirmed_problems, format_row_key, parse_row_key, row_key_for_row
from kagkit.domain.screen_titles import TITLES, titles_of, with_titles
from kagkit.domain.signatures import signed, stores, with_signatures
from kagkit.domain.writer_rules import CONTRADICTED, FILLED, GAP, NONE, OPEN, VOID, attrs_of
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS

# Rows of these kinds with origin `extract` belong to the map: what is not drawn again goes away.
_MAP_RELS = frozenset({"requests", "routes", "publishes", "consumes", "runs_at"})
_ALWAYS_DRAWN = frozenset({"requests", "routes"})  # a pack without them cannot hold a map
_THINGS = frozenset({"route", "queue", "schedule"})  # drawn only by the map
_CALL_RELS = frozenset({"calls", "overrides", USES_COMPONENT})
_MAP_TYPES = frozenset({*_THINGS, GAP})
_OTHER_GAPS = frozenset({"ddl", "table", "db"})  # gap kinds that another command draws and settles
_NOT_CURRENT = (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED)


CODE_GONE = "its code was deleted or changed"
READ_ANEW = "its code still stands; AnchorWiki reads code in another way now"
OTHER_CODE = "its code still stands; other code it depends on was deleted or changed"
EITHER = "its code still stands; other code changed, and AnchorWiki reads code in another way now"
SETTINGS = "its code still stands; the settings of the map changed"


@dataclass(frozen=True)
class Vanishing:
    """A stored item that the next run takes away, or keeps only because it was reviewed."""

    row_key: str
    kind: str  # type of a node, name of a relation
    name: str
    file: str
    reason: str
    reviewed: bool = False
    stays: bool = False  # as `heuristic`
    goes_with: str = ""  # the vanishing node this relation hangs on


@dataclass(frozen=True)
class MapOutcome:
    ok: bool
    errors: tuple[str, ...] = ()
    routes: int = 0
    links: int = 0  # `requests` relations; several calls of one function to one route are one
    gaps: int = 0  # open gaps after the write
    calls: int = 0  # `calls` relations
    overrides: int = 0
    deleted: tuple[str, ...] = ()  # row keys the tools no longer find
    lowered: tuple[str, ...] = ()  # kept because reviewed or used by other rows, now `heuristic`
    contradicted: tuple[str, ...] = ()  # hand-written relations the tools now disagree with
    renamed: Mapping[str, str] = field(default_factory=dict)  # id of a definition -> the longer name it now has
    without_comment: tuple[str, ...] = ()  # reviewed as they stand: the comment in the code is not added to them
    reworded: tuple[str, ...] = ()  # reviewed with a comment that says something else by now: they need a new review
    refused: tuple[Refusal, ...] = ()
    unclear: tuple[str, ...] = ()  # sentences: names that several definitions have, and functions that were not linked
    again: Mapping[str, str] = field(default_factory=dict)  # old id -> new one of a renamed function that had a review
    schedules_left_out: int = 0  # the pack has no place for them
    components_left_out: int = 0  # places that use a component, for which the pack has no relation
    open_calls: Mapping[str, OpenCall] = field(default_factory=dict)  # gap id -> uncertain call, not stored
    vanishing: tuple[Vanishing, ...] = ()  # only of a dry run; reviewed items first, then nodes, then relations


def holds_schedules(pack: Pack) -> bool:
    """A pack that people keep themselves may not have this kind; the rest of the map does not need it."""
    kinds = [k for k in pack.evidence_kinds.values() if k.adapter == "code" and k.node_types]
    return "schedule" in pack.node_types and "runs_at" in pack.rels and all({"*", "schedule"} & set(k.node_types) for k in kinds)


def holds_components(pack: Pack) -> bool:
    """The same for the relation between a part of the code and a component that it shows."""
    rel = pack.rels.get(USES_COMPONENT)
    return rel is not None and rel.allows("function", "function") and "component-unresolved" in pack.gap_reasons


class _MapError(ValueError):
    pass


@dataclass
class _Drawn:
    """The rows a map wants, by row key."""

    rows: dict[str, tuple[str, dict[str, Any], list[dict[str, Any]]]] = field(default_factory=dict)
    said: dict[str, set[tuple[str, str]]] = field(default_factory=dict)  # row key of a request -> (file, text)
    refused: list[Refusal] = field(default_factory=list)  # texts that look like a key: only they are left out
    # (start, relation, called name, hash of the statement) -> what the tools joined it to
    calls: dict[tuple[str, str, str, str], set[str]] = field(default_factory=dict)


def _signatures(found: CodeMap) -> dict[str, str]:
    """Id of a definition -> its signature, of those whose signature was read."""
    return {p.node_id: p.signature for places in (*found.defined.values(), *found.declared.values()) for p in places if p.signature}


def _comments(found: CodeMap) -> dict[str, str]:
    """Id of a definition -> its comment, unless many definitions of the source have the same one."""
    alike = Counter((p.source, p.comment) for places in found.defined.values() for p in places)
    return {
        p.node_id: p.comment for places in found.defined.values() for p in places
        if p.comment and alike[p.source, p.comment] <= MOST_ALIKE
    }


class _Drawer:
    def __init__(self, sources: dict[str, Source], commits: dict[str, str], adapter: EvidenceAdapter, pack: Pack,
                 comments: Mapping[str, str]) -> None:
        self.sources, self.commits, self.adapter, self.pack = sources, commits, adapter, pack
        self.comments = comments  # id of a definition -> what the comment above it says
        self.drawn = _Drawn()

    def _evidence(self, source: str, path: str, line: int, line_end: int, symbol: str) -> dict[str, Any]:
        if source not in self.commits:
            raise _MapError(f"source {source!r} is used by the map but was not indexed")
        data: dict[str, Any] = {"path": path, "line": line, "line_end": line_end}
        if symbol:
            data["symbol"] = symbol
        src = self.sources[source]
        anchor = self.adapter.anchor(src, Locator(kind="code", data={**data, "commit": self.commits[source]}))
        return {
            "kind": src.kind,
            "source": source,
            "locator_json": canonical_json(data),
            "anchor_json": anchor.to_json(),
        }

    def _put(self, table: str, row: dict[str, Any], evidence: list[dict[str, Any]], exact: bool) -> str:
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED if exact else "heuristic"}
        key = row_key_for_row(table, row)
        # The first statement is the evidence; an exact one replaces one that is not.
        if key not in self.drawn.rows or (exact and self.drawn.rows[key][1]["confidence"] != TOOL_CHECKED):
            self.drawn.rows[key] = (table, row, evidence)
        return key

    def _node(self, node_id: str, kind: str, label: str, summary: str, attrs: dict[str, Any], ev: dict[str, Any], exact: bool,
              more: list[dict[str, Any]] | None = None) -> str:
        row = {"id": node_id, "type": kind, "label": label, "summary": summary, "attrs_json": canonical_json(attrs)}
        self._put("node", row, [ev, *(more or [])], exact)
        return node_id

    def place(self, at: CodePlace, exact: bool) -> str:
        kind = at.kind if at.qualname else "module"
        evidence = self._evidence(at.source, at.path, at.line, at.line_end, at.qualname)
        attrs = {"path": at.path, **({"symbol": at.qualname} if at.qualname else {})}
        label = at.qualname or at.path.rsplit("/", 1)[-1]
        if at.qualname:
            summary = with_comment(plain_summary(kind, at.qualname, at.path), self.comments.get(at.node_id, ""))
        else:
            summary = f"Module {at.path}"
        return self._node(new_id(kind, at.source, at.path, at.qualname), kind, label, summary, attrs, evidence, exact)

    def _harmless(self, texts: Sequence[str], source: str, path: str, item: str) -> list[str]:
        kept = []
        for words in texts:
            if hits := find_values(words):
                self.drawn.refused.append(Refusal("evidence" if item.startswith("edge:") else "node", item, source, path, hits[0].kind))
            else:
                kept.append(words)
        return kept

    def screen(self, screen: MapScreen) -> None:
        """The row of a file with its titles. First of all, so that its evidence is the line of a title."""
        if TITLES not in self.pack.node_types["module"].fields:
            return
        node_id = new_id("module", screen.source, screen.path, "")
        titles = self._harmless(screen.titles, screen.source, screen.path, node_id)
        if titles:
            self.place(CodePlace(screen.source, screen.path, "", screen.line, screen.line_end), True)
            table, row, evidence = self.drawn.rows[f"node:{node_id}"]
            self.drawn.rows[f"node:{node_id}"] = (table, with_titles(row, titles), evidence)

    def route(self, route: MapRoute) -> None:
        name = f"{route.method} {route.template}"
        evidence = self._evidence(route.source, route.path, route.line, route.line_end, "")
        node_id = new_id("route", route.source, name)
        if f"node:{node_id}" in self.drawn.rows:
            raise _MapError(f"route {name!r} of {route.source!r} is drawn twice; report it as a gap instead")
        attrs = {"method": route.method, "path": route.template}
        summary = f"{name} in {route.path}" + (f" ({route.environment})" if route.environment else "")
        settings = [self._evidence(route.source, file, line, line, "") for file, line in route.settings]
        self._node(node_id, "route", name, summary, attrs, evidence, route.exact, settings)
        if route.handler is not None:
            edge = {"src": node_id, "rel": "routes", "dst": self.place(route.handler, route.exact)}
            self._put("edge", edge, [evidence], route.exact)
            self.drawn.calls.setdefault((node_id, "routes", "", _text_hash(evidence)), set()).add(edge["dst"])

    def link(self, link: MapLink) -> None:
        dst = new_id("route", link.server, f"{link.method} {link.template}")
        if f"node:{dst}" not in self.drawn.rows:
            raise _MapError(f"link to {dst!r}, which is not among the routes of this map")
        call = self._evidence(link.caller.source, link.caller.path, link.line, link.line_end, link.caller.qualname)
        src = self.place(link.caller, True)  # the function is there, however sure the link is
        key = self._put(
            "edge", {"src": src, "rel": "requests", "dst": dst}, [call, self.drawn.rows[f"node:{dst}"][2][0]], link.exact
        )
        said = self.drawn.said.setdefault(key, set())
        said.update((path, words) for path, words in link.said if self._harmless([words], link.caller.source, path, key))
        if said:
            proof = self.drawn.rows[key][2][0]
            told = [{"path": path, "text": words} for path, words in sorted(said)]
            proof["locator_json"] = canonical_json({**json.loads(proof["locator_json"]), "said": told})
        if link.exact:
            self.drawn.calls.setdefault((src, "requests", "", _text_hash(call)), set()).add(dst)

    def use(self, use: MapUse) -> None:
        evidence = self._evidence(use.src.source, use.src.path, use.line, use.line_end, use.src.qualname)
        node_id = new_id(use.type, use.owner, use.name)
        self._node(node_id, use.type, use.name, f"{use.type} {use.name}", dict(use.attrs), evidence, True)
        self._put("edge", {"src": self.place(use.src, True), "rel": use.rel, "dst": node_id}, [evidence], True)

    def call(self, call: MapCall) -> None:
        evidence = self._evidence(call.src.source, call.src.path, call.line, call.line_end, call.src.qualname)
        edge = {"src": self.place(call.src, True), "rel": call.rel, "dst": self.place(call.dst, True)}
        self._put("edge", edge, [evidence], True)
        self.drawn.calls.setdefault((edge["src"], call.rel, call.name, _text_hash(evidence)), set()).add(edge["dst"])

    def call_statement(self, call: OpenCall) -> tuple[str, dict[str, Any]]:
        """(gap id, evidence). The id has the text of the statement: a function may call one name twice."""
        evidence = self._evidence(call.at.source, call.at.path, call.line, call.line_end, call.at.qualname)
        key = {"raw": call.name, "text": _text_hash(evidence)}
        return gap_id(call.at.source, call.at.path, call.at.qualname, "call", key), evidence

    def call_gap(self, call: OpenCall, node_id: str, evidence: dict[str, Any]) -> None:
        gap = MapGap(
            call.at, call.line, call.line_end, "call", "call-ambiguous", "calls", raw=call.name, waits=call.waits, tool=call.tool
        )
        self.gap(gap, node_id, evidence)

    def _gap_place(self, gap: MapGap) -> tuple[str, dict[str, Any]]:
        """(id, evidence); the id names what is missing, never the line."""
        path, name = ("", "") if gap.per_source else (gap.at.path, gap.at.qualname)
        key = gap.key.to_dict()
        if gap.raw and not gap.key.path:
            key["raw"] = gap.raw
        evidence = self._evidence(gap.at.source, gap.at.path, gap.line, gap.line_end, gap.at.qualname)
        return gap_id(gap.at.source, path, name, gap.kind, key), evidence

    def draw_gaps(self, gaps: tuple[MapGap, ...]) -> None:
        placed = [(gap, *self._gap_place(gap)) for gap in gaps]
        statements: dict[str, set[str]] = {}
        for gap, node_id, evidence in placed:
            if not gap.per_source:
                statements.setdefault(node_id, set()).add(_text_hash(evidence))
        for gap, node_id, evidence in placed:
            # Different statements that miss the same thing: numbering them would hand a filled
            # gap to its neighbour as soon as one of them goes away.
            several = len(statements.get(node_id, ())) > 1
            self.gap(gap, f"{node_id}~{_text_hash(evidence)[:8]}" if several else node_id, evidence)

    def gap(self, gap: MapGap, node_id: str, evidence: dict[str, Any]) -> None:
        if gap.reason not in self.pack.gap_reasons:
            raise _MapError(f"unknown gap reason {gap.reason!r}; the pack has {sorted(self.pack.gap_reasons)}")
        if gap.rel not in self.pack.rels and gap.rel not in self.pack.node_types:
            raise _MapError(f"gap asks for unknown relation {gap.rel!r}")
        earlier = self.drawn.rows.get(f"node:{node_id}")  # the same statement again
        attrs: dict[str, Any] = {
            "kind": gap.kind,
            "reason": gap.reason,
            "rel": gap.rel,
            "waits": gap.waits,
            "tool": gap.tool,
            "state": OPEN,
            **{k: v for k, v in gap.key.to_dict().items() if v},
        }
        if gap.route:
            attrs["from"] = new_id("route", gap.at.source, gap.route)
            if f"node:{attrs['from']}" not in self.drawn.rows:
                raise _MapError(f"gap starts at {attrs['from']!r}, which is not among the routes of this map")
        elif gap.rel in self.pack.rels:
            attrs["from"] = self.place(gap.at, True)
        if gap.raw:
            attrs["raw"] = gap.raw
        if gap.candidates:
            attrs["candidates"] = canonical_json(sorted(gap.candidates))
        if earlier is not None:
            del self.drawn.rows[f"node:{node_id}"]
            attrs = {**attrs_of(earlier[1]), "waits": attrs_of(earlier[1])["waits"] + gap.waits}
        what = " ".join(v for v in (gap.key.method, gap.key.path or gap.raw or gap.key.base) if v)
        label = f"{gap.reason} {what}".strip()
        self._node(node_id, GAP, label, "", attrs, earlier[2][0] if earlier else evidence, True)


def _text_hash(evidence: dict[str, Any]) -> str:
    return str(json.loads(evidence["anchor_json"]).get("sha256", ""))


class _Merge:
    """Compare what is drawn with what is stored and collect the changes."""

    def __init__(
        self, rows: Rows, drawn: _Drawn, sources: dict[str, Source], indexes: tuple[SourceIndex, ...], adapter: EvidenceAdapter,
        choices: Mapping[str, set[str]], pack: Pack, defined: Mapping[tuple[str, str], tuple[CodePlace, ...]],
    ) -> None:
        self.pack = pack
        self.defined = defined  # the files whose definitions, and so their comments, were read this time
        self.said = {p.node_id: p.comment for places in defined.values() for p in places}
        self.choices = choices  # gap id of an uncertain call -> its candidates
        self.unread = {i.source: i.unread for i in indexes}
        self.called = {i.source: i.called for i in indexes}
        indexed = set(self.unread)
        self.rows, self.drawn, self.sources, self.indexed, self.adapter = rows, drawn, sources, indexed, adapter
        self.evidence = evidence_by_key(rows)
        self.reviewed = {str(r["row_key"]) for r in rows.table("review")}
        self.unbacked = confirmed_problems(rows)
        self.stored = {row_key_for_row(t, r): (t, r) for t in ("node", "edge") for r in rows.table(t)}
        self.changes: list[Change] = []
        self.deleted: list[str] = []
        self.lowered: list[str] = []
        self.contradicted: list[str] = []
        self.without_comment: list[str] = []
        self.reworded: list[str] = []
        self.judged: dict[str, set[str]] = {}
        for review in rows.table("review"):
            self.judged.setdefault(str(review["row_key"]), set()).add(str(review["row_sha256"]))

    def _current(self, key: str) -> bool:
        for item in self.evidence.get(key, []):
            src = self.sources.get(str(item["source"]))
            if src is None or src.name not in self.indexed:
                continue
            locator = Locator(kind="code", data=json.loads(item["locator_json"]))
            anchor = Anchor(kind="code", data=json.loads(item["anchor_json"]))
            if self.adapter.is_current(src, locator, anchor).status in _NOT_CURRENT:
                return False
        return True

    def _keeps(self, key: str) -> bool:
        """A stored row the map leaves alone although a tool found the same thing."""
        table, row = self.stored[key]
        if row["confidence"] == "confirmed":
            return key not in self.unbacked and self._current(key)
        # Definitions that extraction or a person wrote; the map only adds the missing ones.
        return table == "node" and row["type"] not in _MAP_TYPES and row["confidence"] != TOOL_CHECKED

    def _write(self, key: str, table: str, row: dict[str, Any], evidence: list[dict[str, Any]]) -> None:
        wanted = [{"row_key": key, "seq": seq, **item} for seq, item in enumerate(evidence, 1)]
        for old in self.evidence.get(key, [])[len(wanted):]:
            self.changes.append(Change("delete", "evidence", old))
        self.changes.append(Change("upsert", table, row))
        self.changes += [Change("upsert", "evidence", item) for item in wanted]

    def _lower(self, key: str) -> None:
        table, row = self.stored[key]
        if row["confidence"] != "heuristic":
            self.changes.append(Change("upsert", table, {**row, "confidence": "heuristic"}))
            self.lowered.append(key)

    def _judged_as_it_stands(self, key: str) -> bool:
        return compute_row_sha256(*self.stored[key], self.evidence.get(key, [])) in self.judged.get(key, ())

    def _summary(self, key: str, row: dict[str, Any]) -> str:
        """The summary that a definition gets: a review of the row holds for its words, so they change only with the code."""
        old, attrs = self.stored[key][1], attrs_of(row)
        plain = plain_summary(row["type"], attrs["symbol"], attrs["path"])
        was, now = comment_behind(plain, str(old["summary"] or "")), comment_behind(plain, row["summary"])
        if was is None or was == now:
            return row["summary"]
        if (source_of(str(old["id"])), attrs["path"]) not in self.defined:
            return str(old["summary"])
        if self._judged_as_it_stands(key) and self._current(key):
            if was and was == self.said.get(str(old["id"])):
                return str(old["summary"])  # many have the same comment by now; these words were reviewed
            if not was:
                self.without_comment.append(key)
                return plain
            self.reworded.append(key)
        return row["summary"]

    def _by_others(self, key: str) -> bool:
        """A definition with a summary in the words of a person or an AI."""
        table, old = self.stored[key]
        if table != "node" or old["origin"] == "extract" or not old["summary"]:
            return False
        attrs = attrs_of(old)
        if not {"symbol", "path"} <= attrs.keys():
            return False
        return comment_behind(plain_summary(old["type"], attrs["symbol"], attrs["path"]), str(old["summary"])) is None

    def draw(self) -> set[str]:
        """Write everything drawn except gaps; return the keys of hand rows a tool now writes."""
        taken: set[str] = set()
        for key, (table, row, evidence) in self.drawn.rows.items():
            if row.get("type") == GAP:
                continue
            if key in self.stored:
                if table == "node" and "symbol" in attrs_of(row):
                    row = {**row, "summary": self._summary(key, row)}
                if key not in self.reworded and self._keeps(key):
                    continue
                if self._by_others(key):  # their words stay, and need a review again
                    self._write(key, table, {**self.stored[key][1], "confidence": "heuristic"}, evidence)
                    self.lowered.append(key)
                    continue
            if key in self.stored and self.stored[key][1]["origin"] != "extract":
                taken.add(key)
            self._write(key, table, row, evidence)
        return taken

    def title(self) -> None:
        """Files that extraction wrote keep their row; only the titles in it are those of this reading."""
        if TITLES not in self.pack.node_types["module"].fields:
            return
        for key, (_, row) in self.stored.items():
            if row.get("type") != "module" or row["origin"] != "extract" or row["confidence"] in ("confirmed", TOOL_CHECKED):
                continue
            if key in self.reviewed or not self._in_scope(key):
                continue
            drawn = self.drawn.rows.get(key)
            if (told := with_titles(row, titles_of(drawn[1]) if drawn else ())) != row:
                self.changes.append(Change("upsert", "node", told))

    def _in_scope(self, key: str) -> bool:
        """Every file the row rests on was read this time, or is known to be gone."""
        items = self.evidence.get(key, [])
        return bool(items) and all(
            e["source"] in self.indexed and json.loads(e["locator_json"]).get("path") not in self.unread[e["source"]]
            for e in items
        )

    def settle_gaps(self, taken: set[str]) -> set[str]:
        """Update reported gaps, then decide about the stored ones; return the ids to delete."""
        gone: set[str] = set()
        for key, (table, row, evidence) in self.drawn.rows.items():
            if row.get("type") != GAP:
                continue
            old = attrs_of(self.stored[key][1]) if key in self.stored else {}
            if old.get("state") == NONE and self.choices.get(row["id"], set()) <= set(json.loads(old["candidates"])):
                continue  # nothing new to choose from: the answer stands as it was written
            if old.get("state") == OPEN and (told := old.get("candidates")) and set(json.loads(told)) == self.choices.get(row["id"]):
                row = {**row, "attrs_json": canonical_json({**attrs_of(row), "candidates": told})}  # refuted as "none of these"
            by = old.get("filled_by", "")
            if by in self.stored and by not in taken:
                state = {"state": FILLED, "filled_by": by}
                if old["state"] == OPEN:  # refuted by review, or its target went away earlier
                    state["state"] = OPEN
                elif attrs_of(row)["kind"] == "call" and self.stored[by][1]["dst"] not in self.choices.get(row["id"], ()):
                    state["state"] = OPEN
                    self._lower(by)
                row = {**row, "attrs_json": canonical_json({**attrs_of(row), **state})}
            self._write(key, table, row, evidence)
        for key, (table, row) in self.stored.items():
            if row.get("type") != GAP or key in self.drawn.rows or not self._in_scope(key):
                continue
            attrs = attrs_of(row)
            if attrs["kind"] in _OTHER_GAPS:
                continue
            if attrs["rel"] in _CALL_RELS and self.called[self.evidence[key][0]["source"]] is None:
                continue
            by = attrs.get("filled_by", "")
            if by not in self.stored or by in taken:
                if key not in self.reviewed:
                    gone.add(key)
                elif attrs["state"] != VOID:  # its reviews need the row
                    closed = open_again(row)
                    closed["attrs_json"] = canonical_json({**attrs_of(closed), "state": VOID})
                    self.changes.append(Change("upsert", "node", closed))
                continue
            filler_table, filler = self.stored[by]
            if filler_table != "edge":
                continue  # a binding stays in force; its gap is the proof of why it was written
            name = str(attrs.get("raw", "")) if attrs["kind"] == "call" else ""
            statement = _text_hash(self.evidence[key][0])
            joined = self.drawn.calls.get((str(attrs.get("from")), attrs["rel"], name, statement), set())
            if attrs["state"] == OPEN:
                state_now = VOID  # its relation was given up earlier: nothing to agree or disagree with
            elif filler["dst"] in joined:
                state_now = FILLED
            elif joined:
                state_now = CONTRADICTED
                self._lower(by)
                self.contradicted.append(by)
            else:
                state_now = CONTRADICTED if attrs["state"] == CONTRADICTED else VOID
            if state_now != attrs["state"]:
                changed = canonical_json({**attrs, "state": state_now})
                self.changes.append(Change("upsert", "node", {**row, "attrs_json": changed}))
        return gone

    def _call_in_scope(self, key: str) -> bool:
        """The calls of this file were read this time. Other tools may write calls of other files."""
        files = self.called[self.evidence[key][0]["source"]]
        path = json.loads(self.evidence[key][0]["locator_json"]).get("path")
        return files is not None and (path in files or self.stored[key][1]["confidence"] == TOOL_CHECKED)

    def _calls_kept(self, key: str) -> bool:
        return all(self.called[e["source"]] is None for e in self.evidence[key])

    def vanishing(self, still_there: str) -> tuple[Vanishing, ...]:
        """`still_there`: the reason for what vanishes although its own lines stand."""
        lowered = {key for key in self.lowered if key in self.reviewed and key not in self.drawn.rows}
        gone = {self.stored[key][1]["id"] for key in self.deleted if self.stored[key][0] == "node"}
        items = []
        for key in (*self.deleted, *lowered):
            table, row = self.stored[key]
            cited = self.evidence.get(key, [])
            ends = [str(row[c]) for c in ("src", "dst")] if table == "edge" else []
            items.append(Vanishing(
                key, str(row["rel"] if ends else row["type"]), " -> ".join(ends) or str(row["label"]),
                str(json.loads(cited[0]["locator_json"]).get("path", "")) if cited else "",
                still_there if self._current(key) else CODE_GONE, key in self.reviewed, key in lowered,
                next((end for end in ends if end in gone), ""),
            ))
        return tuple(sorted(items, key=lambda v: (
            not v.reviewed, bool(v.goes_with), v.row_key.startswith("edge:"), v.kind == GAP, v.file, v.row_key,
        )))

    def _used_by_others(self) -> set[str]:
        """Definitions that relations and gaps of other tools rest on; those tools look after them."""
        used = {
            str(row[c]) for key, (t, row) in self.stored.items() for c in ("src", "dst")
            if t == "edge" and row["origin"] == "extract" and row["rel"] not in _MAP_RELS | _CALL_RELS
            and (key in self.reviewed or not holds_nothing(self.pack, t, row))
        }
        return used | {
            str(attrs.get("from")) for _, row in self.stored.values()
            if row.get("type") == GAP and (attrs := attrs_of(row))["kind"] in _OTHER_GAPS
        }

    def clear(self, gone: set[str]) -> None:
        """Delete tool rows that were not found again, unless a review or another row needs them."""
        old = {
            key
            for key, (table, row) in self.stored.items()
            if key not in self.drawn.rows
            and row["origin"] == "extract"
            and self._in_scope(key)
            and (
                row["rel"] in _MAP_RELS or (row["rel"] in _CALL_RELS and self._call_in_scope(key))
                if table == "edge"
                else row["type"] in _THINGS or (row["type"] in ("function", "class", "module") and row["confidence"] == TOOL_CHECKED)
            )
        }
        kept = {key for key in old if key in self.reviewed}
        used: set[str] = {str(attrs_of(r).get("from")) for k, (_, r) in self.stored.items() if r.get("type") == GAP and k not in gone}
        for table, columns in NODE_REFERENCES.items():
            for row in self.rows.table(table):
                key = row_key_for_row(table, row)
                if key not in old - kept and (key in self.reviewed or not holds_nothing(self.pack, table, row)):
                    used.update(str(row[c]) for c in columns)
        kept |= {key for key in old if self.stored[key][0] == "node" and self.stored[key][1]["id"] in used}
        others = self._used_by_others()
        for key in sorted(kept):
            # A definition that calls use which were not read this time was not looked for either.
            if self.stored[key][0] == "node" and self.stored[key][1]["id"] in others:
                continue
            if self.stored[key][0] == "edge" or self.stored[key][1]["type"] in _THINGS or not self._calls_kept(key):
                self._lower(key)
        for key in sorted((old - kept) | gone):
            table, row = self.stored[key]
            self.changes.append(Change("delete", table, row))
            self.changes += [Change("delete", "evidence", item) for item in self.evidence.get(key, [])]
            self.deleted.append(key)


def call_gap_changes(
    src: Source, commit: str, adapter: EvidenceAdapter, pack: Pack, node_id: str, call: OpenCall
) -> list[Change]:
    """The rows of one uncertain call: its gap, the caller and the candidates left in `call`."""
    drawer = _Drawer({src.name: src}, {src.name: commit}, adapter, pack, {})  # the next map adds what comments say
    drawer.call_gap(call, node_id, drawer.call_statement(call)[1])
    for target in call.candidates:
        drawer.place(target, True)
    changes = []
    said = {p.node_id: p.signature for p in (call.at, *call.candidates)} if stores(pack) else {}
    for key, (table, row, evidence) in drawer.drawn.rows.items():
        changes.append(Change("upsert", table, signed(row, said.get(str(row.get("id")), "")) if table == "node" else row))
        changes += [Change("upsert", "evidence", {"row_key": key, "seq": n, **e}) for n, e in enumerate(evidence, 1)]
    return changes


def stored_counts(rows: Rows) -> MapOutcome:
    """What a KB holds, with nothing written."""
    nodes, rels = rows.table("node"), Counter(e["rel"] for e in rows.table("edge"))
    return MapOutcome(
        ok=True,
        routes=sum(n["type"] == "route" for n in nodes),
        links=rels["requests"],
        gaps=sum(n["type"] == GAP and attrs_of(n)["state"] == OPEN for n in nodes),
        calls=rels["calls"],
        overrides=rels["overrides"],
    )


def _stands(adapter: EvidenceAdapter, sources: Mapping[str, Source], evidence: Mapping[str, Any]) -> int | None:
    """The line where the cited text is now; None when it no longer says the same."""
    src = sources.get(str(evidence["source"]))
    if src is None or evidence["kind"] != src.kind:
        return None
    locator = Locator(kind="code", data=json.loads(evidence["locator_json"]))
    drift = adapter.is_current(src, locator, Anchor(kind="code", data=json.loads(evidence["anchor_json"])))
    if drift.status in _NOT_CURRENT:
        return None
    line = (drift.new_locator or locator).data.get("line")
    return int(line) if line is not None else None


def _several(adapter: EvidenceAdapter, sources: Mapping[str, Source], evidence: Mapping[str, Any], name: str) -> bool:
    """Whether the cited file, as it was cited, defines more than one function of this name."""
    src = sources.get(str(evidence["source"]))
    if src is None or evidence["kind"] != src.kind:
        return False
    path = str(json.loads(evidence["locator_json"]).get("path", ""))
    commit = str(json.loads(evidence["anchor_json"]).get("commit", ""))
    read = adapter.definitions(src, commit, [path]).get(path) if path and commit else None
    return sum(len(lines) for (kind, qualname), lines in (read or {}).items()
               if kind == "function" and without_types(qualname) == name) > 1


def _lines(
    adapter: EvidenceAdapter, sources: Mapping[str, Source], source: str, locator: Mapping[str, Any], anchor: Mapping[str, Any]
) -> str | None:
    """The cited lines at the commit of the anchor; None when they cannot be read."""
    src = sources.get(source)
    if src is None or src.kind != "code" or not anchor.get("commit"):
        return None
    try:
        return adapter.read(src, Locator(kind="code", data=dict(locator)), Anchor(kind="code", data=dict(anchor)))
    except (RuntimeError, OSError, ValueError):
        return None


def _removed_nodes(state: DumpState) -> Iterator[tuple[str, list[dict[str, Any]]]]:
    """The id of every deleted node with its evidence, as far as its text is still there."""
    for key in state.deletions.keys() if state.deletions is not None else ():
        table, ids = parse_row_key(key)
        for entry in state.deletions.entries.get(key, ())[-1:] if table == "node" else ():
            yield ids[0], [e for e in entry.content.rows.get("evidence", ()) if e["row_key"] == key]


def write_renamed(
    fs: WorkspaceFS, codec: DumpCodec, kb_dir: str, dump_dir: str, rows: Rows, nodes: Mapping[str, str],
    moved: Mapping[str, Collection[str]],
) -> tuple[Refusal, ...]:
    """Writes the dumps. New ids are written down beside them: deletions and other knowledge bases follow those."""
    if not nodes:
        return codec.write(dump_dir, rows, moved=moved)
    path, after = new_table(fs, kb_dir, codec.fingerprint(dump_dir)[:8])
    outcomes = [{"table": "node", "key": [old], "outcome": "mapped", "to": format_row_key("node", (new,))}
                for old, new in sorted(nodes.items())]
    fs.write_json(path, {"after": after, "outcomes": outcomes, "held": {}})
    try:
        return codec.write(dump_dir, rows, moved=moved)
    except ValueError:
        fs.write_json(path, {"failed": True, "after": after, "outcomes": [], "held": {}})
        raise


@locks_dumps
def write_map(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    found: CodeMap,
    *,
    kb_dir: str,
    dump_dir: str,
    dry_run: bool = False,
) -> MapOutcome:
    """Store `found` in one write. Any error writes nothing; `dry_run` only reports what would change.

    Tool rows of the indexed sources that `found` no longer has are deleted. A source that is
    not in `found.indexes` was not read: its rows stay and it gets no new index.
    """
    state = codec.load(dump_dir)
    rows = state.rows
    if not found.indexes:
        return MapOutcome(ok=False, errors=("empty input: no source was indexed",))
    left_out = 0
    if not holds_schedules(pack):
        kept = tuple(u for u in found.uses if u.type != "schedule")
        left_out, found = len(found.uses) - len(kept), replace(found, uses=kept)
    parts_left_out = 0
    if not holds_components(pack):
        calls = tuple(c for c in found.calls if c.rel != USES_COMPONENT)
        gaps = tuple(g for g in found.gaps if g.rel != USES_COMPONENT)
        parts_left_out = len(found.calls) - len(calls) + sum(g.waits for g in found.gaps if g.rel == USES_COMPONENT)
        found = replace(found, calls=calls, gaps=gaps)
    types = {INDEX, "route", GAP, *(u.type for u in found.uses)}
    rels = {*_ALWAYS_DRAWN, *(x.rel for x in (*found.calls, *found.uses))}
    missing = sorted(types - set(pack.node_types)) + sorted(rels - set(pack.rels))
    if missing:
        return MapOutcome(ok=False, errors=(f"pack {pack.name!r} cannot hold a map; types.toml lacks {missing}",))
    sources = {str(raw["name"]): resolve_source(raw, kb_dir, fs) for raw in own_sources(rows.table("source"))}
    commits = {i.source: i.commit for i in found.indexes}
    if unknown := sorted(set(commits) - set(sources)):
        return MapOutcome(ok=False, errors=(f"unregistered source(s): {unknown}",))

    cited: dict[str, set[str]] = {}
    places = [p for c in found.calls for p in (c.src, c.dst)] + [link.caller for link in found.links] + [u.src for u in found.uses] + [c.at for c in found.open_calls] + [g.at for g in found.gaps]
    for source, path in [(p.source, p.path) for p in places] + [(r.source, r.path) for r in (*found.routes, *found.screens)]:
        cited.setdefault(source, set()).add(path)
    for source in commits:
        vcs.prefetch(sources[source], commits[source], sorted(cited.get(source, ())))
    drawer = _Drawer(sources, commits, adapter, pack, _comments(found))
    try:
        for screen in found.screens:
            drawer.screen(screen)
        for route in found.routes:
            drawer.route(route)
        for link in found.links:
            drawer.link(link)
        for use in found.uses:
            drawer.use(use)
        drawer.draw_gaps(found.gaps)
        # Last: a place that a route or a request already drew keeps the lines it had without the calls.
        for call in found.calls:
            drawer.call(call)
        statements = [(open_call, *drawer.call_statement(open_call)) for open_call in found.open_calls]
        renames = find_renames(
            rows, _removed_nodes(state), found.defined, drawer.drawn.rows,
            {node_id: (c.at, evidence) for c, node_id, evidence in statements}, lambda e: _stands(adapter, sources, e),
            lambda e, name: _several(adapter, sources, e, name),
            lambda e: _lines(adapter, sources, str(e["source"]), json.loads(e["locator_json"]), json.loads(e["anchor_json"])),
            lambda p: _lines(adapter, sources, p.source, {"path": p.path, "line": p.line, "line_end": p.line_end},
                             {"commit": commits.get(p.source)}))
        rows, moved = take_along(rows, renames) if renames.nodes or renames.edges else (rows, {})
        open_calls: dict[str, OpenCall] = {}
        stored = {str(n["id"]) for n in rows.table("node")}
        by_hand = {(e["src"], e["dst"]) for e in rows.table("edge") if e["rel"] == "calls" and e["origin"] != "extract"}
        for open_call, node_id, evidence in statements:
            if earlier := open_calls.get(node_id):
                open_call = replace(earlier, waits=earlier.waits + open_call.waits)
            open_calls[node_id] = open_call
            if node_id in stored:  # somebody filled it: the gap and what the relation names stay
                drawer.drawn.rows.pop(f"node:{node_id}", None)
                drawer.call_gap(open_call, node_id, evidence)
                for target in open_call.candidates:
                    if (open_call.at.node_id, target.node_id) in by_hand:
                        drawer.place(target, True)
        choices = {key: {p.node_id for p in c.candidates} for key, c in open_calls.items()}
        indexes = [
            index_row(rows, vcs, sources[i.source], i.commit, i.analyzers, i.coverage, i.methods, i.inputs, i.unaccounted)
            for i in found.indexes
        ]
    except (_MapError, RuntimeError, OSError) as exc:
        return MapOutcome(ok=False, errors=(str(exc),))

    merge = _Merge(rows, drawer.drawn, sources, found.indexes, adapter, choices, pack, found.defined)
    merge.clear(merge.settle_gaps(merge.draw()))
    merge.title()
    merge.changes += [Change("upsert", "node", row) for row in indexes]
    updated, result = apply_gateway_changes(rows, merge.changes, pack, by_tool=True)
    if not result.ok:
        return MapOutcome(ok=False, errors=(result.error,))
    after = {row_key_for_row(t, r) for t in ("node", "edge") for r in updated.table(t)}
    if set(merge.stored) - after - set(stored_rows(rows, pack)) != set(merge.deleted):
        return MapOutcome(ok=False, errors=(f"planned {len(merge.deleted)} deletions, the result does not match",))
    updated = keep_stored_anchors(rows, updated, sources, vcs)
    updated = with_signatures(updated, rows, pack, _signatures(found), {*found.defined, *found.declared})
    refused = () if dry_run else write_renamed(fs, codec, kb_dir, dump_dir, updated, renames.nodes, moved)
    vanishing = merge.vanishing(_still_there(rows, indexes)) if dry_run else ()
    return replace(
        stored_counts(updated),
        schedules_left_out=left_out,
        components_left_out=parts_left_out,
        deleted=tuple(merge.deleted),
        lowered=tuple(merge.lowered),
        contradicted=tuple(merge.contradicted),
        without_comment=tuple(merge.without_comment),
        reworded=tuple(merge.reworded),
        renamed={old: new for old, new in renames.nodes.items() if not old.startswith(f"{GAP}.")},
        refused=(*drawer.drawn.refused, *refused),
        unclear=(*found.unplaced, *renames.unclear),
        again=renames.again,
        open_calls=open_calls,
        vanishing=vanishing,
    )


def _still_there(rows: Rows, indexes: list[dict[str, Any]]) -> str:
    """Why an item can vanish although its own lines stand: what else changed since the last run."""
    code = tools = False
    for row in indexes:
        old, new = rows.get("node", (row["id"],)), attrs_of(row)
        was = attrs_of(old) if old else {}
        code |= was.get("tree") != new.get("tree")
        before, now = (dict(p.rsplit("@", 1) for p in str(a.get("analyzers", "")).split()) for a in (was, new))
        tools |= any(before[name] != now[name] for name in before.keys() & now.keys())
    return EITHER if code and tools else OTHER_CODE if code else READ_ANEW if tools else SETTINGS
