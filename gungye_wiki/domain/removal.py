"""Deletion: what a deleted row takes with it, whether a key is deleted, and what comes back.

A deleted row leaves the live tables with all that hangs on it, for lines of the table `deleted_row`. Git
joins the lines of two branches, so a line that was taken away can be back: nothing here is decided by a
missing line or by a clock. A counter for each key says what holds.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from gungye_wiki.domain.alignment import OWN_WORDS
from gungye_wiki.domain.grouping import is_calculated
from gungye_wiki.domain.model import REVIEWABLE_TABLES, SIDE_SPECS, TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.pack_schema import REPLACES, Pack
from gungye_wiki.domain.redaction import mask_values, without_values_at_all
from gungye_wiki.domain.row_hash import format_row_key, parse_row_key, row_key_for_row
from gungye_wiki.domain.row_time import shown
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.who_wrote import NOBODY, Who
from gungye_wiki.domain.writer_rules import FILLED, GAP, OPEN, attrs_of

LIVE, DELETED, PURGED = "live", "deleted", "purged"
DELETABLE = ("node", "edge", "term")
COLUMNS = SIDE_SPECS["deleted_row"][0]

Row = dict[str, Any]
Line = dict[str, Any]
Pk = tuple[str, ...]
Times = Mapping[str, tuple[str | None, str | None]]  # row key -> (created_at, updated_at)
Upgrade = Callable[[Rows, Sequence[str]], Rows]  # (rows, migrations they have seen) -> the rows as today's pack has them
UNKNOWN = (None, None)
Held = tuple[str, dict[str, list[Row]]]  # deleted key -> the rows of one of its lines
_REASON = {"id": "", "type": "", "label": "", "summary": "", "attrs_json": "{}", "origin": "owner", "confidence": "heuristic"}


class RestoreError(ValueError):
    """Nothing comes back: a named row does not fit, or needs another one beside it."""


def _pk(table: str, row: Row) -> Pk:
    return tuple(str(part) for part in row_pk_tuple(table, row))


@dataclass
class Content:
    """What one deletion took: whole rows, and what it changed in rows that stayed."""

    rows: dict[str, list[Row]] = field(default_factory=dict)
    filled: dict[str, str] = field(default_factory=dict)  # gap that stayed and is open since -> the taken row that had filled it
    times: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)  # of the rows that hung on the key
    applied: list[str] = field(default_factory=list)  # migrations of the pack that the rows have seen
    # Row key -> the numbers of its row ("row") and of its evidence and reviews (table -> count -> number), as text.
    uids: dict[str, dict[str, Any]] = field(default_factory=dict)
    who: dict[str, Who] = field(default_factory=dict)  # row key -> the AI sessions that wrote and reviewed it, where they are known

    def __bool__(self) -> bool:
        return bool(self.rows or self.filled)

    def holds(self, key: str) -> bool:
        table, pk = parse_row_key(key)
        return any(_pk(table, row) == pk for row in self.rows.get(table, ()))

    def own(self, key: str) -> list[Row]:
        table, pk = parse_row_key(key)
        return [row for row in self.rows.get(table, ()) if _pk(table, row) == pk]

    def keys(self) -> list[str]:
        return [row_key_for_row(t, r) for t in TABLE_ORDER if t in REVIEWABLE_TABLES for r in self.rows.get(t, ())]

    def names(self) -> set[str]:
        """Every key that a row here is or hangs on, and the ends of the relations among them."""
        found = {*self.keys(), *(str(row["row_key"]) for t in ("evidence", "review") for row in self.rows.get(t, ()))}
        edges = [parse_row_key(key)[1] for key in found if key.startswith("edge:")]
        return found | {format_row_key("node", (pk[i],)) for pk in edges for i in (0, 2)}

    def to_json(self) -> str:
        said = {
            "rows": {t: self.rows[t] for t in TABLE_ORDER if self.rows.get(t)}, "filled": self.filled,
            "times": {k: list(v) for k, v in self.times.items()}, "applied": self.applied,
            "uids": self.uids, "who": {k: list(v) for k, v in self.who.items()},
        }
        return canonical_json({name: value for name, value in said.items() if value})

    @classmethod
    def read(cls, text: str | None) -> Content:
        said = json.loads(text or "{}")
        return cls(
            {t: [dict(r) for r in rows] for t, rows in said.get("rows", {}).items()}, dict(said.get("filled", {})),
            {k: (v[0], v[1]) for k, v in said.get("times", {}).items()}, list(said.get("applied", ())),
            dict(said.get("uids", {})), {k: (v[0], v[1]) for k, v in said.get("who", {}).items()})

    def numbered(self) -> Iterator[tuple[str, Row, str | None]]:
        """Table, row and number (None = the deletion was written before rows had one)."""
        for table, rows in self.rows.items():
            for row in rows:
                if table in ("evidence", "review"):
                    count = str(row["seq" if table == "evidence" else "round"])
                    yield table, row, self.uids.get(str(row["row_key"]), {}).get(table, {}).get(count)
                else:
                    yield table, row, self.uids.get(row_key_for_row(table, row), {}).get("row")


# ---- what hangs on a key --------------------------------------------------------------------------


class _Owners:
    """Finds for a row the deleted key that it is or hangs on: its own first, then its ends in order."""

    def __init__(self, nodes: Iterable[Row], keys: Collection[str]) -> None:
        self.keys = frozenset(keys)
        self.of_node = {parse_row_key(key)[1][0]: key for key in self.keys if key.startswith("node:")}
        for node in nodes:  # a gap goes with the node that it starts from
            if node["type"] == GAP and node["id"] not in self.of_node and (key := self.of_node.get(str(attrs_of(node).get("from")))):
                self.of_node[str(node["id"])] = key

    def _of_concept(self, concept: str) -> str | None:
        return self.of_node.get(concept[len(OWN_WORDS):]) if concept.startswith(OWN_WORDS) else None

    def _of_ends(self, table: str, pk: Pk) -> str | None:
        if table == "node":
            return self.of_node.get(pk[0])
        if table == "edge":
            return self.of_node.get(pk[0]) or self.of_node.get(pk[2])
        if table == "chunk_node":
            return self.of_node.get(pk[1])
        if table == "node_concept":
            return self.of_node.get(pk[0]) or self._of_concept(pk[1])
        if table == "concept":
            return self._of_concept(pk[0])
        if table == "concept_rel":
            return self._of_concept(pk[0]) or self._of_concept(pk[2])
        return self._of_concept(pk[1]) if table == "term" else None

    def find(self, table: str, row: Row) -> str | None:
        if table in ("evidence", "review"):
            key = str(row["row_key"])
            if key in self.keys:
                return key
            try:
                return self._of_ends(*parse_row_key(key))
            except ValueError:
                return None  # a key of no table hangs on nothing; the integrity check names it
        if table not in REVIEWABLE_TABLES:
            return None
        if table in DELETABLE and (key := row_key_for_row(table, row)) in self.keys:
            return key
        return self._of_ends(table, _pk(table, row))


def take_out(rows: Rows, keys: Collection[str]) -> tuple[Rows, dict[str, Content]]:
    """`rows` without every row that is or hangs on one of `keys`, and what was taken under each key.

    The same for a deletion and for what a merge brought beside one, whether the row of the key itself is there
    or not. A gap that a taken row had filled is open again, as after a refutation.
    """
    found: dict[str, Content] = {}
    if not keys:
        return rows, found
    owners, left = _Owners(rows.table("node"), keys), rows.copy()
    taken: dict[str, str] = {}
    for table in TABLE_ORDER:
        before, stay = rows.table(table), []
        for row in before:
            if (key := owners.find(table, row)) is None:
                stay.append(row)
                continue
            found.setdefault(key, Content()).rows.setdefault(table, []).append(row)
            if table in ("node", "edge"):
                taken[row_key_for_row(table, row)] = key
        if len(stay) < len(before):
            left.set_table(table, stay)
    if taken:
        nodes, opened = [], False
        for node in left.table("node"):
            if node["type"] == GAP and (gap := attrs_of(node)).get("state") == FILLED and (key := taken.get(by := str(gap.get("filled_by")))):
                found[key].filled[str(node["id"])] = by
                node, opened = {**node, "attrs_json": canonical_json({**gap, "state": OPEN})}, True
            nodes.append(node)
        if opened:
            left.set_table("node", nodes)
    return left, found


# ---- ids that moved -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    """One run of `migrate.py --ids`: old node id -> new one. `after`: the runs whose files were there before it."""

    name: str
    nodes: Mapping[str, str]
    after: frozenset[str] = frozenset()


def in_order(moves: Iterable[Move]) -> list[Move]:
    """Every run behind the ones it came after; its name says nothing about that. Of two branches the order is by name."""
    waiting = sorted(moves, key=lambda m: m.name)
    order: list[Move] = []
    while waiting:
        left = {m.name for m in waiting}
        ready = next((m for m in waiting if not m.after & (left - {m.name})), waiting[0])  # a circle ends too
        waiting.remove(ready)
        order.append(ready)
    return order


NewId = Callable[[str], str]


def follow(moves: Sequence[Move], seen: Collection[str]) -> NewId:
    """Takes a node id through the runs that its line has not seen, each once."""
    unseen = [m.nodes for m in moves if m.name not in seen]

    def new(node: str) -> str:
        for nodes in unseen:
            node = nodes.get(node, node)
        return node

    return new


# Which parts of a key name a node ("n") or a concept that may be the words of a node ("c").
_NAMED = {"node": "n", "edge": "n-n", "chunk_node": "-n", "node_concept": "nc", "concept": "c", "concept_rel": "c-c", "term": "-c"}
_KEY_COLUMNS = {
    "node": ("id",), "edge": ("src", "rel", "dst"), "chunk_node": ("chunk_id", "node_id"), "node_concept": ("node_id", "concept"),
    "concept": ("key",), "concept_rel": ("src", "rel", "dst"), "term": ("term", "concept"),
}


def _moved_pk(table: str, pk: Pk, new: NewId) -> Pk:
    def part(what: str, text: str) -> str:
        if what == "c" and text.startswith(OWN_WORDS):
            return OWN_WORDS + new(text[len(OWN_WORDS):])
        return new(text) if what == "n" else text

    return tuple(part(what, text) for what, text in zip(_NAMED[table], pk, strict=True)) if table in _NAMED else pk


def _moved_key(key: str, new: NewId) -> str:
    table, pk = parse_row_key(key)
    return format_row_key(table, _moved_pk(table, pk, new))


def moved_row(table: str, row: Row, new: NewId) -> Row:
    if table in ("evidence", "review"):
        return {**row, "row_key": _moved_key(str(row["row_key"]), new)}
    row = {**row, **dict(zip(_KEY_COLUMNS[table], _moved_pk(table, _pk(table, row), new), strict=True))}
    if table == "node" and row["type"] == GAP:
        gap = attrs_of(row)
        if gap.get("from"):
            gap["from"] = new(str(gap["from"]))
        if gap.get("filled_by"):
            gap["filled_by"] = _moved_key(str(gap["filled_by"]), new)
        row["attrs_json"] = canonical_json(gap)
    return row


def _moved_content(content: Content, new: NewId) -> Content:
    return Content(
        {t: [moved_row(t, r, new) for r in rows] for t, rows in content.rows.items()},
        {new(gap): _moved_key(by, new) for gap, by in content.filled.items()},
        {_moved_key(k, new): v for k, v in content.times.items()}, content.applied,
        {_moved_key(k, new): v for k, v in content.uids.items()}, {_moved_key(k, new): v for k, v in content.who.items()})


# ---- the lines ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """A line, under the name its key has now."""

    key: str
    n: int
    line: Line
    content: Content
    left: bool = False  # the line holds text that the purge of another key takes; `content` is without it

    @property
    def order(self) -> tuple[int, bool, str, str]:
        """Of two versions of a row the last one wins: brought beside the deletion by a merge, else of the later deletion."""
        line = self.line
        return self.n, line["moved_at"] is not None, str(line["moved_at"] or line["deleted_at"] or ""), canonical_json(line)

    @property
    def went(self) -> bool:
        """A tool took the row, or it went with another one: it is not there, and that is no loss."""
        return not self.n % 2 and self.line["moved_at"] is not None

    @property
    def heard(self) -> frozenset[str]:
        """The runs that moved ids and the purges that were known when the line was written."""
        return frozenset(json.loads(self.line["moves"] or "[]"))

    @property
    def name(self) -> str:
        """How another line says that it knows this one: a purge of the older text, or a restore that such a purge replaced."""
        for column in ("purged_at", "restored_at"):
            if self.line[column] and not self.n % 2:
                return f"{column} {self.n} {self.line[column]}"
        return ""

    @property
    def text(self) -> bool:
        return bool(self.line["content"] or self.line["reason"])


def _worded(content: Content) -> Content:
    return replace(content, rows={table: [without_values_at_all(table, row) for row in rows] for table, rows in content.rows.items()})


def parent_nodes(table: str, pk: Pk) -> tuple[str, ...]:
    """Node ids whose deletion takes this relation or row-specific word with it."""
    if table == "edge":
        return pk[0], pk[2]
    if table == "term" and pk[1].startswith(OWN_WORDS):
        return (pk[1].removeprefix(OWN_WORDS),)
    return ()


class Deletions:
    """All lines of `deleted_row`, read through the ids that moved since each was written."""

    def __init__(self, lines: Iterable[Line], moves: Iterable[Move] = ()) -> None:
        self.moves = in_order(moves)
        self.entries: dict[str, list[Entry]] = {}
        for line in {canonical_json(line): line for line in lines}.values():
            new = follow(self.moves, json.loads(line["moves"] or "[]"))
            entry = Entry(_moved_key(str(line["row_key"]), new), int(line["n"]), line, _moved_content(Content.read(line["content"]), new))
            self.entries.setdefault(entry.key, []).append(entry)
        for entries in self.entries.values():
            entries.sort(key=lambda e: e.order)
        self.gone = {
            key: min(str(e.line["purged_at"]) for e in entries if e.line["purged_at"])
            for key, entries in self.entries.items() if self.status(key) == PURGED}
        if self.gone:
            self.entries = {key: [self._without(e, self.gone) for e in entries] for key, entries in self.entries.items()}

    def _end_gone(self, key: str) -> str | None:
        """A relation or row word cannot come back once its parent is purged."""
        ends = [format_row_key("node", (node,)) for node in parent_nodes(*parse_row_key(key))]
        return min((self.gone[end] for end in ends if end in self.gone), default=None)

    def dependents_of(self, nodes: Iterable[str]) -> list[str]:
        """Relations and row words held in any line. Their text goes when the nodes are purged."""
        ends = {parse_row_key(key)[1][0] for key in nodes if parse_row_key(key)[0] == "node"}
        held = {k for key, entries in self.entries.items() for e in entries if e.text for k in (key, *e.content.keys())}
        return sorted(key for key in held if not ends.isdisjoint(parent_nodes(*parse_row_key(key))))

    def _without(self, entry: Entry, keys: Collection[str]) -> Entry:
        """The entry without the rows of `keys` and what hung on them: the deletion of a node also holds its relations."""
        if entry.key in self.gone:
            return entry
        if self._end_gone(entry.key):
            return replace(entry, content=Content(), left=entry.text)
        held = entry.content
        if not (keys := held.names().intersection(keys)):
            return entry
        rows, found = take_out(Rows({t: list(items) for t, items in held.rows.items()}), keys)
        if not found:
            return entry
        clean = Content({t: items for t in held.rows if (items := rows.table(t))}, applied=held.applied)
        there = set(clean.keys())
        clean.times = {k: v for k, v in held.times.items() if k in there}
        clean.who = {k: v for k, v in held.who.items() if k in there}
        clean.filled = {gap: by for gap, by in held.filled.items() if by in there}
        clean.uids = {k: v for k, v in held.uids.items() if k in clean.names()}
        return replace(entry, content=clean, left=True)

    def lines(self) -> list[Line]:
        return [e.line for key in sorted(self.entries) for e in self.entries[key]]

    def top(self, key: str) -> int:
        return max((e.n for e in self.entries.get(key, ())), default=0)

    def status(self, key: str) -> str:
        """A purge mark beside a deletion (odd) is for good, one beside a live row (even) only took the older text."""
        if any(e.line["purged_at"] and e.n % 2 for e in self.entries.get(key, ())):
            return PURGED
        return DELETED if self.top(key) % 2 else LIVE

    def _kept(self, key: str) -> list[Entry]:
        """The lines whose text is still somebody's: not those up to a purge mark."""
        entries = self.entries.get(key, [])
        if self.status(key) == PURGED or self._end_gone(key):
            return []
        cleared = max((e.n for e in entries if e.line["purged_at"]), default=0)
        return [e for e in entries if e.n > cleared]

    def state_of(self, key: str) -> tuple[str, str | None]:
        """(LIVE, DELETED or PURGED, since when) of a key that is in no live table, also of a row that went with another.

        The date is for people to read: the earliest that the deletion in force names, and of a
        purged key the day of the purge, which is all its line keeps. LIVE: no line tells of it."""
        state, telling = self.status(key), [e for e in self.entries.get(key, ()) if e.n == self.top(key)]
        if state == LIVE:
            owners = [k for k, entries in self.entries.items() if self.status(k) == DELETED and any(key in e.content.keys() for e in entries if e.n == self.top(k))]
            if not owners:
                return LIVE, None
            state, telling = DELETED, [e for k in owners for e in self.entries[k] if e.n == self.top(k)]
        dates = [str(d) for e in telling if (d := e.line["deleted_at"] or e.line["purged_at"])]
        return state, min(dates, default=None)

    def newest(self) -> str:
        """The latest moment that a line names, "" when none does. The time of a deleted row is in no other table."""
        named = ("deleted_at", "restored_at", "moved_at", "purged_at", "created_at", "updated_at")
        return max((str(e.line[c]) for entries in self.entries.values() for e in entries for c in named if e.line[c]), default="")

    def keys(self) -> frozenset[str]:
        """The keys that nobody may see: deleted and purged ones."""
        return frozenset(key for key in self.entries if self.status(key) != LIVE)

    def holding(self, key: str) -> list[Entry]:
        """What a restore of the key reads: the newest count whose lines hold the row itself, and what came in after."""
        entries = self._kept(key)
        top = max((e.n for e in entries if e.content.holds(key)), default=0)
        return [e for e in entries if top and e.n >= top and e.content]

    def lost(self, rows: Rows) -> list[str]:
        """Keys that count as live and are in no live table while a line holds them: two branches disagreed.

        It is none when the row went in ordinary use: a tool took it, or an end of the relation is deleted."""
        there = {t: rows.by_key(t) for t in DELETABLE}
        away = self.keys()

        def went(key: str, table: str, pk: Pk) -> bool:
            last = [e for e in self.entries[key] if e.n == self.top(key)]
            return any(e.went for e in last) or any(format_row_key("node", (end,)) in away for end in parent_nodes(table, pk))

        return sorted(
            key for key in self.entries for table, pk in [parse_row_key(key)]
            if self.status(key) == LIVE and pk not in there[table] and self.holding(key) and not went(key, table, pk))

    def unclean(self) -> list[str]:
        """Keys with text that a purge had taken, which an older branch brought back."""
        return sorted(
            key for key, entries in self.entries.items()
            if any(e.left for e in entries)
            or any(e.line["purged_at"] for e in entries) and any(e.text and e not in self._kept(key) for e in entries))

    def revived(self, rows: Rows) -> list[str]:
        """Keys whose older text was purged while another branch, that did not know it, deleted or restored the row.

        Its text may be the purged one, and nothing says whether it is: only a person can. Another purge settles it."""
        found = []
        for key, entries in self.entries.items():
            table, pk = parse_row_key(key)
            state, marks = self.status(key), [e for e in entries if e.line["purged_at"]]
            there = state == LIVE and table in DELETABLE and rows.get(table, pk) is not None
            if state != PURGED and any(
                e.name not in mark.heard and mark.name not in e.heard
                for mark in marks for e in entries
                if e.content and e in self._kept(key) or there and e.line["restored_at"]
            ):
                found.append(key)
        return sorted(found)

    def rounds(self, key: str, live: Row | None = None) -> list[str]:
        """What a person should know who deletes or restores the key: other texts, and rounds of two branches."""
        kept, told = self._kept(key), []
        texts = {canonical_json({k: v for k, v in r.items() if k != "confidence"}) for e in kept for r in e.content.own(key)}
        if live is not None:
            older = texts - {canonical_json({k: v for k, v in live.items() if k != "confidence"})}
            if older:
                told.append(f"{len(older)} older text(s) of it are in earlier deletions; delete.py --purge {quoted(key)} takes them out{in_powershell(key)}")
        elif len(texts) > 1:
            last = next(e for e in reversed(self.holding(key)) if e.content.holds(key))
            when = str(last.line["moved_at"] or last.line["deleted_at"] or "")
            told.append(f"the lines hold {len(texts)} texts of it; the last one is taken, of {shown(when)}")
        for n in sorted({e.n for e in kept}):
            same = [e for e in kept if e.n == n and (n % 2 == 0 or e.line["moved_at"] is None) and not e.went]
            if len(same) > 1:
                told.append(f"two branches {'deleted' if n % 2 else 'restored'} it independently of each other (round {n})")
        return told

    def purged_keys(self) -> list[str]:
        """Keys as they stand in the lines of a purge. They are all that such a line says, and it says that for good."""
        return sorted({str(e.line["row_key"]) for entries in self.entries.values() for e in entries if e.line["purged_at"]})

    def held(self) -> Iterator[Held]:
        """Every text in the lines, as rows, line by line: what is deleted is still private and still in the file.

        Whoever looks for what may not be said looks here too. A reason is given as a row that a person wrote.
        What stands beside a purge mark is left out: it is nobody's any more, and the next write destroys it.
        """
        for key in self.entries:
            for entry in self._kept(key):
                rows = {t: list(items) for t, items in entry.content.rows.items()}
                if entry.line["reason"]:
                    rows.setdefault("node", []).append({**_REASON, "summary": entry.line["reason"]})
                if rows:
                    yield key, rows

    # -- new lines

    def _with(self, lines: Iterable[Line]) -> Deletions:
        return Deletions([*self.lines(), *lines], self.moves)

    def _line(self, key: str, n: int, content: Content | None = None, *, knows: bool = True, **said: Any) -> Line:
        """`knows`: whether who wrote the content knew of the purges of the key. A mark also names the restores it replaces."""
        heard = {m.name for m in self.moves}
        if knows:
            known = self.entries.get(key, ())
            heard |= {e.name for e in known if e.name and (e.line["purged_at"] or said.get("purged_at"))}
            heard |= {name for e in known if said.get("purged_at") and e.line["purged_at"] for name in e.heard}
        text = _worded(content).to_json() if content is not None else "{}"  # nobody can edit a line of a deletion
        if reason := said.get("reason"):
            said["reason"] = mask_values(reason, words=True)
        return {
            **dict.fromkeys(COLUMNS), "row_key": key, "n": n, "moves": canonical_json(sorted(heard)),
            "content": text if text != "{}" else None, **said}

    def _taken(self, key: str, n: int, content: Content, times: Times, applied: Sequence[str], **said: Any) -> Line:
        created, updated = times.get(key, UNKNOWN)
        hung = {k: times[k] for k in content.keys() if k in times and k != key}
        content = replace(content, times=hung, applied=list(applied) if content.rows else [])
        return self._line(key, n, content, created_at=created, updated_at=updated, **said)

    def masked(self) -> tuple[Deletions, int]:
        """The lines without a value, whoever wrote them, and how many said one."""
        lines, changed = [], 0
        for line in self.lines():
            content = Content.read(line["content"])
            made = _worded(content)
            reason = mask_values(line["reason"], words=True) if line["reason"] else line["reason"]
            if made.rows != content.rows or reason != line["reason"]:
                text = made.to_json()
                line, changed = {**line, "content": text if text != "{}" else None, "reason": reason}, changed + 1
            lines.append(line)
        return (Deletions(lines, self.moves) if changed else self), changed

    def delete(
        self, rows: Rows, keys: Collection[str], now: str, reason: str, times: Times | None = None, applied: Sequence[str] = (),
    ) -> tuple[Rows, Deletions]:
        """The rows without `keys`, and a new line for each. A key that two branches lost is settled as deleted."""
        there = {t: rows.by_key(t) for t in DELETABLE}
        for key in sorted(keys):
            table, pk = parse_row_key(key)
            if table not in there:
                raise ValueError(f"{key}: only a node, relation or term is deleted; what hangs on it goes with it")
            if self.status(key) != LIVE:
                raise ValueError(f"{key} is {self.status(key)} already")
            row = there[table].get(pk)
            if row is None and not self.holding(key):
                raise ValueError(f"row not found: {key}")
            if row is not None and table == "node" and row["type"] == GAP:
                raise ValueError(f"{key} is a gap of the map: it goes when it is filled or when its code is gone")
        left, found = take_out(rows, keys)
        return left, self._with(
            self._taken(key, self.top(key) + 1, found.get(key, Content()), times or {}, applied, deleted_at=now, reason=reason)
            for key in sorted(keys))

    def move_in(self, beside: Mapping[str, Content], now: str, times: Times | None = None, applied: Sequence[str] = ()) -> Deletions:
        """Takes in what `take_out` found beside the deletions. Beside a purge mark it goes for good, and so does old text."""
        lines = [
            self._taken(key, self.top(key), content, times or {}, applied, knows=False, moved_at=now)
            for key, content in sorted(beside.items()) if self.status(key) == DELETED]
        return self._emptied(self.unclean())._with(lines)

    def _line_of(self, entry: Entry) -> Line:
        if not entry.left:
            return entry.line
        heard = entry.heard | {m.name for m in self.moves}  # the content has the ids of now
        text = entry.content.to_json() if entry.content else None
        return {**entry.line, "row_key": entry.key, "content": text, "moves": canonical_json(sorted(heard))}

    def _emptied(self, keys: Collection[str], now: str | None = None) -> Deletions:
        """Each of `keys` without the text that a purge took. `now`: this is the purge, and takes all there is."""
        def left(key: str) -> list[Line]:
            marks, top = [str(e.line["purged_at"]) for e in self.entries[key] if e.line["purged_at"] and e.n % 2], self.top(key)
            if self.status(key) == PURGED or (at := now or self._end_gone(key)):
                n = top + 1 if marks and not top % 2 else top
                return [self._line(key, n, purged_at=min(marks) if marks else at)]
            kept = self._kept(key)
            return [self._line_of(e) for e in self.entries[key] if e in kept or not e.text]

        return Deletions([line for key, entries in self.entries.items() for line in (left(key) if key in keys else [e.line for e in entries])], self.moves)

    def purge(self, keys: Collection[str], now: str, revived: Collection[str] = ()) -> Deletions:
        """The text goes, the key stays. A deleted row is never shown, drawn or restored again; a live one stays as it is."""
        for key in sorted(keys):
            if self.status(key) == PURGED:
                raise ValueError(f"{key} is purged already")
            if not any(e.text for e in self._kept(key)) and key not in revived:
                raise ValueError(f"{key}: no deletion holds text of it; a live row is deleted first")
        # Older deletions of the parent can also hold this text.
        older, lines = [key for key in keys if parent_nodes(*parse_row_key(key)) and self.status(key) == LIVE], []
        for name, entries in self.entries.items():
            in_force = self.holding(name) if self.status(name) == DELETED else ()
            lines += [self._line_of(e if not older or name in older or e in in_force else self._without(e, older)) for e in entries]
        purged = Deletions(lines, self.moves)._emptied(keys, now)
        return purged._emptied(purged.unclean())

    def numbered(self) -> Iterator[tuple[str, Row, str | None]]:
        """Every row that a line holds, with its number; of two versions the later one comes last."""
        for key in sorted(self.entries):
            for entry in self.entries[key]:
                yield from entry.content.numbered()

    def with_uids(self, known: Callable[[str, Row], str | None]) -> Deletions:
        """The same, and in each line the numbers of the rows it took. `known`: the number of a row that was there until now."""
        lines = []
        for key in sorted(self.entries):
            for entry in self.entries[key]:
                uids = {k: {**v} for k, v in entry.content.uids.items()}
                for table, row, uid in entry.content.numbered():
                    if uid is not None or (uid := known(table, row)) is None:
                        continue
                    if table in ("evidence", "review"):
                        count = str(row["seq" if table == "evidence" else "round"])
                        owner = uids.setdefault(str(row["row_key"]), {})
                        owner[table] = {**owner.get(table, {}), count: uid}
                    else:
                        uids.setdefault(row_key_for_row(table, row), {})["row"] = uid
                same = uids == entry.content.uids
                lines.append(entry.line if same else {**entry.line, "content": replace(entry.content, uids=uids).to_json()})
        return Deletions(lines, self.moves)

    def with_who(self, before: Deletions, known: Callable[[str], Who]) -> Deletions:
        """The same, and in each line that `before` has not: which AI sessions wrote and reviewed the rows it took."""
        old, lines = {canonical_json(line) for line in before.lines()}, []
        for key in sorted(self.entries):
            for entry in self.entries[key]:
                new = canonical_json(entry.line) not in old
                who = {k: found for k in entry.content.keys() if k not in entry.content.who and (found := known(k)) != NOBODY} if new else {}
                merged_who = {**entry.content.who, **who} if who else entry.content.who
                lines.append({**entry.line, "content": replace(entry.content, who=merged_who).to_json()} if who else entry.line)
        return Deletions(lines, self.moves)

    def who_wrote(self, keys: Collection[str]) -> dict[str, Who]:
        """Row key -> who wrote and who reviewed it, of these keys and of what comes back with them."""
        return {k: who for key in sorted(keys) for entry in self.holding(key) for k, who in entry.content.who.items()}

    def gone_with(self, stored: Rows, rows: Rows, now: str) -> Deletions:
        """A restored row that this write takes away without a deletion of its own gets a line that says so.

        It has the count of the restore: a tool is no person, and any deletion of another branch counts for more."""
        before, after = ({t: r.by_key(t) for t in DELETABLE} for r in (stored, rows))
        went = [
            key for key in sorted(self.entries) for table, pk in [parse_row_key(key)]
            if self.status(key) == LIVE and pk in before[table] and pk not in after[table] and self.holding(key)
            and not any(e.went and e.n == self.top(key) for e in self.entries[key])]
        return self._with(self._line(key, self.top(key), moved_at=now) for key in went)

    def node_ids(self) -> set[str]:
        """Every node that a line names, in its key or in what it holds."""
        named = {pk for key, entries in self.entries.items() for k in (key, *(k for e in entries for k in e.content.keys())) for pk in [parse_row_key(k)]}
        return {str(part) for table, pk in named for part, what in zip(pk, _NAMED.get(table, "")) if what == "n"}

    def after_move(self, nodes: Mapping[str, str]) -> Deletions:
        """As the lines are read once a table of moved ids with `nodes` stands beside them."""
        return Deletions(self.lines(), [*self.moves, Move("the move of now", dict(nodes), frozenset(m.name for m in self.moves))])

    def restore(self, rows: Rows, keys: Collection[str], now: str, pack: Pack, upgrade: Upgrade, check: Callable[[Rows], list[str]]) -> Restored:
        """All of `keys` together or none (`RestoreError`). `rows` are the live ones, without what is deleted; `check` tells the faults of rows."""
        back = _PutBack(self, rows, frozenset(keys), pack, upgrade, now, check)
        after = back.run()
        lines = [
            self._line(key, self.top(key) + 2 - self.top(key) % 2, restored_at=now) for key in sorted(keys)]
        return Restored(after, self._with(lines), back.times, tuple(sorted(back.came)), dict(sorted(back.behind.items())))


