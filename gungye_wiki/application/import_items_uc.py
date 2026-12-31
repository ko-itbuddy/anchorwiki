"""Takes over the items and relations that another tool wrote down (scripts/import_items.py), all in one unit of work.

What rests on a line of code cites it where it stands now. What rests on none cites its own place in the imported file. No
row is confirmed by the file alone: its whole reviews, whose lines are still the same, count only when a person took them.
Every review of the file is accounted for: it holds, it does not hold, or it is not used, with why."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes, one_way_round
from gungye_wiki.application.proof_uc import CitedCode, kept_without_call
from gungye_wiki.application.sources import local_only_citations, own_sources, resolve_source
from gungye_wiki.domain.db_schema import database_id, schema_id, table_id
from gungye_wiki.domain.decision import write_problem as decision_problem
from gungye_wiki.domain.faults import in_words
from gungye_wiki.domain.imported import ImportFile, Item, NotTaken, Place, Relation, Review, Span, find_lines, lines_of, marked, passage_lines, told_apart
from gungye_wiki.domain.model import Change, Locator, Rows, Source, canonical_json, normalize_row, row_pk_tuple, unsafe_relpath
from gungye_wiki.domain.node_id import evidence_by_key, new_id
from gungye_wiki.domain.not_seen import why_unreadable
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.proof import plain_path
from gungye_wiki.domain.qualified_name import inside_file
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.row_hash import compute_row_sha256, row_key_for_row
from gungye_wiki.domain.signatures import hand_problem as signature_problem
from gungye_wiki.domain.stale_note import Seen, subject_of
from gungye_wiki.domain.stored_tables import with_parents
from gungye_wiki.domain.writer_rules import writer_of
from gungye_wiki.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS, of_code
from gungye_wiki.ports.rows import Change as Unit, Why

ONLY_LISTED = "only in the imported list"
_BY_TOOL = "tool-only"


@dataclass(frozen=True)
class Left:
    """An item or a relation of the file, and why it is not taken over, or not as confirmed; or the lines that it is confirmed with."""

    line: int
    what: str
    why: str


@dataclass
class Outcome:
    new: Counter[str] = field(default_factory=Counter)  # node | edge -> how many
    there: Counter[str] = field(default_factory=Counter)
    evidence_warnings: list[str] = field(default_factory=list)
    confirmed: int = 0
    listed_only: int = 0
    not_taken: list[Left] = field(default_factory=list)
    unconfirmed: list[Left] = field(default_factory=list)  # a review came with it and does not hold
    unused: list[Left] = field(default_factory=list)  # a review came with it and no row can take it
    in_file: int = 0  # reviews in the file: those that hold, that do not hold and that are not used
    reviewers: Counter[str] = field(default_factory=Counter)  # who gave the reviews that hold -> how many
    passed: list[Left] = field(default_factory=list)  # what is confirmed when a person takes the reviews, and the lines it cites


@dataclass(frozen=True)
class _File:
    lines: list[str]
    anchor: dict[str, Any]
    defined: dict[tuple[str, str], tuple[int, ...]] | None  # None: nobody looked
    why_unread: str = ""


class CodeNow:
    """The files of the registered code sources, as their last commit holds them."""

    def __init__(self, fs: WorkspaceFS, rows: Rows, pack: Pack, vcs: VersionControl, adapter: EvidenceAdapter, kb_dir: str) -> None:
        self.cited = CitedCode(fs, rows, pack, adapter, kb_dir)
        self.sources: dict[str, Source] = {
            str(raw["name"]): resolve_source(raw, kb_dir, fs)
            for raw in own_sources(rows.table("source")) if pack.adapter_of(str(raw["kind"])) == "code"}
        self._vcs, self._adapter = vcs, adapter
        self._files: dict[tuple[str, str], _File | str] = {}
        self._spans: dict[tuple[str, str], dict[str, list[Span]]] = {}

    def evidence_warnings(self, evidence: list[dict[str, Any]]) -> list[str]:
        return local_only_citations(evidence, self.sources, self._vcs, enforce=True)

    def read(self, places: Iterable[tuple[str, str]]) -> None:
        """Reads these files in one go. What is wrong with one is said by `file`."""
        wanted: dict[str, set[str]] = {}
        for source, path in places:
            if source in self.sources and (source, path) not in self._files:
                wanted.setdefault(source, set()).add(path)
        for source, paths in wanted.items():
            src = self.sources[source]
            try:
                commit = self._vcs.head(src)
                self._vcs.prefetch(src, commit, sorted(paths))
                defined, reasons = of_code(self._adapter).definition_reasons(src, commit, sorted(paths), limit=False)
            except (RuntimeError, OSError) as exc:
                self._files |= {(source, path): f"source {source!r} cannot be read: {why_unreadable(exc)}" for path in paths}
                continue
            for path in paths:
                self._files[source, path] = self._one(src, commit, path, defined.get(path), reasons.get(path, ""))

    def _one(
        self, src: Source, commit: str, path: str,
        defined: dict[tuple[str, str], tuple[int, ...]] | None, why_unread: str = "",
    ) -> _File | str:
        try:
            lines = lines_of(self._vcs.show(src, commit, path))
            anchor = self._adapter.anchor(src, Locator("code", {"path": path, "line": 1}))
        except FileNotFoundError:
            return f"{path} is no longer in {src.name}"
        except (RuntimeError, OSError, ValueError) as exc:
            return f"{path} of {src.name} cannot be read: {why_unreadable(exc)}"
        return _File(lines, anchor.data, defined, why_unread)

    def file(self, source: str, path: str) -> _File:
        if source not in self.sources:
            raise NotTaken(f"no code source {source!r} is registered; say under names.repositories what it is called here")
        self.read([(source, path)])
        if isinstance(found := self._files[source, path], str):
            raise NotTaken(found)
        return found


    def spans(self, source: str, path: str, name: str) -> list[Span]:
        """The lines of each definition of this name, with its decorators and the comment above it. None: no parser reads the file."""
        if (at := (source, path)) not in self._spans:
            here = self._spans.setdefault(at, {})
            try:
                for one in of_code(self._adapter).defined(path, "\n".join(self.file(source, path).lines)):
                    here.setdefault(one.name, []).append((one.line, one.line_end))
            except RuntimeError:  # a parser is missing
                pass
        return self._spans[at].get(name, [])


class _ByKey(Rows):
    """Nodes and relations that are asked for one by one, some thousand times."""

    def __init__(self, rows: Rows) -> None:
        super().__init__()
        self._at = {table: rows.by_key(table) for table in ("node", "edge")}

    def get(self, table: str, pk: tuple[Any, ...]) -> dict[str, Any] | None:
        return self._at[table].get(pk)


@dataclass
class _Row:
    """A row that is taken over, with what it rests on and the review that came with it."""

    table: str
    row: dict[str, Any]
    evidence: dict[str, Any]
    said: Item | Relation
    review: dict[str, Any] | None = None
    stored: bool = False  # it is there as the file says it, unconfirmed: only its review can be new
    unread: bool = False  # a function or class of a file that no parser reads: nobody can say whose lines it cites
    holds: bool = False  # its review holds
    passed: bool = False  # its review holds and passed it

    def changes(self) -> list[Change]:
        if self.stored and not self.review:
            return []
        rows = [(self.table, self.row), *([] if self.stored else [("evidence", self.evidence)]), *([("review", self.review)] if self.review else [])]
        return [Change("upsert", table, row) for table, row in rows]


def _definition_failure(path: str, reason: str) -> str:
    if reason == "missing_parser":
        return f"no parser read {path}, so nobody knows what it defines; install parsers with gye install parsers --yes (or uv run --extra map)"
    if reason == "too_large":
        return f"{path} is too large to read its definitions"
    if reason == "too_deep":
        return f"{path} is nested too deeply to read its definitions"
    if reason == "too_many_scripts":
        return f"{path} has too many script blocks to read its definitions"
    return f"could not read definitions of {path}"


def _what(said: Item | Relation) -> str:
    return f"{said.kind} {said.name}" if isinstance(said, Item) else f"{said.start} {said.kind} {said.end}"


def _where(evidence: Mapping[str, Any]) -> str:
    """`app:pay.py:5-7`"""
    at = json.loads(evidence["locator_json"])
    return f"{evidence['source']}:{at['path']}:{at['line']}-{at['line_end']}"


def _lines_cited(evidence: Iterable[Mapping[str, Any]]) -> list[tuple[Any, ...]]:
    """What is cited, as a review sees it: source, lines and the hash of their text."""
    found = []
    for one in evidence:
        at = json.loads(one["locator_json"])
        found.append((one["source"], at["path"], at["line"], at.get("line_end", at["line"]), json.loads(one["anchor_json"])["sha256"]))
    return sorted(found)


def _item_id(kind: str, holder: tuple[str, str], place: tuple[str, str] | None, name: str, attrs: dict[str, Any], allowed_fields: Iterable[str]) -> str:
    """Match the id builders used by the static map so existing tables, routes, and schemas merge instead of duplicating."""
    if kind == "route" and {"method", "path"} <= attrs.keys():
        return new_id("route", holder[0], f"{attrs['method']} {attrs['path']}")
    if kind == "table" and attrs.get("database") and attrs.get("schema"):
        return table_id((str(attrs["database"]), str(attrs["schema"]), name))
    if kind == "schema" and attrs.get("database"):
        return schema_id(str(attrs["database"]), name)
    if kind == "database":
        return database_id(name)
    if kind == "column" and all(attrs.get(k) for k in ("database", "schema", "table")):
        col_id = new_id("column", str(attrs["database"]), f"{attrs['schema']}/{attrs['table']}", name)
        for key in ("database", "schema", "table"):
            if key not in allowed_fields:
                attrs.pop(key, None)
        return col_id
    return new_id(kind, *holder, "" if kind == "module" and place else name)


class _Import:
    def __init__(self, unit: Unit, pack: Pack, given: ImportFile, code: CodeNow, own: tuple[str, str] | str) -> None:
        self.unit, self.pack, self.given, self.code, self.own = unit, pack, given, code, own
        self.before = unit.everything()
        self.there = _ByKey(self.before)
        self.cited = evidence_by_key(self.before)
        self.reviewed = {str(review["row_key"]) for review in self.before.table("review")}
        self.deleted = unit.deletions().keys()
        self.done = Outcome()
        self.left: set[int] = set()  # id() of what the file says and is not taken over
        self.doubts: dict[int, str] = {}  # id() of it -> why its review does not hold
        self.unused: dict[int, str] = {}  # id() of it -> why no row can take its review
        self.ids: dict[str, str] = {}  # what the file calls an item -> its id here
        self.taken: dict[str, _Row] = {}  # row key -> the row
        self.symbols = {rule.node_type for rule in pack.extractors if rule.source_kind == "code" and rule.kind == "symbol"}

    def leave(self, said: Item | Relation, why: str) -> None:
        self.left.add(id(said))
        self.done.not_taken.append(Left(said.lines[0], _what(said), why))

    # -- where it rests -----------------------------------------------------------------------------------------------

    def _in_code(self, at: Place) -> tuple[str, str] | None:
        """(source, path); None: it names no line of code."""
        if not at.file:
            if at.line or at.passage:
                raise NotTaken("it names lines but no file")
            return None
        if not at.passage.strip():
            raise NotTaken("it names a file but not the text of its lines (passage)")
        if unsafe_relpath(at.file):
            raise NotTaken("its file leaves the source folder")
        return self.given.names.repositories.get(at.repository, at.repository), plain_path(at.file)

    def _evidence(self, source: str, path: str, lines: tuple[int, int], anchor: Mapping[str, Any], text: list[str], symbol: str = "") -> dict[str, Any]:
        where = {"path": path, "line": lines[0], "line_end": lines[1], **({"symbol": symbol} if symbol else {})}
        sha = hashlib.sha256("\n".join(text).encode("utf-8")).hexdigest()
        return {"seq": 1, "kind": self.code.sources[source].kind, "source": source, "locator_json": canonical_json(where),
                "anchor_json": canonical_json(marked({**anchor, "sha256": sha}, self.given.tool))}

    def _cites_lines(self, place: tuple[str, str], at: Place, owner: str = "", symbol: str = "") -> dict[str, Any]:
        """`owner`: the function or class of that file whose lines they have to be."""
        file = self.code.file(*place)
        first, text = find_lines(file.lines, at, owner, self.code.spans(*place, owner) if owner else ()), passage_lines(at.passage)
        return self._evidence(*place, (first, first + len(text) - 1), file.anchor, text, symbol)

    def _cites_call(self, place: tuple[str, str], at: Place, caller: str) -> dict[str, Any]:
        """The line of a call lies in the caller, as `record.py` has it too."""
        head, name = inside_file(caller)
        source, _, path = head.partition(".")[2].partition("/")
        if name and place != (source, path):
            raise NotTaken(f"its lines are in {place[1]} of {place[0]}, and the caller {name} is in {path} of {source}")
        return self._cites_lines(place, at, name)

    def _cites_list(self, said: Item | Relation) -> dict[str, Any]:
        if isinstance(self.own, str):
            raise NotTaken(self.own)
        file, (first, last) = self.code.file(*self.own), said.lines
        return self._evidence(*self.own, said.lines, file.anchor, file.lines[first - 1:last])

    # -- items --------------------------------------------------------------------------------------------------------

    def _named(self, item: Item, kind: str, file: _File) -> str:
        """The name of a function or class in its file."""
        if file.defined is None:
            raise NotTaken(_definition_failure(item.at.file, file.why_unread))
        known = [name for of, name in file.defined if of == kind]
        if file.defined and not known:
            raise NotTaken(f"{item.at.file} defines no {kind}")
        return told_apart(item, known)

    def _node(self, item: Item) -> _Row | str:
        """The row, or the id of one that is there already."""
        names, kind = self.given.names, self.given.names.kinds.get(item.kind, item.kind)
        if (spec := self.pack.node_types.get(kind)) is None:
            raise NotTaken(f"the packs of this wiki have no type {kind!r}; say under names.kinds what it is here")
        if spec.writer == _BY_TOOL:
            raise NotTaken(f"rows of the type {kind!r} are written by tools only")
        attrs = {names.values.get(name, name): value for name, value in item.values.items()}
        name, place = item.name, self._in_code(item.at)
        symbol = ""
        if place is not None:
            if kind in self.symbols:
                name = symbol = self._named(item, kind, self.code.file(*place))
            attrs = {**{key: value for key, value in (("path", place[1]), ("symbol", name)) if key in spec.fields and kind != "route"}, **attrs}
        holder = place or (self.own if not isinstance(self.own, str) else None)
        if holder is None:
            raise NotTaken(str(self.own))
        node_id = _item_id(kind, holder, place, name, attrs, spec.fields)
        there = self.there.get("node", (node_id,))
        if there is not None and not self._open_for(f"node:{node_id}", there, item):
            return node_id

        def made() -> _Row:
            summary = item.summary if place else f"{item.summary} ({ONLY_LISTED} of {self.given.tool})".strip()
            row = normalize_row("node", {
                "id": node_id, "type": kind, "label": item.title or item.name, "summary": summary, "attrs_json": canonical_json(attrs),
                "origin": "agent", "confidence": "heuristic"})
            cited = self._cites_lines(place, item.at, symbol, symbol) if place else self._cites_list(item)
            if problem := signature_problem(row, None) or decision_problem(self.before, self.pack, "node", row, True):
                raise NotTaken(problem)
            return replace(self._row("node", row, cited, item), unread=bool(place and symbol and not self.code.spans(*place, symbol)))

        return made() if there is None else self._for_stored(there, item, made, node_id)

    def _closed(self, key: str, there: Mapping[str, Any]) -> str:
        """Why no review of a file goes to this stored row; "": one can."""
        if there["confidence"] == "tool-checked":
            return "already certain from the code"
        if key in self.reviewed:
            return "it has a review in this wiki already"
        return "" if there["confidence"] == "heuristic" else f"it is {there['confidence']} in this wiki already"

    def _open_for(self, key: str, there: Mapping[str, Any], said: Item | Relation) -> bool:
        """Nobody has judged the stored row, and the file holds a whole review of it that looked at lines of code."""
        if said.review is None:
            return False
        if why := self._closed(key, there):
            self.unused[id(said)] = why
        elif missing := said.review.missing():
            self.doubts[id(said)] = f"its review lacks {', '.join(missing)}"
        elif not said.at.file:
            self.doubts[id(said)] = f"no line of code shows it: {ONLY_LISTED}"
        else:
            return True
        return False

    def _for_stored(self, there: dict[str, Any], said: Item | Relation, made: Callable[[], _Row], name: str) -> _Row | str:
        """The stored row, to take the review of the file; `name`: what says that it is there, when it cannot."""
        try:
            new = made()
        except (NotTaken, ValueError) as exc:  # it is there: only its review fails
            self.doubts[id(said)] = str(exc)
            return name
        return self._again(there, new) or name

    def _again(self, there: dict[str, Any], new: _Row) -> _Row | None:
        """The stored row, if it says what the file says and cites the lines that the review looked at."""
        cited = self.cited.get(str(new.evidence["row_key"]), [])
        if any(there.get(column) != value for column, value in new.row.items() if column not in ("origin", "confidence")):
            self.unused[id(new.said)] = "the stored row says something else than the file"
        elif _lines_cited(cited) != _lines_cited([new.evidence]):
            self.unused[id(new.said)] = "the stored row cites other lines than the review looked at"
        else:
            return replace(new, row=there, evidence=cited[0], stored=True)
        return None

    def _row(self, table: str, row: dict[str, Any], cited: dict[str, Any], said: Item | Relation) -> _Row:
        key = row_key_for_row(table, row)
        if key in self.deleted:
            raise NotTaken("it was deleted in this wiki; restore.py brings it back")
        return _Row(table, row, normalize_row("evidence", {"row_key": key, **cited}), said)

    def items(self) -> None:
        found: dict[str, list[tuple[Item, _Row | str]]] = {}
        for item in self.given.items:
            try:
                made = self._node(item)
            except (NotTaken, ValueError) as exc:
                self.leave(item, str(exc))
                continue
            found.setdefault(made if isinstance(made, str) else str(made.row["id"]), []).append((item, made))
        for node_id, same in found.items():
            if len(same) > 1:
                at = ", ".join(str(item.lines[0]) for item, _ in same)
                for item, _ in same:
                    self.leave(item, f"the items at the lines {at} cannot be told apart: same kind, repository, file and name; a signature tells functions apart")
                continue
            item, made = same[0]
            self.ids[item.ref] = node_id
            if isinstance(made, str) or made.stored:
                self.done.there["node"] += 1
            if not isinstance(made, str):
                self.taken[f"node:{node_id}"] = made

    # -- relations ----------------------------------------------------------------------------------------------------

    def _edge(self, said: Relation, rows: Rows) -> _Row | str:
        ends = []
        for ref in (said.start, said.end):
            if (node := rows.get("node", (self.ids.get(ref, ""),))) is None:
                raise NotTaken(f"the item {ref!r} was not taken over, or is not in the file")
            ends.append(node)
        name = self.given.names.relations.get(said.kind, said.kind)
        if (spec := self.pack.rels.get(name)) is None:
            raise NotTaken(f"the packs of this wiki have no relation {name!r}; say under names.relations what it is here")
        if not spec.allows(ends[0]["type"], ends[1]["type"]):
            raise NotTaken(f"{name!r} does not lead from {ends[0]['type']} to {ends[1]['type']}")
        row = one_way_round(rows, self.pack, normalize_row("edge", {
            "src": ends[0]["id"], "rel": name, "dst": ends[1]["id"], "origin": "agent", "confidence": "heuristic"}))
        if writer_of(rows, self.pack, "edge", row) == _BY_TOOL:
            raise NotTaken(f"the relation {name!r} is written by tools only")
        key = row_key_for_row("edge", row)
        there = rows.get("edge", (row["src"], name, row["dst"]))
        if key in self.taken:
            self.unused[id(said)] = "a relation of the file before it is the same one"
            return key
        if there is not None and not self._open_for(key, there, said):
            return key

        def made() -> _Row:
            if not (place := self._in_code(said.at)):
                return self._row("edge", row, self._cites_list(said), said)
            cited = self._cites_call(place, said.at, str(row["src"])) if name == "calls" else self._cites_lines(place, said.at)
            return self._row("edge", row, cited, said)

        return made() if there is None else self._for_stored(there, said, made, key)

    def relations(self) -> None:
        rows = self.before.copy()
        rows.set_table("node", [*rows.table("node"), *(new.row for new in self.taken.values() if not new.stored)])
        known = _ByKey(rows)
        for said in self.given.relations:
            try:
                made = self._edge(said, known)
            except (NotTaken, ValueError) as exc:
                self.leave(said, str(exc))
                continue
            if isinstance(made, str) or made.stored:
                self.done.there["edge"] += 1
            if not isinstance(made, str):
                self.taken[row_key_for_row("edge", made.row)] = made

    # -- reviews ------------------------------------------------------------------------------------------------------

    def _unsure(self, new: _Row, why: str) -> None:
        new.review, new.row = None, {**new.row, "confidence": "heuristic"}
        self.doubts[id(new.said)] = why

    def _judge(self, key: str, new: _Row, review: Review) -> None:
        """Takes the review if it is whole and somebody looked at the lines that stand there now."""
        if missing := review.missing():
            return self._unsure(new, f"its review lacks {', '.join(missing)}")
        if not new.said.at.file:
            return self._unsure(new, f"no line of code shows it: {ONLY_LISTED}")
        if new.unread:
            return self._unsure(new, f"no parser reads {new.said.at.file}, so nobody can say that these lines are its own")
        if passage_lines(review.saw) != passage_lines(new.said.at.passage):  # these are the lines whose hash is stored
            return self._unsure(new, "the lines that its review looked at are not those that stand there now")
        new.review = normalize_row("review", {
            "row_key": key, "round": 1, "verdict": review.verdict, "row_sha256": compute_row_sha256(new.table, new.row, [new.evidence]),
            "reason": review.reason, "reviewer_checklist_version": f"imported:{review.by}", "reviewed_at": f"{review.on}T00:00:00+00:00"})
        if review.verdict == "pass":
            new.row = {**new.row, "confidence": "confirmed"}

    def reviews(self, take: bool) -> None:
        """Which reviews hold; they stay only when a person takes them."""
        for key, new in self.taken.items():
            if new.said.review is not None:
                self._judge(key, new, new.said.review)
        calls = {key for key, new in self.taken.items() if new.table == "edge" and new.row["confidence"] == "confirmed"}
        if calls:  # the same rule as for a call that a model wrote
            for said in kept_without_call(self.after(), self.code.cited):
                if key := next((key for key in calls if said.startswith(f"{key}: ")), ""):
                    self._unsure(self.taken[key], said.removeprefix(f"{key}: "))
        for new in self.taken.values():
            if new.review and new.said.review:
                new.holds = True
                new.passed = new.row["confidence"] == "confirmed"
                if not take:
                    new.review, new.row = None, {**new.row, "confidence": "heuristic"}

    # -- all of it ----------------------------------------------------------------------------------------------------

    def after(self) -> Rows:
        rows, changes = self.before.copy(), self.changes()
        for table in {change.table for change in changes}:
            new = {row_pk_tuple(table, change.row): change.row for change in changes if change.table == table}
            rows.set_table(table, [*{**rows.by_key(table), **new}.values()])
        return rows

    def changes(self) -> list[Change]:
        return [change for new in self.taken.values() for change in new.changes()]

    def by_hand(self) -> list[tuple[str, tuple[Any, ...]]]:
        return [(change.table, row_pk_tuple(change.table, change.row)) for change in self.changes()]

    def refused(self, codec: DumpCodec, check_rows: RowChecker) -> dict[str, str]:
        """Row key -> why the wiki would not take it."""
        whose = {in_words(c.table, c.row): key for key, new in self.taken.items() for c in new.changes()}
        ids = {mask_values(f"{c.table}:{'|'.join(str(p) for p in row_pk_tuple(c.table, c.row))}"): key
               for key, new in self.taken.items() for c in new.changes()}
        after = self.after()
        found: dict[str, str] = {}
        for fault in check_rows(with_parents(after, self.by_hand()), self.pack):
            parts = fault.split(": ")
            if key := next((whose[start] for n in range(1, len(parts)) if (start := ": ".join(parts[:n])) in whose), ""):
                found.setdefault(key, fault)
        for refusal in codec.screen(after, self.before, self.by_hand())[1]:
            if key := ids.get(refusal.item, ""):
                found.setdefault(key, f"it holds a value that is not stored ({refusal.kind})")
        return found

    def drop(self, refused: Mapping[str, str]) -> None:
        gone = {key.removeprefix("node:") for key in refused if key.startswith("node:") and not self.taken[key].stored}
        for key, why in refused.items():
            if (new := self.taken.pop(key)).stored:  # the row stays as it is; only its review is left
                self.unused[id(new.said)] = why
            else:
                self.leave(new.said, why)
        for key, new in list(self.taken.items()):
            if new.table == "edge" and gone & {new.row["src"], new.row["dst"]}:
                self.leave(self.taken.pop(key).said, "one of its items was not taken over")

    def _reviews_left(self) -> tuple[list[Left], list[Left], int]:
        """(reviews that do not hold, reviews not used, all reviews of the file). Each review that does not hold is in one of the two."""
        held = {id(new.said) for new in self.taken.values() if new.holds}
        given: list[Item | Relation] = [*self.given.items, *self.given.relations]
        reviewed = [said for said in given if said.review is not None]
        doubted: list[Left] = []
        unused: list[Left] = []
        for said in reviewed:
            if id(said) in held:
                continue
            if id(said) in self.doubts and id(said) not in self.left:
                doubted.append(Left(said.lines[0], _what(said), self.doubts[id(said)]))
            else:
                unused.append(Left(said.lines[0], _what(said), self.unused.get(id(said), "its row is not taken over")))
        return sorted(doubted, key=lambda one: one.line), sorted(unused, key=lambda one: one.line), len(reviewed)

    def outcome(self) -> Outcome:
        unconfirmed, unused, in_file = self._reviews_left()
        return replace(
            self.done, new=Counter(new.table for new in self.taken.values() if not new.stored),
            confirmed=sum(new.row["confidence"] == "confirmed" for new in self.taken.values()),
            listed_only=sum(not new.said.at.file for new in self.taken.values()),
            not_taken=sorted(self.done.not_taken, key=lambda one: one.line),
            passed=sorted((Left(new.said.lines[0], _what(new.said), _where(new.evidence)) for new in self.taken.values() if new.passed), key=lambda one: one.line),
            reviewers=Counter(new.said.review.by for new in self.taken.values() if new.holds and new.said.review),
            unconfirmed=unconfirmed, unused=unused, in_file=in_file)


def import_items(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, code: CodeNow, given: ImportFile, own: tuple[str, str] | str,
    *, write: bool, with_reviews: bool = False,
) -> Outcome:
    """What comes of the file; with `write` it is stored. `own`: source and path of the file itself, or why it cannot be cited.
    `with_reviews`: a person took the reviews that hold, in a terminal.

    ValueError: nothing was written."""
    named = [*(item.at for item in given.items), *(relation.at for relation in given.relations)]
    places = [(given.names.repositories.get(at.repository, at.repository), plain_path(at.file)) for at in named if at.file]
    code.read([*places, *([] if isinstance(own, str) else [own])])
    with codec.change(dump_dir) as unit:
        work = _Import(unit, pack, given, code, own)
        work.items()
        work.relations()
        work.reviews(with_reviews)
        while refused := work.refused(codec, check_rows):
            work.drop(refused)
        changes = work.changes()
        work.done.evidence_warnings = code.evidence_warnings([c.row for c in changes if c.table == "evidence"])
        if write and changes:
            updated, done = apply_gateway_changes(work.before, changes, pack, check_rows, allow_confirmed=with_reviews)
            if not done.ok:
                raise ValueError(done.error)
            unit.become(updated, of=unit.mark())
            cited = frozenset(subject_of(c.row) for c in changes if c.table == "evidence")
            if problems := unit.keep(Why(by_hand=work.by_hand(), seen=Seen(holds=cited), whole=True)):
                raise ValueError("; ".join(problem.format() for problem in problems))
        return work.outcome()

