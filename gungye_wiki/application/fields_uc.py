"""The items of the bodies that may carry a followed value, and which of them are one value in two programs.

It comes after the map and the tables: their rows say which functions use or set the value, and which routes and requests lie on its way.
Only those bodies are read. Where nothing is followed no source is opened, and what an earlier list left behind goes. Of an item that is
followed itself, and of those that are one value with it, the functions that use or set it are asked of the language servers. No tool
proves which item holds a followed column: that stays an open place, and who knows the item follows it too.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.application.field_uses_uc import AskedServers, Definitions, UsedAt, Uses
from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.index_uc import INDEX, index_inputs, indexed_tree
from gungye_wiki.application.keep_anchors import keep_stored_anchors
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.application.map_kb_uc import MapPlan, plan_map
from gungye_wiki.application.map_write_uc import _Drawer, _MapError, _Merge
from gungye_wiki.domain.bodies import FIELD, FIELD_UNTYPED, REQUEST, Body, BodyField, OpenBody
from gungye_wiki.domain.code_files import NOT_READ
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.definition_text import plain_summary
from gungye_wiki.domain.model import TOOL_CHECKED, Change, Rows, Source, canonical_json
from gungye_wiki.domain.node_id import NODE_REFERENCES, evidence_by_key, gap_id, source_of, without_types
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.reach import Link
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.relation_values import COLUMN as VALUES
from gungye_wiki.domain.refuted import refuted_rows, without_refuted
from gungye_wiki.domain.route_map import Call, Route, split_path
from gungye_wiki.domain.same_value import RULES, SAME_VALUE, is_edge_of_items, one_value, same_items, touched
from gungye_wiki.domain.screen_titles import titles_of
from gungye_wiki.domain.signatures import signed, stores
from gungye_wiki.domain.value_use import SETS_VALUE, UNCONFIRMED, USES_VALUE, together
from gungye_wiki.domain.writer_rules import BEFORE, GAP, MAX_CANDIDATES, OPEN, attrs_of
from gungye_wiki.ports.bodies import BodyReader
from gungye_wiki.ports.lsp import Servers
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS
from gungye_wiki.ports.route_map import SourceTree

INPUT = "fields"  # its name among the inputs of a source
NOT_TIED, USE_OPEN = "field-not-tied", "field-use-open"  # reasons of open places, beside FIELD_UNTYPED
_ROUNDS = 5  # how often the way is walked again with the uses that were found on it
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
    uses: int = 0  # functions that use or set a followed item
    unknown: tuple[str, ...] = ()  # items that are followed and that no body which was read has
    without_file: tuple[str, ...] = ()  # ids that name no file: their relations were left out, and stay as they are
    whole: bool = True  # False: more routes and requests may carry the value than were looked at
    unchanged: bool = False
    deleted: tuple[str, ...] = ()
    lowered: tuple[str, ...] = ()
    refused: tuple[Refusal, ...] = ()

    @property
    def silent(self) -> bool:
        return self.ok and self.whole and not (self.lacks or self.unknown or self.without_file or self.left or self.routes or self.requests or self.deleted or self.lowered or self.refused)


@dataclass(frozen=True)
class _Asked:
    """A route or a request as its stored rows describe it."""

    item: Route | Call
    function: str  # id of the handler, or of the function that sends the request; "": none is stored


class _Wanted:
    """What the stored rows say of the routes and requests that a followed value may pass."""

    def __init__(self, rows: Rows, follow: Sequence[str], found: Sequence[Link] | None = None) -> None:
        """`found`: the uses of items as this run found them, in place of those that are stored."""
        self.good = without_refuted(rows)
        self.evidence = evidence_by_key(self.good)
        self.nodes = {str(n["id"]): n for n in self.good.table("node")}
        links = [Link(str(e["src"]), str(e["rel"]), str(e["dst"]), str(e["confidence"])) for e in self.good.table("edge")
                 if found is None or not is_edge_of_items(e)] + [*(found or ())]
        self.found = touched(links, follow)
        handlers = {link.src: link.dst for link in sorted(links, key=lambda one: one.dst, reverse=True)
                    if link.rel == "routes" and not any(json.loads(proof["locator_json"]).get(BEFORE) for proof in self.evidence.get(link.row, ()))}
        self.routes = {one: asked for one in self.found.routes if (asked := self._route(one, handlers.get(one, "")))}
        began = {link.src for link in self.found.requests} | {str(e["src"]) for e in self.good.table("edge") if is_edge_of_items(e)}
        self.without_file = tuple(sorted(one for one in began if not source_of(one)))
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

    def sources(self) -> list[str]:
        return sorted({one.item.repo for one in self.all()})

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
    """Draws items, open places, pairs and uses. A function that the map stores stays as it is; one that it does not is added."""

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
        self.left_open(FIELD_UNTYPED, FIELD, raw, self._evidence(asked.item.repo, left.file, left.line, left.line_end, ""), asked.function, tool)

    def left_open(self, reason: str, rel: str, raw: str, proof: dict[str, Any], function: str, tool: str, candidates: Iterable[str] = ()) -> None:
        among = sorted(candidates)[:MAX_CANDIDATES]
        node_id = gap_id(str(proof["source"]), str(json.loads(proof["locator_json"])["path"]), "", FIELD, {"raw": raw, "from": function, "reason": reason})
        earlier = self.drawn.rows.pop(f"node:{node_id}", None)
        attrs = {"kind": FIELD, "reason": reason, "rel": rel, "waits": attrs_of(earlier[1])["waits"] + 1 if earlier else 1, "tool": tool, "state": OPEN,
                 "raw": raw, **({"from": function} if function else {}), **({"candidates": canonical_json(among)} if among else {})}
        self._node(node_id, GAP, f"{reason} {raw}", "", attrs, earlier[2][0] if earlier else proof, True)

    def not_tied(self, asked: _Asked, bodies: Sequence[Body], columns: Sequence[str], tool: str) -> None:
        """That the value may be in one of these items, and no tool says in which."""
        item = asked.item
        if items := {one.node_id(body.side) for body in bodies for one in body.fields}:
            place = (item.handler_file, *item.handler_lines) if isinstance(item, Route) and item.handler_file else (
                item.file, item.line, item.line_end if isinstance(item, Call) else item.lines[1])
            raw = f"which item holds {', '.join(one.rpartition('/')[2].replace('::', '.') for one in columns)}"
            self.left_open(NOT_TIED, FIELD, raw, self._evidence(item.repo, *place, ""), asked.function, tool, items)

    def function(self, at: CodePlace) -> str:
        node_id = self.place(at, True)
        table, row, evidence = self.drawn.rows[f"node:{node_id}"]
        self.drawn.rows[f"node:{node_id}"] = table, signed(row, at.signature) if stores(self.pack) else row, evidence
        return node_id

    def uses(self, node_id: str, item: BodyField, uses: Uses, at_the_door: Mapping[tuple[str, str], Sequence[BodyField]], tool: str) -> None:
        """One row for each function that uses or sets the item. `at_the_door`: (function, relation) -> the item in the bodies it takes
        or sends. Where a rule of the framework decides in all of them, its word stands before those of the places behind it."""
        def cited(source: str, file: str, line: int, last: int, symbol: str, said: str) -> dict[str, Any]:
            proof = self._evidence(source, file, line, last, symbol)
            return {**proof, "locator_json": canonical_json({**json.loads(proof["locator_json"]), **({"said": said} if said else {})})}

        places: dict[tuple[str, str], list[UsedAt]] = {}
        for one in uses.places:
            places.setdefault((self.function(one.at), one.rel), []).append(one)
        rules = {end: words for end, those in at_the_door.items() if UNCONFIRMED not in (words := sorted({one.if_empty for one in those}))}
        for function, rel in sorted({*places, *rules}):
            here = sorted(places.get((function, rel), ()), key=lambda one: (one.line, one.seen, one.if_empty))
            ruled = rules.get((function, rel), [])
            proofs = [cited(item.source, item.file, item.line, item.line_end, item.symbol, word) for word in ruled]
            for one in here:
                proofs.append(cited(one.at.source, one.at.path, one.line, one.line, one.at.qualname, one.if_empty))
                proofs += [cited(one.at.source, one.at.path, one.seen, one.seen, one.at.qualname, "")] if one.seen != one.line else []
            word = together(ruled or [one.if_empty for one in here])
            self._put("edge", {"src": function, "rel": rel, "dst": node_id, VALUES: canonical_json({"if_empty": word})},
                      list({canonical_json(p): p for p in proofs}.values()), True)
        for left in uses.open:
            proof = self._evidence(left.at.source, left.at.path, left.line, left.line, left.at.qualname)
            self.left_open(USE_OPEN, USES_VALUE, f"{item.symbol}: {left.why}", proof, self.function(left.at), tool, [node_id])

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
    idle: Collection[str] = ()  # functions that only the items needed, and need no more

    def _settles(self, attrs: Mapping[str, Any]) -> bool:
        return attrs["kind"] == FIELD

    def _owns(self, key: str, table: str, row: Mapping[str, Any]) -> bool:
        return is_drawn_here(table, row) or table == "node" and row["id"] in self.idle

    def _in_scope(self, key: str) -> bool:
        items = self.evidence.get(key, [])
        return bool(items) and not any(
            e["source"] in self.left or json.loads(e["locator_json"]).get("path") in self.unread.get(e["source"], ()) for e in items)

    def _calls_kept(self, key: str) -> bool:
        return False


def is_drawn_here(table: str, row: Mapping[str, Any]) -> bool:
    if table == "edge":
        return is_edge_of_items(row)
    return row["type"] == FIELD or row["type"] == GAP and attrs_of(row)["kind"] == FIELD


def _idle(rows: Rows, drawn: _Fields) -> set[str]:
    """Functions with a use of an item or an open place of one, to which nothing else leads and that this run did not find again."""
    here = [row for _, row, _ in drawn.drawn.rows.values()]
    mine, others = set[str](), {str(row[c]) for row in here if "src" in row for c in ("src", "dst")} | {str(attrs_of(row).get("from")) for row in here if row.get("type") == GAP}
    for table, columns in NODE_REFERENCES.items():
        for row in rows.table(table):
            ends = {str(row[c]) for c in columns}
            (mine if table == "edge" and is_edge_of_items(row) else others).update(ends)
    for row in rows.table("node"):
        if row["type"] == GAP:
            (mine if is_drawn_here("node", row) else others).add(str(attrs_of(row).get("from")))
    reviewed = {str(row["row_key"]) for row in rows.table("review")}
    return {
        str(row["id"]) for row in rows.table("node") if row["id"] in mine - others and row["type"] in ("function", "class", "module")
        and row["origin"] == "extract" and row["confidence"] == TOOL_CHECKED and f"node:{row['id']}" not in reviewed and not titles_of(row)}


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


class _Run:
    """Reads what is asked for, each source, body and item once, however often the way of the value is walked."""

    def __init__(self, rows: Rows, plan: Callable[[Sequence[str]], MapPlan], vcs: VersionControl, adapter: EvidenceAdapter, pack: Pack,
                 tree_at: Callable[[Pinned], SourceTree], make_reader: Callable[[], BodyReader], servers: AskedServers) -> None:
        self.rows, self.plan, self.vcs, self.adapter, self.pack, self.tree_at, self.servers = rows, plan, vcs, adapter, pack, tree_at, servers
        self._make_reader = make_reader
        self._reader: BodyReader | None = None
        self.sources: dict[str, tuple[Source, str]] = {}
        self.left: dict[str, str] = {}  # source -> why it is not read
        self.files: dict[str, dict[str, str]] = {}
        self.unread: dict[str, frozenset[str]] = {}
        self.bodies: dict[Route | Call, tuple[Body, ...]] = {}
        self.unknown: tuple[str, ...] = ()

    @property
    def reader(self) -> BodyReader:
        if self._reader is None:
            self._reader = self._make_reader()
        return self._reader

    def open(self, wanted: _Wanted) -> None:
        """Sorts the sources on the way into those that can be read and those that stay as they are stored."""
        new = [n for n in wanted.sources() if n not in self.sources and n not in self.left]
        if not new:
            return
        plan = self.plan(new)
        for name in new:
            src, commit = plan.sources.get(name, (None, ""))
            if src is not None and self.vcs.blob_sha(src, commit, "") == indexed_tree(self.rows, name):
                self.sources[name] = src, commit  # the stored lines are those of this content
            else:
                self.left[name] = plan.failed.get(name, "the map has not read its newest state")

    def digest(self, wanted: _Wanted, follow: Sequence[str], pinned: Mapping[str, str]) -> str:
        """All that the items hang on: a change in one source on the way reads every one of them again."""
        said = [RULES, sorted(follow), wanted.as_input(), {n: indexed_tree(self.rows, n) for n in wanted.sources()}, dict(pinned),
                [self.reader.name, self.reader.version] if self.sources else []]
        return hashlib.sha256(canonical_json(said).encode("utf-8")).hexdigest()[:12]

    def _read(self, wanted: _Wanted) -> None:
        for name in self.sources:
            items = tuple(dict.fromkeys(one.item for one in wanted.all() if one.item.repo == name and one.item not in self.bodies))
            if items and name not in self.files:
                loaded = self.tree_at({name: self.sources[name]}).load(name, "", (self.reader,))
                self.files[name] = loaded.files
                self.unread[name] = frozenset(u.file for u in loaded.unread if u.reason in NOT_READ)
            if items:
                self.bodies |= self.reader.read(name, self.files[name], items)

    def draw(self, wanted: _Wanted, follow: Sequence[str]) -> _Fields:
        self._read(wanted)
        drawer, tool = _Fields({n: src for n, (src, _) in self.sources.items()}, {n: commit for n, (_, commit) in self.sources.items()},
                               self.adapter, self.pack, {}), f"{self.reader.name}@{self.reader.version}"
        columns, declared, doors = [one for one in follow if not one.startswith(f"{FIELD}.")], dict[str, BodyField](), dict[str, dict[tuple[str, str], list[BodyField]]]()
        for one in wanted.all():
            bodies = self.bodies.get(one.item, ())
            drawer.bodies(one, bodies, tool)
            drawer.not_tied(one, bodies, columns, tool) if columns else None
            for body in bodies:
                sends = (body.side == REQUEST) == isinstance(one.item, Call)
                for item in body.fields:
                    declared.setdefault(item.node_id(body.side), item)
                    if one.function:
                        ends = doors.setdefault(item.node_id(body.side), {})
                        ends.setdefault((one.function, SETS_VALUE if sends else USES_VALUE), []).append(item)
        for link, client in wanted.requests:
            drawer.pairs(link, client, self.bodies.get(client.item, ()), self.bodies.get(wanted.routes[link.dst].item, ()))
        pairs = [(str(row["src"]), str(row["dst"])) for table, row, _ in drawer.drawn.rows.values() if table == "edge"]
        self.unknown = tuple(sorted(one for one in follow if one.startswith(f"{FIELD}.") and one not in declared and source_of(one) not in self.left))
        for node_id in sorted(one_value([one for one in follow if one in declared], pairs)):
            item, (src, commit) = declared[node_id], self.sources[declared[node_id].source]
            uses = self.servers.uses(src, commit, self.files[src.name], self.reader.language(item.file) or "", item)
            drawer.uses(node_id, item, uses, doors.get(node_id, {}), tool)
        return drawer

    def found(self, drawer: _Fields) -> list[Link]:
        """The uses of items as they are now: those of this run, and the stored ones of sources that were not read."""
        refuted = refuted_rows(self.rows)
        old = [e for e in self.rows.table("edge") if is_edge_of_items(e) and source_of(str(e["src"])) in self.left]
        new = [row for table, row, _ in drawer.drawn.rows.values() if table == "edge"]
        links = [Link(str(e["src"]), str(e["rel"]), str(e["dst"]), str(e["confidence"])) for e in (*old, *new)]
        return [link for link in links if link.row not in refuted]


@locks_dumps
def draw_fields(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    tree_at: Callable[[Pinned], SourceTree],
    make_reader: Callable[[], BodyReader],
    defined_in: Definitions,
    *,
    kb_dir: str,
    dump_dir: str,
    follow: Sequence[str] = (),
    servers: Servers | None = None,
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
    if follow and (lacks := tuple(sorted({FIELD, SAME_VALUE, FIELD_UNTYPED, NOT_TIED, USE_OPEN} - known))):
        return FieldsOutcome(lacks=lacks)
    wanted, asked = _Wanted(rows, follow), AskedServers(servers, defined_in)
    run = _Run(rows, lambda names: plan_map(rows, pack, vcs, fs, kb_dir, names, leave), vcs, adapter, pack, tree_at, make_reader, asked)
    of = {str((a := attrs_of(n))["source"]): index_inputs(a).get(INPUT) for n in rows.table("node") if n["type"] == INDEX}
    drawer, whole = _Fields({}, {}, adapter, pack, {}), True
    try:
        run.open(wanted)
        digest = run.digest(wanted, follow, pinned or {})
        if run.sources and not full and all(of.get(name) == digest for name in wanted.sources() if name in run.sources):
            return _counted(_outcome(run, wanted, unchanged=True), rows)
        for _ in range(_ROUNDS if run.sources else 0):  # an item that is used elsewhere may lead to another route
            drawer = run.draw(wanted, follow)
            again = _Wanted(rows, follow, run.found(drawer))
            if whole := again.as_input() == wanted.as_input():
                break
            wanted = again
            run.open(wanted)
        digest = run.digest(wanted, follow, pinned or {})
    except (_MapError, ValueError, RuntimeError, OSError) as error:
        return FieldsOutcome(False, (str(error),), left=run.left)
    finally:
        asked.done()
    for key in [k for k, (table, row, _) in drawer.drawn.rows.items() if table == "node" and row["type"] not in (FIELD, GAP) and rows.get("node", (row["id"],))]:
        del drawer.drawn.rows[key]
    merge = _FieldMerge(rows, drawer.drawn, drawer.sources, (), adapter, {}, pack, {})
    merge.left, merge.unread, merge.idle = run.left, run.unread, _idle(rows, drawer)
    merge.clear(merge.settle_gaps(merge.draw()))
    now = {n: digest for n in run.sources if n in wanted.sources()} | {n: str(of[n]) for n in run.left if of.get(n)}
    updated, result = apply_gateway_changes(rows, [*merge.changes, *_index_changes(rows, now)], pack, check_rows, by_tool=True)
    if not result.ok:
        return FieldsOutcome(False, (result.error,), left=run.left)
    updated = keep_stored_anchors(rows, updated, drawer.sources, vcs)
    refused: tuple[Refusal, ...] = ()
    if not dry_run:
        with codec.change(dump_dir) as unit:
            unit.become(updated, of=mark)
            refused = unit.keep()
    done = _outcome(run, wanted, whole, deleted=tuple(merge.deleted), lowered=tuple(merge.lowered), refused=refused)
    return _counted(done, updated)


def _outcome(run: _Run, wanted: _Wanted, whole: bool = True, **more: Any) -> FieldsOutcome:
    return FieldsOutcome(left=run.left, routes=len(wanted.routes), requests=len(wanted.requests), whole=whole and wanted.found.whole, unknown=run.unknown,
                         without_file=wanted.without_file, **more)


def _counted(done: FieldsOutcome, rows: Rows) -> FieldsOutcome:
    nodes = [row for row in rows.table("node") if is_drawn_here("node", row)]
    return replace(done, fields=sum(n["type"] == FIELD for n in nodes), pairs=sum(e["rel"] == SAME_VALUE for e in rows.table("edge")),
                   uses=sum(is_edge_of_items(e) and e["rel"] != SAME_VALUE for e in rows.table("edge")),
                   open=sum(n["type"] == GAP and attrs_of(n)["state"] == OPEN for n in nodes))


__all__ = ["FieldsOutcome", "draw_fields", "is_drawn_here"]