def not_deleted(rows: Rows, deletions: Deletions, by_hand: Collection[tuple[str, tuple[Any, ...]]]) -> Rows:
    """`rows` without what is or hangs on a deleted key: a tool draws it in vain, a person is told."""
    left, dropped = take_out(rows, deletions.keys())
    # Evidence and a review are written for the row whose key they begin with.
    written = {str(pk[0]) if table in ("evidence", "review") else format_row_key(table, pk) for table, pk in by_hand}
    for key, content in sorted(dropped.items()):
        if written.isdisjoint([*content.keys(), *(str(r["row_key"]) for t in ("evidence", "review") for r in content.rows.get(t, ()))]):
            continue
        if deletions.status(key) == PURGED:
            raise ValueError(f"{key} was deleted for good (delete.py --purge); nothing on it can be written")
        since = max(str(e.line["deleted_at"] or "") for e in deletions.entries[key])
        raise ValueError(f"{key} was deleted at {shown(since)}; bring it back first{in_powershell(key)}: uv run scripts/restore.py {quoted(key)}")
    return left


# ---- what comes back ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Restored:
    rows: Rows
    deletions: Deletions
    times: dict[str, tuple[str | None, str | None]]
    came: tuple[str, ...]  # row keys that are live again
    behind: dict[str, str]  # row key that stays in its line -> why


