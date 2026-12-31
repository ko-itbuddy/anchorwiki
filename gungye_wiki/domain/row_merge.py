"""Two branches of one knowledge base joined row by row: what one side changed is taken, what both changed differently is asked.

A row is the same one by its name; a piece of evidence and a review by its number, for two branches give one count to different ones.
A question is about a row with its evidence, by the key of that row, and the answer to it names a side: the row is taken whole, as that side
has it. A row that only names it, such as a relation or the link of a passage, is a row of its own. Reviews of both sides stay, for each says
by its hash which text it is about.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from gungye_wiki.domain.alignment import OWN_WORDS
from gungye_wiki.domain.model import SIDE_SPECS, TABLE_ORDER, DumpState, Rows, canonical_json, local_columns, row_pk_tuple
from gungye_wiki.domain.removal import Deletions, take_out
from gungye_wiki.domain.passage_time import passage_lines
from gungye_wiki.domain.row_hash import compute_row_sha256, content_key, key_as_said
from gungye_wiki.domain.row_time import SINCE, TIMED_TABLES, by_key, settle, times_of
from gungye_wiki.domain.row_uids import NUMBERED, key_of, older, one_row_each, settle_lines, told_as
from gungye_wiki.domain.stale_note import note_lines
from gungye_wiki.domain.stored_tables import NAMED, REFERENCES
from gungye_wiki.domain.writer_rules import GAP

OURS, THEIRS = "ours", "theirs"
SIDES = (OURS, THEIRS)
GONE, NOTE, TIME = "deleted_row", "note", "row_time"
_BESIDE = {GONE: "the deletion of", NOTE: "the note about", TIME: "the time of"}

Row = dict[str, Any]
Ident = tuple[Any, ...]
Pk = tuple[Any, ...]
Held = tuple[Row, int]  # a row and its number
Table = dict[Ident, Held]


@dataclass(frozen=True)
class Side:
    """All rows of one commit, those too that a deletion hides."""

    rows: Mapping[str, Table]
    lines: Mapping[str, list[Row]]  # of the tables beside the rows
    deletions: Deletions


@dataclass(frozen=True)
class Part:
    """One row that the two sides have differently; None: that side does not have it."""

    what: str
    ours: Row | None
    theirs: Row | None

    def differing(self) -> list[str]:
        """The columns in which they differ; of a row that one side does not have, all that say something."""
        some = self.ours or self.theirs or {}
        if self.ours is None or self.theirs is None:
            return [column for column, value in some.items() if value not in (None, "", "{}")]
        return [column for column in {**self.ours, **self.theirs} if self.ours.get(column) != self.theirs.get(column)]


@dataclass(frozen=True)
class Joined:
    """`rows` and `lines` are whole only where nothing is `open`. `asked`: every key that a question was about, answered or not.
    `left`: what one side wrote and no reader sees now, because of an answer or beside a deletion."""

    rows: dict[str, list[Held]]
    lines: dict[str, list[Row]]
    open: dict[str, list[Part]]
    asked: frozenset[str]
    left: list[str]


def side_of(state: DumpState, dump_format: str) -> Side:
    """`dump_format`: the one that is written. A column that its files do not have is no difference."""
    rows: dict[str, Table] = {}
    for table in TABLE_ORDER:
        left_out = dict.fromkeys(local_columns(dump_format, table))
        hidden = [row for content in state.beside.values() for row in content.rows.get(table, ())]
        rows[table] = {}
        for row in (*state.rows.table(table), *hidden):
            uid = state.uids[key_of(table, row)]
            rows[table][(uid,) if table in NUMBERED else row_pk_tuple(table, row)] = ({**row, **left_out}, uid)
    deletions = state.deletions or Deletions(())
    lines = {GONE: deletions.lines(), NOTE: note_lines(state.notes), TIME: [line for some in state.times.values() for line in some]}
    return Side(rows, lines, deletions)


def _owner(table: str, row: Row) -> str:
    """The key that a question about this row goes by, or that this line beside the rows tells of."""
    if table in _BESIDE:
        return str(row["subject"] if table == NOTE else row["row_key"])
    return str(row["row_key"]) if table in NUMBERED else key_as_said(table, row)


def _named_by(table: str, row: Row) -> Iterator[str]:
    """The keys of the rows that this one cannot be without."""
    for column, (kind, _) in REFERENCES.get(table, {}).items():
        if row[column] is not None:
            yield str(row[column]) if kind == "item" else f"{kind}:{row[column]}"


def _keys_in(rows: Mapping[str, Iterable[Row]]) -> set[str]:
    """What the rows that are there can be named by."""
    return {key_as_said(table, row) for table in {*TIMED_TABLES, *NAMED} for row in rows.get(table, ())}


def _three_way(bases: Sequence[Side], ours: Side, theirs: Side, table: str) -> list[Row]:
    """The lines of a table beside the rows, as git joins them: new ones of both sides, and none that a side has taken away."""
    base, one, two = ({canonical_json(line): line for side in sides for line in side.lines[table]} for sides in (bases, [ours], [theirs]))
    return [line for said, line in {**one, **two}.items() if said in one and said in two or said not in base]


@dataclass
class _Join:
    bases: Sequence[Side]
    sides: Mapping[str, Side]
    chosen: Mapping[str, str]
    rows: dict[str, Table] = field(default_factory=lambda: {table: {} for table in TABLE_ORDER})
    open: dict[str, list[Part]] = field(default_factory=dict)
    asked: set[str] = field(default_factory=set)
    left: set[str] = field(default_factory=set)  # keys that went along with a row whose deletion was chosen
    back: set[tuple[str, Ident]] = field(default_factory=set)  # rows that came back along with a row that was chosen
    hidden: frozenset[str] = frozenset()
    again: list[tuple[str, str]] = field(default_factory=list)  # (key, side): a row that was chosen, and the other side has none

    def __post_init__(self) -> None:
        self.known = {side: _keys_in({table: _rows_in(held) for table, held in self.sides[side].rows.items()}) for side in SIDES}

    # Row by row

    def put(self, table: str, held: Held) -> None:
        self.rows[table][_place(table, held)] = held

    def ask(self, key: str, part: Part) -> str | None:
        """The side that was chosen; None: nobody has said it yet."""
        self.asked.add(key)
        if (side := self.chosen.get(key)) is None and part not in self.open.setdefault(key, []):
            self.open[key].append(part)
        return side

    def table(self, table: str) -> None:
        ours, theirs = self.sides[OURS].rows[table], self.sides[THEIRS].rows[table]
        for ident in {**ours, **theirs}:
            one, two = ours.get(ident), theirs.get(ident)
            before = [base.rows[table].get(ident) for base in self.bases] or [None]
            found = [_decided(table, base, one, two) for base in before]
            if found[0] is not None and all(answer == found[0] for answer in found):
                for held in found[0]:
                    self.put(table, held)
                continue
            self.decide(table, before[0], one, two)

    def decide(self, table: str, base: Held | None, one: Held | None, two: Held | None) -> None:
        owners = [_owner(table, held[0]) for held in (one, two) if held]
        key = owners[0] if len(set(owners)) == 1 or base is None else _owner(table, base[0])
        what = f"{table} {base[0][NUMBERED[table]] if base else ''}".strip() if table in NUMBERED else table
        side = self.ask(key, Part(what, one and one[0], two and two[0]))
        held = one if side == OURS else two
        if side and held is None and key in self.hidden:  # it goes into the deletion, from where it can come back
            held = one or two
        elif side and (one is None or two is None) and table not in NUMBERED:
            self.again.append((key, side))
        if side and held:
            self.put(table, held)

    # A row that both sides have is taken whole

    def in_both(self, keys: Iterable[str]) -> set[str]:
        return {key for key in keys if key in self.known[OURS] and key in self.known[THEIRS] and key not in self.hidden}

    def show_whole(self) -> None:
        """What else the two sides have differently of an open row: the answer is about that too."""
        keys = self.in_both(self.open)
        for table in TABLE_ORDER if keys else ():
            if table == "review":
                continue
            ours, theirs = (self.sides[side].rows[table] for side in SIDES)
            for ident in {**ours, **theirs}:
                one, two = (held and held[0] for held in (ours.get(ident), theirs.get(ident)))
                key = _owner(table, one or two or {})
                if key in keys and one != two and not any((part.ours, part.theirs) == (one, two) for part in self.open[key]):
                    count = f" {(one or two or {})[NUMBERED[table]]}" if table in NUMBERED else ""
                    self.open[key].append(Part(table + count, one, two))

    def take_whole(self) -> None:
        keys = {key: self.chosen[key] for key in self.in_both(self.asked & self.chosen.keys())}
        for table in TABLE_ORDER if keys else ():
            if table == "review":
                continue
            self.rows[table] = {ident: held for ident, held in self.rows[table].items() if _owner(table, held[0]) not in keys}
            for side in SIDES:
                for held in self.sides[side].rows[table].values():
                    if keys.get(_owner(table, held[0])) == side:
                        self.put(table, held)
        for key, side in keys.items():
            self.order_reviews(key, side)

    def order_reviews(self, key: str, side: str) -> None:
        """The last review is the one that counts. Those that the other side wrote about another text go before the last one of this side."""
        table = key.partition(":")[0]
        own = {_says("review", row) for row in _rows_in(self.sides[side].rows["review"]) if row["row_key"] == key}
        held = [review for review in self.rows["review"].values() if review[0]["row_key"] == key]
        if not own or len(held) == len(own):
            return
        row = next(row for row in _rows_in(self.rows[table]) if key_as_said(table, row) == key)
        said = compute_row_sha256(table, row, [proof for proof in _rows_in(self.rows["evidence"]) if proof["row_key"] == key])
        settled = list(zip(*settle_lines("review", [row for row, _ in held], [uid for _, uid in held]), strict=True))
        other = [review for review in settled if _says("review", review[0]) not in own and review[0]["row_sha256"] != said]
        rest = [review for review in settled if review not in other]
        last = max(at for at, (review, _) in enumerate(rest) if _says("review", review) in own)
        for (review, uid), (at_place, _) in zip((*rest[:last], *other, *rest[last:]), settled, strict=True):
            self.put("review", ({**review, "round": at_place["round"]}, uid))

    # What is named and not there

    def missing(self) -> list[tuple[str, Row, str]]:
        """(table, row, the key that it names) where one side alone still has the row of that key, and the join has not."""
        visible = take_out(Rows.in_order({table: _rows_in(held) for table, held in self.rows.items()}), self.hidden)[0].to_dict()
        there = _keys_in(visible)
        gone = (self.known[OURS] ^ self.known[THEIRS]) - there
        return [(table, row, key) for table, items in visible.items() for row in items for key in _named_by(table, row) if key in gone]

    def settle_missing(self) -> None:
        """A row that is new or changed on one side names one that the other side has taken away: that is a question about the second.
        All that a row names is asked before the row goes, or an answer about the others would be one to no question."""
        done, brought = True, set[str]()
        while done:
            done, answers = False, []
            for table, row, key in self.missing():
                ident = next(ident for ident, (held, _) in self.rows[table].items() if held == row)
                alive, other = (OURS, THEIRS) if key in self.known[OURS] else (THEIRS, OURS)
                along = (table, ident) in self.back or key in self.left
                answers.append((table, ident, key, alive, other if along else self.ask(key, _part_of_missing(alive, table, row, key))))
            for table, ident, key, alive, side in answers:
                if side == alive and key not in brought:
                    done = True
                    brought.add(key)
                    self.bring_back(key, alive)
                elif side and side != alive and ident in self.rows[table]:
                    done = True
                    self.left.add(_owner(table, self.rows[table].pop(ident)[0]))

    # What a line of the other side tells is deleted

    def wrote(self, side: str) -> dict[str, dict[Pk, tuple[Ident, Row]]]:
        """Table -> the rows that are new or changed on this side: primary key -> (its place in the side, the row)."""
        def fresh(table: str, ident: Ident, held: Held) -> bool:
            return any(_decided(table, base, held, None) != [] for base in [base.rows[table].get(ident) for base in self.bases] or [None])

        return {table: {row_pk_tuple(table, held[0]): (ident, held[0]) for ident, held in items.items() if fresh(table, ident, held)}
                for table, items in self.sides[side].rows.items()}

    def ask_deleted(self, dead: Collection[str]) -> None:
        """A row that is new or changed on one side is or hangs on one of `dead`, which the other side alone has deleted: a question about
        that one, as above. A review by itself is none: it stays with the deletion, and a restore brings it back."""
        for alive in SIDES:
            wrote, gaps = self.wrote(alive), [row for row in _rows_in(self.sides[alive].rows["node"]) if row["type"] == GAP]
            keys = frozenset(dead) - self.sides[alive].deletions.keys()
            for key, table, row in _hanging({table: [row for _, row in items.values()] for table, items in wrote.items()}, gaps, keys):
                if table != "review":
                    self.ask_about_deleted(key, alive, table, row)

    def ask_about_deleted(self, key: str, alive: str, table: str, row: Row) -> None:
        own = table not in NUMBERED and _owner(table, row) == key
        if own and key in self.asked:
            return
        if key not in self.chosen and self.chosen.get(_owner(table, row), alive) != alive:  # it goes itself, so nothing is open about the other one
            self.asked.add(key)
        elif self.ask(key, _part(alive, table, row) if own else _part_of_missing(alive, table, row, key)) == alive:
            self.again.append((key, alive))

    def bring_back(self, key: str, alive: str) -> None:
        """The row with all that hung on it on the side that still has it, as far as the join lacks it."""
        kind, _, name = key.partition(":")
        keys, more = {key} | ({f"concept:{OWN_WORDS}{name}"} if kind == "node" else set()), True
        while more:
            more = False
            for table, items in self.sides[alive].rows.items():
                for held in items.values():
                    own, ident = _owner(table, held[0]), _place(table, held)
                    wanted = table not in NUMBERED and own in keys or not keys.isdisjoint(_named_by(table, held[0]))
                    if not wanted or ident in self.rows[table] or self.chosen.get(own, alive) != alive:  # or it was answered by itself
                        continue
                    more, self.rows[table][ident] = True, held
                    if table in NUMBERED or own != key:
                        self.back.add((table, ident))
                    keys.add(own)


def _rows_in(held: Table) -> list[Row]:
    return [row for row, _ in held.values()]


def _hanging(rows: Mapping[str, list[Row]], gaps: list[Row], keys: Collection[str]) -> Iterator[tuple[str, str, Row]]:
    """(key, table, row) for every one of `keys` that a row is or hangs on: a relation has two ends. `gaps`: what hangs on such a node hangs
    on the one that it starts from."""
    if not keys or not any(rows.values()):
        return
    own = {table: {row_pk_tuple(table, row) for row in items} for table, items in rows.items()}
    more = [gap for gap in gaps if row_pk_tuple("node", gap) not in own.get("node", ())]
    for key, content in take_out(Rows({**rows, "node": [*rows.get("node", ()), *more]}), keys)[1].items():
        found = {table: [row for row in some if row_pk_tuple(table, row) in own.get(table, ())] for table, some in content.rows.items()}
        yield from ((key, table, row) for table, some in found.items() for row in some)
        yield from _hanging(found, gaps, frozenset(keys) - {key})


def _place(table: str, held: Held) -> Ident:
    """Where a row stands in the join: one number can be there twice while a renamed row and its older self are both there."""
    return (str(held[0]["row_key"]), held[1]) if table in NUMBERED else row_pk_tuple(table, held[0])


def _part(alive: str, what: str, row: Row) -> Part:
    return Part(what, row if alive == OURS else None, row if alive == THEIRS else None)


def _part_of_missing(alive: str, table: str, row: Row, key: str) -> Part:
    if table not in NUMBERED:
        return _part(alive, f"{key_as_said(table, row)}, which names it", row)
    of = "" if row["row_key"] == key else f" of {row['row_key']}"
    return _part(alive, f"{table} {row[NUMBERED[table]]}{of}, which hangs on it", row)


def _says(table: str, row: Row) -> Ident:
    """The same for one row in two places: evidence and reviews go by what they say, for their count and number can change."""
    if table == "evidence":
        return str(row["row_key"]), content_key(table, row)
    return (canonical_json({**row, "round": 0}),) if table == "review" else row_pk_tuple(table, row)


def _left_out(work: _Join, rows: Mapping[str, Sequence[Held]], hidden: Collection[str]) -> list[str]:
    """What one side wrote and nobody sees in the joined rows."""
    joined = Rows({table: [row for row, _ in held] for table, held in rows.items()})
    seen, kept = take_out(joined, hidden)
    shown = {table: {_says(table, row) for row in seen.table(table)} for table in TABLE_ORDER}
    with_key = {(table, _says(table, row)): key for key, content in kept.items() for table, some in content.rows.items() for row in some}
    found = []
    for side in SIDES:
        for table, wrote in work.wrote(side).items():
            for _, row in wrote.values():
                if (says := _says(table, row)) not in shown[table]:
                    key = with_key.get((table, says))
                    found.append(f"{name_in(table, row)}, which {side} wrote" + (f": it stays with the deletion of {key}" if key else ""))
    return found


def _decided(table: str, base: Held | None, one: Held | None, two: Held | None) -> list[Held] | None:
    """The rows that take the place of these three; None: only a person can say it."""
    was, ours, theirs = (held and held[0] for held in (base, one, two))
    if one and two:
        if ours == theirs or {ours == was, theirs == was} == {False}:
            return _one_of_both(table, one, two)
        return [two if ours == was else one]
    left = one or two
    assert left is not None
    if base is None:
        return [left]
    same = left[0] == was or table == "evidence" and content_key(table, left[0]) == content_key(table, base[0])  # only its place has moved
    return [] if same else None


def _one_of_both(table: str, one: Held, two: Held) -> list[Held] | None:
    """What two lines of one row come to after a merge today, without a word from anybody."""
    if table == "schema_migration" and {**one[0], "applied_at": ""} == {**two[0], "applied_at": ""}:  # both took the same step of the pack
        return [(min(one[0], two[0], key=lambda row: str(row["applied_at"])), older(table, one[0], [one[1], two[1]]))]
    try:
        rows, uids = settle_lines(table, [one[0], two[0]], [one[1], two[1]])
    except ValueError:
        return None
    if len(rows) == 1 or (table in NUMBERED and one[0]["row_key"] != two[0]["row_key"] and len(rows) == 2):
        return list(zip(rows, uids, strict=True))
    return None


def _lines_of_deletions(bases: Sequence[Side], sides: Mapping[str, Side], chosen: Mapping[str, str]) -> list[Row]:
    """Where a side was chosen that still has the row, the deletion of the other one goes."""
    lines = _three_way(bases, sides[OURS], sides[THEIRS], GONE)
    moves = sides[OURS].deletions.moves
    dead = Deletions(lines, moves).keys()
    for key, side in chosen.items():
        own = sides[side].deletions
        if key in dead and key not in own.keys():
            others = {canonical_json(entry.line) for entry in Deletions(lines, moves).entries[key]}
            lines = [line for line in lines if canonical_json(line) not in others] + [entry.line for entry in own.entries.get(key, ())]
    return lines


def _times(lines: list[Row], rows: Mapping[str, Sequence[Held]]) -> list[Row]:
    """One line for each row that has a time. A time belongs to the content that it names, so the lines of both sides are asked: that of a
    row that comes back is among them. The passages keep their days."""
    held = by_key(lines)
    settled = times_of(Rows({table: [row for row, _ in items] for table, items in rows.items()}), held)
    if SINCE in held:
        settled[SINCE] = settle(SINCE, held[SINCE], None)
    passages = [row for row, _ in rows.get("chunk", ())]
    settled |= passage_lines(passages, passages, held, "")
    return [settled[key] for key in sorted(settled)]


def join(bases: Sequence[Side], ours: Side, theirs: Side, chosen: Mapping[str, str]) -> Joined:
    """`bases`: the commits that both sides come from. Where two of them disagree about a row, it is asked. `chosen`: the key of a row ->
    the side that holds for what is open about it."""
    sides, moves = {OURS: ours, THEIRS: theirs}, ours.deletions.moves
    lines = {GONE: _lines_of_deletions(bases, sides, chosen), NOTE: _three_way(bases, ours, theirs, NOTE)}
    work = _Join(bases, sides, chosen, hidden=Deletions(lines[GONE], moves).keys())
    for table in TABLE_ORDER:
        work.table(table)
    work.take_whole()
    work.ask_deleted(Deletions(_three_way(bases, ours, theirs, GONE), moves).keys())
    for key, side in work.again:
        work.bring_back(key, side)
    work.settle_missing()
    work.show_whole()
    rows = {}
    for table, held in work.rows.items():
        settled = settle_lines(table, [row for row, _ in held.values()], [uid for _, uid in held.values()])
        rows[table] = sorted(zip(*settled, strict=True), key=lambda x: row_pk_tuple(table, x[0]))
    raw_rows = {table: [r for r, _ in held] for table, held in rows.items()}
    raw_uids = {table: [u for _, u in held] for table, held in rows.items()}
    if one_row_each(raw_rows, raw_uids):
        rows = {
            table: sorted(zip(raw_rows[table], raw_uids[table], strict=True), key=lambda x: row_pk_tuple(table, x[0]))
            for table in TABLE_ORDER
        }
    lines[TIME] = _times([line for side in (ours, theirs) for line in side.lines[TIME]], rows)
    left = [] if work.open else _left_out(work, rows, work.hidden)
    return Joined(rows, lines, dict(sorted(work.open.items())), frozenset(work.asked), left)


def differences(ours: Side, joined: Joined) -> Iterator[tuple[str, int, int, int, int]]:
    """(table, its rows, how many are new, changed and gone against `ours`) for every table that differs, as a reader sees them."""
    def seen(tables: Mapping[str, Iterable[Held]], hidden: Collection[str]) -> Rows:
        return take_out(Rows({table: [row for row, _ in held] for table, held in tables.items()}), hidden)[0]

    before = seen({table: held.values() for table, held in ours.rows.items()}, ours.deletions.keys())
    after = seen(joined.rows, Deletions(joined.lines[GONE], ours.deletions.moves).keys())
    for table in TABLE_ORDER:
        had, now = before.by_key(table), after.by_key(table)
        counts = len(now.keys() - had.keys()), sum(had[key] != now[key] for key in had.keys() & now.keys()), len(had.keys() - now.keys())
        if any(counts):
            yield table, len(now), *counts


def name_in(table: str, row: Row) -> str:
    """How a person is told of a row, or of a line beside the rows."""
    return f"{_BESIDE[table]} {_owner(table, row)}" if table in _BESIDE else told_as(key_of(table, row))


def written(before: Side, now: Side, tables: Collection[str]) -> list[str]:
    """What `now` has otherwise than `before` in these tables, and in which way. The time of a row that is named goes without saying."""
    def said(side: Side, table: str) -> dict[str, tuple[str, set[str]]]:
        rows = _rows_in(side.rows[table]) if table in side.rows else side.lines[table]
        if table == TIME:
            rows = _times(list(rows), {of: list(held.values()) for of, held in side.rows.items()})
        found: dict[str, tuple[str, set[str]]] = {}
        for row in rows:
            found.setdefault(name_in(table, row), (_owner(table, row), set()))[1].add(canonical_json(row))
        return found

    told, owners = [], set()
    for table in sorted(tables, key=lambda table: table == TIME):
        had, has = said(before, table), said(now, table)
        for name in sorted({**had, **has}):
            owner = (has.get(name) or had[name])[0]
            if had.get(name) != has.get(name) and not (table == TIME and owner in owners):
                owners.add(owner)
                told.append(f"{name} ({'new' if name not in had else 'gone' if name not in has else 'changed'})")
    return told


def unknown_answers(joined: Joined, chosen: Collection[str]) -> list[str]:
    """The keys of answers that no question was about."""
    return sorted(set(chosen) - joined.asked)


assert set(SIDE_SPECS) == {GONE, NOTE, TIME}, "a table beside the rows is not joined here"
