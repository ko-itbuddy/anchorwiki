"""The items of the bodies that may carry a followed value, and which of them are one value in two programs.

It comes after the map and the tables: their rows say which functions use or set the value, and which routes and requests lie on its way.
Only those bodies are read. Where nothing is followed no source is opened, and what an earlier list left behind goes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.index_uc import INDEX, index_inputs, indexed_tree
from kagkit.application.keep_anchors import keep_stored_anchors
from kagkit.application.locking import locks_dumps
from kagkit.application.map_kb_uc import plan_map
from kagkit.application.map_write_uc import _Drawer, _MapError, _Merge
from kagkit.domain.bodies import FIELD, FIELD_UNTYPED, Body, OpenBody
from kagkit.domain.code_files import NOT_READ
from kagkit.domain.definition_text import plain_summary
from kagkit.domain.model import TOOL_CHECKED, Change, Rows, Source, canonical_json
from kagkit.domain.node_id import evidence_by_key, gap_id, source_of, without_types
from kagkit.domain.pack_schema import Pack
from kagkit.domain.reach import Link
from kagkit.domain.redaction import Refusal
from kagkit.domain.refuted import without_refuted
from kagkit.domain.route_map import Call, Route, split_path
from kagkit.domain.same_value import RULES, SAME_VALUE, same_items, touched
from kagkit.domain.value_use import VALUE_RELS
from kagkit.domain.writer_rules import GAP, OPEN, attrs_of
from kagkit.ports.bodies import BodyReader
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS
from kagkit.ports.route_map import SourceTree

INPUT = "fields"  # its name among the inputs of a source
Pinned = Mapping[str, tuple[Source, str]]


@dataclass(frozen=True)
class FieldsOutcome:
    ok: bool = True
    errors: tuple[str, ...] = ()
    lacks: tuple[str, ...] = ()  # what the pack of this wiki has no place for
    left: Mapping[str, str] = field(default_factory=dict)  # source -> why it was not read: its stored rows stay
    routes: int = 0
    requests: int = 0
    fields: int = 0
    pairs: int = 0
    open: int = 0
    whole: bool = True  # False: more routes and requests may carry the value than were looked at
    unchanged: bool = False
    deleted: tuple[str, ...] = ()
    lowered: tuple[str, ...] = ()
    refused: tuple[Refusal, ...] = ()

    @property
    def silent(self) -> bool:
        return self.ok and self.whole and not (self.lacks or self.left or self.routes or self.requests or self.deleted or self.lowered or self.refused)


@dataclass(frozen=True)
class _Asked:
    """A route or a request as its stored rows describe it."""

    item: Route | Call
    function: str  # id of the handler, or of the function that sends the request; "": none is stored


class _Wanted:
    """What the stored rows say of the routes and requests that a followed value may pass."""

    def __init__(self, rows: Rows, follow: Sequence[str]) -> None:
        self.good = without_refuted(rows)
        self.evidence = evidence_by_key(self.good)
        self.nodes = {str(n["id"]): n for n in self.good.table("node")}
        links = [Link(str(e["src"]), str(e["rel"]), str(e["dst"]), str(e["confidence"])) for e in self.good.table("edge")]
        self.found = touched(links, follow)
        handlers = {link.src: link.dst for link in sorted(links, key=lambda one: one.dst, reverse=True) if link.rel == "routes"}
        self.routes = {one: asked for one in self.found.routes if (asked := self._route(one, handlers.get(one, "")))}
        self.requests = [(link, asked) for link in self.found.requests if link.dst in self.routes and (asked := self._request(link))]

    def _place(self, key: str) -> tuple[str, str, int, int] | None:
        """(source, file, first line, last line) of the first thing in the code that a row cites."""
        for proof in self.evidence.get(key, ()):
            at = json.loads(proof["locator_json"])
            if (line := at.get("line_start") or at.get("line")) and at.get("path"):
                return str(proof["source"]), str(at["path"]), int(line), int(at.get("line_end") or line)
        return None

    def _route(self, one: str, handler: str) -> _Asked | None:
        if one not in self.nodes or (place := self._place(f"node:{one}")) is None:
            return None
        source, file, line, last = place
        attrs, there = attrs_of(self.nodes[one]), self._place(f"node:{handler}") if handler else None
        told = attrs_of(self.nodes[handler]) if there and handler in self.nodes else {}
        known = there is not None and there[0] == source and "symbol" in told  # a file is no handler: it is written at the route
        return _Asked(Route(
            source, file, line, str(attrs["method"]), split_path(str(attrs["path"])), without_types(str(told.get("symbol", ""))), lines=(line, last),
            handler_file=there[1] if known and there else "", handler_lines=there[2:] if known and there else (0, 0)), handler)

    def _request(self, link: Link) -> _Asked | None:
        if (place := self._place(link.row)) is None or place[0] != source_of(link.src):
            return None
        source, file, line, last = place
        route = attrs_of(self.nodes[link.dst])
        return _Asked(Call(source, file, line, str(route["method"]), split_path(str(route["path"])), function=str(
            attrs_of(self.nodes[link.src]).get("symbol", "")) if link.src in self.nodes else "", line_end=last), link.src)

    def all(self) -> list[_Asked]:
        return [*self.routes.values(), *(asked for _, asked in self.requests)]

    def as_input(self) -> object:
        """What a run rests on besides the sources."""
        def said(one: _Asked) -> list[object]:
            item = one.item
            more = [item.line_end] if isinstance(item, Call) else [item.lines, item.handler, item.handler_file, item.handler_lines]
            return [one.function, item.repo, item.file, item.line, item.verb, more]
        return [[key, said(one)] for key, one in sorted(self.routes.items())], [[link.row, link.confidence, said(one)] for link, one in self.requests]


class _Fields(_Drawer):
    """Draws items, open places and pairs. The functions they name are rows of the map and stay as they are."""

    def bodies(self, asked: _Asked, bodies: Sequence[Body], tool: str) -> None:
        for body in bodies:
            for one in body.fields:
                node_id, attrs = one.node_id(body.side), one.attrs(body.side)
                if f"node:{node_id}" not in self.drawn.rows:
                    proof = self._evidence(one.source, one.file, one.line, one.line_end, one.symbol)
                    self._node(node_id, FIELD, one.symbol, plain_summary(FIELD, one.symbol, one.file), attrs, proof, True)
            for left in body.open:
                self._open(asked, body.side, left, tool)

    def _open(self, asked: _Asked, side: str, left: OpenBody, tool: str) -> None:
        raw = " ".join(part for part in (side, ".".join(left.at), left.detail) if part)
        node_id = gap_id(asked.item.repo, left.file, "", FIELD, {"raw": raw, "from": asked.function})
        waits = attrs_of(self.drawn.rows[f"node:{node_id}"][1])["waits"] + 1 if f"node:{node_id}" in self.drawn.rows else 1
        attrs = {"kind": FIELD, "reason": FIELD_UNTYPED, "rel": FIELD, "waits": waits, "tool": tool, "state": OPEN, "raw": raw,
                 **({"from": asked.function} if asked.function else {})}
        proof = self._evidence(asked.item.repo, left.file, left.line, left.line_end, "")
        self.drawn.rows.pop(f"node:{node_id}", None)
        self._node(node_id, GAP, f"{FIELD_UNTYPED} {raw}", "", attrs, proof, True)

    def pairs(self, link: Link, client: _Asked, sent: Sequence[Body], served: Sequence[Body]) -> None:
        """Each pair cites the request that ties the two, and both declarations."""
        item = client.item
        for pair in same_items(sent, served):
            src, dst = pair.src.node_id(pair.side), pair.dst.node_id(pair.side)
            call = self._evidence(item.repo, item.file, item.line, item.line_end if isinstance(item, Call) else item.line, "")
            proofs = [call, *(self._evidence(one.source, one.file, one.line, one.line_end, one.symbol) for one in (pair.src, pair.dst))]
            self._put("edge", {"src": src, "rel": SAME_VALUE, "dst": dst}, proofs, pair.only and link.confidence in (TOOL_CHECKED, "confirmed"))


class _FieldMerge(_Merge):
    """Compares the items with those that are stored. `left`: sources that were not read, whose rows stay."""

    left: Mapping[str, str] = {}

    def _settles(self, attrs: Mapping[str, Any]) -> bool:
        return attrs["kind"] == FIELD

    def _owns(self, key: str, table: str, row: Mapping[str, Any]) -> bool:
        return is_drawn_here(table, row)

    def _in_scope(self, key: str) -> bool:
        items = self.evidence.get(key, [])
        return bool(items) and not any(
            e["source"] in self.left or json.loads(e["locator_json"]).get("path") in self.unread.get(e["source"], ()) for e in items)

    def _calls_kept(self, key: str) -> bool:
        return False


def is_drawn_here(table: str, row: Mapping[str, Any]) -> bool:
    if table == "edge":
        return row["rel"] == SAME_VALUE or row["rel"] in VALUE_RELS and str(row["dst"]).startswith(f"{FIELD}.")
    return row["type"] == FIELD or row["type"] == GAP and attrs_of(row)["kind"] == FIELD


def _index_changes(rows: Rows, inputs: Mapping[str, str]) -> list[Change]:
    """The index of each source names what its items were read with; one that carries no followed value names nothing."""
    changes = []
    for row in rows.table("node"):
        if row["type"] != INDEX:
            continue
        attrs = attrs_of(row)
        now = {name: value for name, value in index_inputs(attrs).items() if name != INPUT}
        if given := inputs.get(str(attrs["source"])):
            now[INPUT] = given
        if now != index_inputs(attrs):
            said = {"inputs": " ".join(f"{name}={value}" for name, value in sorted(now.items()))} if now else {}
            changes.append(Change("upsert", "node", {**row, "attrs_json": canonical_json({**{k: v for k, v in attrs.items() if k != "inputs"}, **said})}))
    return changes


@locks_dumps
def draw_fields(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    tree_at: Callable[[Pinned], SourceTree],
    make_reader: Callable[[], BodyReader],
    *,
    kb_dir: str,
    dump_dir: str,
    follow: Sequence[str] = (),
    pinned: Mapping[str, str] | None = None,
    full: bool = False,
    dry_run: bool = False,
    leave: Mapping[str, str] | None = None,
) -> FieldsOutcome:
    """`make_reader` is called only when there is a body to read. `pinned`: the versions of the language servers. `leave`: sources not to
    open, with the reason."""
    with codec.look(dump_dir) as look:
        rows, mark = look.everything(), look.mark()
    stored = any(is_drawn_here(table, row) for table in ("node", "edge") for row in rows.table(table))
    if not follow and not stored:
        return FieldsOutcome()
    known = {*pack.node_types, *pack.rels, *pack.gap_reasons}
    if follow and (lacks := tuple(sorted({FIELD, SAME_VALUE, FIELD_UNTYPED} - known))):
        return FieldsOutcome(lacks=lacks)
    wanted = _Wanted(rows, follow)
    involved = sorted({one.item.repo for one in wanted.all()})
    if not involved and not stored:
        return FieldsOutcome(whole=wanted.found.whole)
    sources: dict[str, tuple[Source, str]] = {}
    left: dict[str, str] = {}
    if involved:
        try:
            plan = plan_map(rows, pack, vcs, fs, kb_dir, involved, leave)
            trees = {n: vcs.blob_sha(*plan.sources[n], "") for n in involved if n in plan.sources}
        except (ValueError, RuntimeError, OSError) as error:
            return FieldsOutcome(False, (str(error),))
        for name in involved:
            if name in trees and trees[name] == indexed_tree(rows, name):  # the stored lines are those of this content
                sources[name] = plan.sources[name]
            else:
                left[name] = plan.failed.get(name, "the map has not read its newest state")
    reader = make_reader() if sources else None
    said = [RULES, sorted(follow), wanted.as_input(), {n: indexed_tree(rows, n) for n in involved}, dict(pinned or {})]
    digest = hashlib.sha256(canonical_json([*said, [reader.name, reader.version] if reader else []]).encode("utf-8")).hexdigest()[:12]
    of = {str((a := attrs_of(n))["source"]): index_inputs(a).get(INPUT) for n in rows.table("node") if n["type"] == INDEX}
    done = FieldsOutcome(left=left, routes=len(wanted.routes), requests=len(wanted.requests), whole=wanted.found.whole)
    if involved and not full and all(of.get(name) == digest for name in sources) and sources:
        return _counted(replace(done, unchanged=True), rows)

    drawer = _Fields({n: src for n, (src, _) in sources.items()}, {n: commit for n, (_, commit) in sources.items()}, adapter, pack, {})
    unread: dict[str, frozenset[str]] = {}
    try:
        if reader is not None:
            _draw(drawer, wanted, reader, tree_at(sources), sources, unread)
    except (_MapError, RuntimeError, OSError) as error:
        return FieldsOutcome(False, (str(error),), left=left)
    merge = _FieldMerge(rows, drawer.drawn, drawer.sources, (), adapter, {}, pack, {})
    merge.left, merge.unread = left, unread
    merge.clear(merge.settle_gaps(merge.draw()))
    merge.changes += _index_changes(rows, {n: digest for n in sources} | {n: str(of[n]) for n in left if of.get(n)})
    updated, result = apply_gateway_changes(rows, merge.changes, pack, check_rows, by_tool=True)
    if not result.ok:
        return FieldsOutcome(False, (result.error,), left=left)
    updated = keep_stored_anchors(rows, updated, drawer.sources, vcs)
    refused: tuple[Refusal, ...] = ()
    if not dry_run:
        with codec.change(dump_dir) as unit:
            unit.become(updated, of=mark)
            refused = unit.keep()
    return _counted(replace(done, deleted=tuple(merge.deleted), lowered=tuple(merge.lowered), refused=refused), updated)


def _draw(
    drawer: _Fields, wanted: _Wanted, reader: BodyReader, tree: SourceTree, sources: Pinned, unread: dict[str, frozenset[str]],
) -> None:
    bodies: dict[Route | Call, tuple[Body, ...]] = {}
    for name in sources:
        loaded = tree.load(name, "", (reader,))
        unread[name] = frozenset(u.file for u in loaded.unread if u.reason in NOT_READ)
        bodies |= reader.read(name, loaded.files, tuple(dict.fromkeys(one.item for one in wanted.all() if one.item.repo == name)))
    for one in wanted.all():
        drawer.bodies(one, bodies.get(one.item, ()), f"{reader.name}@{reader.version}")
    for link, client in wanted.requests:
        drawer.pairs(link, client, bodies.get(client.item, ()), bodies.get(wanted.routes[link.dst].item, ()))


def _counted(done: FieldsOutcome, rows: Rows) -> FieldsOutcome:
    nodes = [row for row in rows.table("node") if is_drawn_here("node", row)]
    return replace(done, fields=sum(n["type"] == FIELD for n in nodes), pairs=sum(e["rel"] == SAME_VALUE for e in rows.table("edge")),
                   open=sum(n["type"] == GAP and attrs_of(n)["state"] == OPEN for n in nodes))


__all__ = ["FieldsOutcome", "draw_fields", "is_drawn_here"]