def _add_numbered(known: list[Row], rows: Iterable[Row], column: str) -> None:
    """Joins evidence or reviews of one row; of two with one number the second gets the next free one."""
    for row in sorted(rows, key=lambda r: int(r[column])):
        if row not in known:
            used = {int(r[column]) for r in known}
            known.append({**row, column: max(used) + 1} if int(row[column]) in used else row)


class _PutBack:
    """Brings the rows of some deletions back among the live ones, as far as they still fit."""

    def __init__(self, deletions: Deletions, live: Rows, keys: frozenset[str], pack: Pack, upgrade: Upgrade, now: str, check: Callable[[Rows], list[str]]) -> None:
        self.deletions, self.live, self.keys, self.pack, self.now, self.check = deletions, live, keys, pack, now, check
        self.there = {t: live.by_key(t) for t in ("source", *DELETABLE, "chunk", "concept")}
        self.rows: dict[str, dict[Pk, Row]] = {}
        self.proof: dict[str, list[Row]] = {}
        self.review: dict[str, list[Row]] = {}
        self.filled: dict[str, str] = {}
        self.times: dict[str, tuple[str | None, str | None]] = {}
        self.came: set[str] = set()
        self.behind: dict[str, str] = {}
        self.need: set[str] = set()
        for key in sorted(keys):
            self._may_come(key)
            for entry in deletions.holding(key):
                self._read(entry, upgrade)

    def _may_come(self, key: str) -> None:
        table, pk = parse_row_key(key)
        if self.deletions.status(key) == PURGED:
            raise RestoreError(f"{key} was purged; nothing restores it")
        if table in DELETABLE and pk in self.there[table]:
            raise RestoreError(f"{key} is there already")
        if self.deletions.holding(key):
            return
        now = sorted({e.key for entries in self.deletions.entries.values() for e in entries if e.line["row_key"] == key})
        raise RestoreError(f"{key} is {now[0]} now" if now else f"no deletion holds {key}")

    def _read(self, entry: Entry, upgrade: Upgrade) -> None:
        """A later version of a row brings its own evidence. Reviews are joined: no refutation is lost."""
        rows = upgrade(Rows(entry.content.rows), entry.content.applied)
        for table in (t for t in TABLE_ORDER if t in REVIEWABLE_TABLES):
            for row in rows.table(table):
                self.rows.setdefault(table, {})[_pk(table, row)] = row
                self.proof.pop(row_key_for_row(table, row), None)
        for table, column, of in (("evidence", "seq", self.proof), ("review", "round", self.review)):
            by_key: dict[str, list[Row]] = {}
            for row in rows.table(table):
                by_key.setdefault(str(row["row_key"]), []).append(row)
            for key, items in by_key.items():
                _add_numbered(of.setdefault(key, []), items, column)
        self.filled |= entry.content.filled
        self.times |= entry.content.times
        if entry.content.holds(entry.key):
            self.times[entry.key] = (entry.line["created_at"], entry.line["updated_at"])
        before = Rows(entry.content.rows)
        for table in self.rows:  # a step of the pack is a change
            there = before.by_key(table)
            for row in rows.table(table):
                if row != there.get(row_pk_tuple(table, row)) and (key := row_key_for_row(table, row)) in self.times:
                    self.times[key] = (self.times[key][0], self.now)

    # -- the fit

    def _node(self, node: str) -> str:
        """Why this node is not there ("" = it is). One that another deletion holds is asked for."""
        if (node,) in self.there["node"] or (node,) in self.rows.get("node", {}):
            return ""
        if self.deletions.holding(f"node:{node}"):
            self.need.add(f"node:{node}")
        return f"{node} is gone"

    def _concept(self, concept: str) -> str:
        if (concept,) in self.there["concept"] or (concept,) in self.rows.get("concept", {}):
            return ""
        return (self._node(concept[len(OWN_WORDS):]) if concept.startswith(OWN_WORDS) else "") or f"the concept {concept} is gone"

    def _ends(self, table: str, pk: Pk) -> str:
        if table == "chunk_node" and (pk[0],) not in self.there["chunk"]:
            return f"the text {pk[0]} is gone"
        if table in ("node", "concept"):
            return ""
        check = {"n": self._node, "c": self._concept}
        return next((why for what, part in zip(_NAMED[table], pk, strict=True) if what in check and (why := check[what](part))), "")

    def _why_not(self, table: str, pk: Pk, key: str) -> str:
        if key not in self.keys and self.deletions.status(key) != LIVE:
            return f"it is {self.deletions.status(key)} itself"
        if is_calculated(self.pack, table, self.rows[table][pk]):
            return "groups are calculated: scripts/group.py puts it back if it still belongs there"
        if why := self._ends(table, pk):
            return why
        proof = self.proof.get(key, [])
        if proof and not any((str(e["source"]),) in self.there["source"] for e in proof):
            return f"the source {proof[0]['source']} is gone"
        for gap in (g for g, by in self.filled.items() if by == key):
            row = self.there["node"].get((gap,)) or self.rows.get("node", {}).get((gap,))
            if row is None or attrs_of(row).get("state") != OPEN:
                return f"the gap {gap} is gone or filled otherwise"
        return ""

    def _leave_what_does_not_fit(self) -> None:
        again = True
        while again:  # what is left behind can be the end of another row
            again = False
            for table, items in self.rows.items():
                for pk in list(items):
                    key = format_row_key(table, pk)
                    if why := self._why_not(table, pk, key):
                        self.behind[key], again = why, True
                        del items[pk]
        if self.need:
            raise RestoreError(f"add to the command: {' '.join(sorted(self.need))}")
        for key in sorted(self.keys & self.behind.keys()):
            raise RestoreError(f"{key} does not fit any more: {self.behind[key]}")
        # Without its relation a replaced decision would be in force beside its successor, unsaid.
        replaces = {rel for rel, spec in self.pack.rels.items() if spec.role == REPLACES}
        for key, why in sorted(self.behind.items()):
            table, pk = parse_row_key(key)
            if table == "edge" and pk[1] in replaces and not self._node(pk[0]) and not self._node(pk[2]):
                raise RestoreError(f"{key} does not fit any more, and without it both decisions would be in force: {why}")

    def run(self) -> Rows:
        self._leave_what_does_not_fit()
        new: dict[str, list[Row]] = {}
        for table, items in self.rows.items():
            there = self.live.by_key(table)
            for pk, row in items.items():
                if pk not in there:  # what is live by now stays as it is
                    new.setdefault(table, []).append({**row, "confidence": "heuristic"})
                    self.came.add(format_row_key(table, pk))
        for key in sorted(self.came):
            for row in self.proof.get(key, ()):
                if (str(row["source"]),) in self.there["source"]:
                    new.setdefault("evidence", []).append(row)
                else:
                    self.behind[f"evidence {row['seq']} of {key}"] = f"the source {row['source']} is gone"
            # What was passed before a deletion is not passed now: the row is read anew. A refutation still says why.
            new.setdefault("review", []).extend(r for r in self.review.get(key, ()) if r["verdict"] != "pass")
        self.times = {k: v for k, v in self.times.items() if k in self.came}
        after = self.live.copy()
        for table, rows in new.items():
            if rows:
                after.set_table(table, [*after.table(table), *rows])
        self._settle_gaps(after)
        known = set(self.check(self.live))
        if wrong := [e for e in self.check(after) if e not in known]:
            raise RestoreError(f"it does not fit any more: {wrong[0]}")
        return after

    def _settle_gaps(self, after: Rows) -> None:
        """A gap is filled again by the row that came back; one that came back without its row is open."""
        there = {row_key_for_row(t, r) for t in ("node", "edge") for r in after.table(t)}
        nodes, changed = [], False
        for node in after.table("node"):
            if node["type"] == GAP:
                gap, key = attrs_of(node), row_key_for_row("node", node)
                state = gap.get("state")
                if self.filled.get(str(node["id"])) in self.came:
                    state = FILLED
                elif key in self.came and state == FILLED and gap.get("filled_by") not in there:
                    state = OPEN
                if state != gap.get("state"):
                    node, changed = {**node, "attrs_json": canonical_json({**gap, "state": state})}, True
            nodes.append(node)
        if changed:
            after.set_table("node", nodes)
