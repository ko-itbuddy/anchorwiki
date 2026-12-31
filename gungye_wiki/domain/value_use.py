"""What becomes of one value when it is empty: the words for it, and the logic that finds them.

The rule above all: a word is used only when it was proved. `Truth` keeps two sets, because "this row stays out"
and "this row goes through" need proof from opposite sides: what a condition may be, and what it can surely be.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gungye_wiki.domain.db_schema import Column, TableKey, TableName
    from gungye_wiki.domain.table_access import Spot

RULES = "3"  # another number when a statement would get another word: then the sources are read again
USES_VALUE, SETS_VALUE = "uses_value", "sets_value"
SAME_VALUE = "same_value"  # what one program sends as src the other reads as dst
VALUE_RELS = frozenset({USES_VALUE, SETS_VALUE})

REFUSED = "refused"  # the statement fails, nothing is stored
FIELD_LEFT_OUT = "field-left-out"
PASSED_ON = "passed-on"  # it arrives empty
REPLACED = "replaced"  # something that is never empty arrives in its place
ROW_LEFT_OUT = "row-left-out"  # the result is the same as if that row were not there
NOT_COUNTED = "not-counted"  # the row counts, this value of it does not
FAILS = "fails"
UNCONFIRMED = "unconfirmed"
DIFFERS = "differs"  # decided in every place, and not the same everywhere
IF_EMPTY = (REFUSED, FIELD_LEFT_OUT, PASSED_ON, REPLACED, ROW_LEFT_OUT, NOT_COUNTED, FAILS, UNCONFIRMED, DIFFERS)


def together(words: Iterable[str]) -> str:
    """One word for several places. A place that is not decided leaves the whole undecided."""
    found = set(words)
    if len(found) == 1:
        return found.pop()
    return UNCONFIRMED if not found or UNCONFIRMED in found else DIFFERS


@dataclass(frozen=True)
class ColumnOf:
    table: TableName  # as the statement writes it
    column: str


@dataclass(frozen=True)
class ValueStep:
    """`source` goes to `target`, or out of the statement as `output`; neither: it only decides which rows are taken.

    The word is about the rows that the statement takes: that its other conditions let some rows through is not checked.
    Without a source the value comes from the program or is written in the statement; `if_empty` then says what the
    target gets when the program gives nothing."""

    source: ColumnOf | None
    target: ColumnOf | None
    output: str
    if_empty: str


@dataclass(frozen=True)
class SqlValues:
    steps: tuple[ValueStep, ...] = ()
    unsure: str = ""  # why there may be more steps than these; "" when these are all


Tables = Mapping["TableName", Sequence["Column"]]  # as a statement names them -> their columns
ReadValues = Callable[[Tables, str], SqlValues]  # one statement: asked with its tables and the dialect


@dataclass(frozen=True)
class ValueLink:
    """What one statement does with a column that somebody follows. `sources`: the ids of the columns that `column` is made from."""

    spot: Spot
    rel: str  # USES_VALUE or SETS_VALUE
    column: str
    sources: tuple[str, ...]
    if_empty: str
    exact: bool


# A statement on the table of a followed column -> the ids of those followed columns that it was proved not to set. Its place cites
# them under NOT_NAMED_AT, so that a statement of which nothing is known stays apart from one that leaves the column alone.
NotNamed = dict[tuple["Spot", "TableKey"], frozenset[str]]
NOT_NAMED_AT = "not_named"


def value_links(found: SqlValues, id_of: Callable[[ColumnOf], str], followed: Collection[str], spot: Spot, exact: bool) -> list[ValueLink]:
    """The rows for one statement: of a followed column who takes it and who sets it, and what is made from it. `id_of` gives "" for a
    column of a table that nobody knows."""
    used: dict[str, list[ValueStep]] = {}
    made: dict[str, list[ValueStep]] = {}
    for step in found.steps:
        if step.source is not None and (one := id_of(step.source)) in followed:
            used.setdefault(one, []).append(step)
        if step.target is not None and (one := id_of(step.target)):
            made.setdefault(one, []).append(step)
    links = []
    for column, steps in used.items():
        goes = [s for s in steps if s.target or s.output] or steps  # that it also picks the rows says less than where it goes
        links.append(ValueLink(spot, USES_VALUE, column, (), together(s.if_empty for s in goes), exact))
    for column, steps in made.items():
        sources = {id_of(s.source) for s in steps if s.source is not None} - {""}
        if column in followed or sources & set(followed):
            links.append(ValueLink(spot, SETS_VALUE, column, tuple(sorted(sources)), together(s.if_empty for s in steps), exact))
    return links


# --- three-valued logic ---------------------------------------------------------------------

YES, NO, NULL, SOME = "yes", "no", "null", "some"
_ANY = frozenset({YES, NO, NULL})
_OPPOSITE = {YES: NO, NO: YES, NULL: NULL}


@dataclass(frozen=True)
class Truth:
    may: frozenset[str] = _ANY  # it is one of these, for certain
    can: frozenset[str] = frozenset()  # each of these is reached with some values of the other columns, for certain
    touched: bool = False  # it hangs on the followed value
    free: tuple[frozenset[str], ...] = ()  # the names behind each comparison that is still open


def _joined(parts: Sequence[Truth], of: Callable[[tuple[str, ...]], str]) -> Truth:
    return Truth(
        frozenset(of(p) for p in itertools.product(*(x.may for x in parts))), frozenset(of(p) for p in itertools.product(*(x.can for x in parts))),
        any(x.touched for x in parts), tuple(a for x in parts for a in x.free))


def both(one: Truth, other: Truth) -> Truth:
    return _joined((one, other), lambda p: NO if NO in p else NULL if NULL in p else YES)


def either(one: Truth, other: Truth) -> Truth:
    found = _joined((one, other), lambda p: YES if YES in p else NULL if NULL in p else NO)
    # One side that is true settles it, whatever the other one is.
    return Truth(found.may, found.can | ({YES} & (one.can | other.can)), found.touched, found.free)


def opposite(one: Truth) -> Truth:
    return Truth(frozenset(_OPPOSITE[x] for x in one.may), frozenset(_OPPOSITE[x] for x in one.can), one.touched, one.free)


def is_word(one: Truth, word: str) -> Truth:
    """`IS TRUE`, `IS FALSE`, `IS NULL` of a condition: never empty itself."""
    return Truth(frozenset(YES if x == word else NO for x in one.may), frozenset(YES if x == word else NO for x in one.can), one.touched, one.free)


def goes_through(conditions: Sequence[Truth]) -> bool:
    """Whether a row with the empty value surely gets through when the other columns are right.

    Where the followed value leaves it to other columns, these must not be asked for anything else in another
    condition: `(name <> '' OR kind = 'X') AND kind <> 'X'` lets nothing through."""
    for i, one in enumerate(conditions):
        if not one.touched:
            continue
        if YES not in one.can:
            return False
        names: frozenset[str] = frozenset().union(*one.free)
        others = [a for j, x in enumerate(conditions) if j != i for a in x.free]
        if any(names & a for a in others) or sum(len(a) for a in one.free) != len(names):
            return False
    return True


# --- values ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Held:
    """What an expression gives when the followed value is empty."""

    may: frozenset[str] = frozenset({NULL, SOME})
    touched: bool = False
    literal: tuple[str, bool] | None = None  # the text of the one constant that it gives, and whether it is a string
    uncounted: bool = False  # it is the same as without the followed value

    @property
    def is_null(self) -> bool:
        return self.may == {NULL}

    @property
    def is_some(self) -> bool:
        return self.may == {SOME}


def mixed(parts: Iterable[Held], may: Iterable[str], literal: tuple[str, bool] | None = None) -> Held:
    touched = [p for p in parts if p.touched]
    return Held(frozenset(may), bool(touched), literal, bool(touched) and all(p.uncounted for p in touched))


def word_of(held: Held, *, out: bool, sure: bool) -> str:
    """The word for a result that hangs on the followed value."""
    if out:
        return ROW_LEFT_OUT
    if not sure:
        return UNCONFIRMED
    if held.uncounted:
        return NOT_COUNTED
    return PASSED_ON if held.is_null else REPLACED if held.is_some else UNCONFIRMED
