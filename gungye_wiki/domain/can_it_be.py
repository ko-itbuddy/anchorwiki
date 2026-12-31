"""Can a column come to be empty (NULL)? A verdict over plain facts that others have gathered.

"Cannot come to be" is said only when every fact that could speak against it was looked at and is proved by a tool:
a fact that nobody gathered (`None`), that is undecided, or whose original has changed ends in "unknown". The verdict is about
the code of the commits in it: not about older rows, changes by hand, or repositories that are not registered.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from gungye_wiki.domain.table_access import CREATE, UPDATE
from gungye_wiki.domain.value_use import DIFFERS, IF_EMPTY, PASSED_ON, REFUSED, REPLACED, ROW_LEFT_OUT, UNCONFIRMED

EMPTY = "empty"  # the only state that is judged: the column holds NULL. An empty text is another value.
NO_WAY_FOUND, CAN, UNKNOWN = VERDICTS = ("no way found", "can come to be", "unknown")

NOT_NAMED = "not-named"  # no stored word: a tool proved that the statement does not name the column
KEEPS_OUT = frozenset({REFUSED, REPLACED, ROW_LEFT_OUT})

# The conditions of "no way found", in the order in which the first missing one is named.
SOURCES_READ, NO_OPEN_PLACE, WRITERS_KNOWN, WRITERS_KEEP_OUT, DEFINITION_READ, LINE_SHOWN = CONDITIONS = (
    "sources-read", "no-open-place", "writers-known", "writers-keep-out", "definition-read", "line-shown")


@dataclass(frozen=True, kw_only=True)
class Fact:
    where: str = ""  # source:file:line
    why: str = ""  # "" when it holds, else why not: changed, gone, refuted …
    tool: bool = False  # a tool decided it; a model or a person did not merely say it

    @property
    def proved(self) -> bool:
        return self.tool and not self.why and bool(self.where)


@dataclass(frozen=True)
class SourceRead:
    name: str
    commit: str = ""
    why: str = "never-read"  # "": every file of it was read, at its latest commit

    @property
    def whole(self) -> bool:
        return bool(self.commit) and not self.why


@dataclass(frozen=True, kw_only=True)
class Writer(Fact):
    """One statement that writes the table; a function with several of them has one entry for each."""

    id: str
    rel: str  # creates | updates | writes
    if_empty: str = UNCONFIRMED  # one of IF_EMPTY, or NOT_NAMED


@dataclass(frozen=True, kw_only=True)
class ForeignKey(Fact):
    sets_empty: bool | None = None  # ON DELETE or ON UPDATE SET NULL; None: not known


@dataclass(frozen=True, kw_only=True)
class Definition(Fact):
    """The column as the definition files have it; `where` is its line."""

    nullable: bool | None = None  # None: a setting of the server decides, or no definition was seen
    has_default: bool | None = None
    generated: bool = False  # the database calculates it
    complete: bool | None = None  # every statement about the table was read
    foreign_keys: tuple[ForeignKey, ...] | None = None
    # Places in the definition files that may write the table unseen: triggers, procedures, data statements, views. None: nobody looked.
    others: tuple[str, ...] | None = None
    limits: tuple[str, ...] = ()  # a CHECK, or a type that nobody read: it may refuse NULL although the column takes it
    added: tuple[str, ...] = ()  # where the column was added without a value for the rows that were there


@dataclass(frozen=True, kw_only=True)
class Entrance(Fact):
    """Where a value comes in from outside the code: an item of a request, a column that a person fills."""

    id: str
    accepts: bool | None = None  # whether it takes the empty value


@dataclass(frozen=True, kw_only=True)
class Step(Fact):
    id: str  # the function that takes the value and gives it on
    if_empty: str = UNCONFIRMED


@dataclass(frozen=True)
class Chain:
    entrance: Entrance
    steps: tuple[Step, ...]  # in the order of the value; the last one writes the column


@dataclass(frozen=True, kw_only=True)
class Calculated(Fact):
    """Another stored value that is calculated from this column."""

    id: str  # the column that holds it
    by: str  # the function that calculates it


@dataclass(frozen=True)
class Facts:
    """`None` and the defaults mean that nobody looked: they never lead to "cannot"."""

    column: str
    sources: tuple[SourceRead, ...] | None = None
    open_places: tuple[str, ...] | None = None  # that may write this table, with connections that nobody tied
    writers: tuple[Writer, ...] | None = None
    definition: Definition = Definition()
    unread: tuple[str, ...] | None = None  # committed places that name the table and that nobody decided
    chains: tuple[Chain, ...] = ()
    calculated: tuple[Calculated, ...] = ()


@dataclass(frozen=True)
class Missing:
    condition: str  # one of CONDITIONS
    names: tuple[str, ...] = ()  # sources, places or functions; empty: nobody looked


@dataclass(frozen=True)
class Line:
    where: str
    if_empty: str
    id: str  # the function, the item of a request or the column


@dataclass(frozen=True)
class Verdict:
    column: str
    wished: str
    said: str  # one of VERDICTS
    lines: tuple[Line, ...] = ()  # what proves it; none for "unknown"
    missing: tuple[Missing, ...] = ()  # of "unknown": the conditions of "cannot" that do not hold, in their order
    comes_in: tuple[Entrance, ...] = ()
    calculated: tuple[Calculated, ...] = ()
    commits: Mapping[str, str] = field(default_factory=dict)  # source -> the commit that was read

    @property
    def first_missing(self) -> Missing | None:
        return self.missing[0] if self.missing else None


def _kept_out(writer: Writer, definition: Definition) -> bool:
    """Whether this statement cannot leave the column empty."""
    if not writer.proved:
        return False
    if writer.if_empty in KEEPS_OUT or writer.if_empty == NOT_NAMED and writer.rel == UPDATE:
        return True
    # An INSERT without the column sets its default or NULL; the database refuses NULL, or puts another value there.
    return writer.if_empty in (PASSED_ON, NOT_NAMED) and definition.proved and definition.nullable is False


def _keeping_lines(facts: Facts) -> tuple[Line, ...]:
    lines = [Line(w.where, w.if_empty, w.id) for w in facts.writers or () if w.proved and w.if_empty in KEEPS_OUT]
    if facts.definition.proved and facts.definition.nullable is False:
        lines.append(Line(facts.definition.where, REFUSED, facts.column))
    return tuple(dict.fromkeys(lines))


def _definition_gaps(column: str, definition: Definition) -> list[str]:
    """What the definition leaves undecided."""
    found = []
    if not definition.proved or definition.nullable is None or definition.has_default is None or not definition.complete or definition.generated:
        found.append(definition.where or column)
    found += [key.where or column for key in definition.foreign_keys or () if not key.proved or key.sets_empty is not False]
    return found + list(definition.others or ())


def _missing(facts: Facts) -> tuple[Missing, ...]:
    """The conditions of "cannot" that do not hold."""
    definition, writers = facts.definition, facts.writers or ()
    known = {w.id for w in writers}
    strangers = [chain.steps[-1].id for chain in facts.chains if chain.steps and chain.steps[-1].id not in known]
    # A chain that gives the empty value to the column speaks against a writer that is said to keep it out.
    against = {chain.steps[-1].id for chain in facts.chains if chain.steps and chain.steps[-1].if_empty not in KEEPS_OUT} if definition.nullable is not False else set()
    undecided = [w.where or w.id for w in writers if not w.proved or w.if_empty not in (*IF_EMPTY, NOT_NAMED) or w.if_empty in (UNCONFIRMED, DIFFERS)]

    def told(condition: str, looked: bool, names: Iterable[str]) -> list[Missing]:
        found = tuple(dict.fromkeys(names))
        return [] if looked and not found else [Missing(condition, found)]

    return (
        *told(SOURCES_READ, bool(facts.sources), [s.name for s in facts.sources or () if not s.whole]),
        *told(NO_OPEN_PLACE, facts.open_places is not None, [*(facts.unread or ()), *(facts.open_places or ())]),
        *told(WRITERS_KNOWN, facts.writers is not None, [*undecided, *strangers]),
        *told(WRITERS_KEEP_OUT, facts.writers is not None, [w.where or w.id for w in writers if not _kept_out(w, definition) or w.id in against] + list(definition.added)),
        *told(DEFINITION_READ, definition.foreign_keys is not None and definition.others is not None and facts.unread is not None, _definition_gaps(facts.column, definition)),
        *([] if _keeping_lines(facts) else [Missing(LINE_SHOWN)]),
    )


def _left_out_by(facts: Facts) -> list[Writer]:
    """The INSERTs that give the column no value, where no default can take its place."""
    return [w for w in facts.writers or () if w.proved and w.if_empty == NOT_NAMED and w.rel == CREATE and facts.definition.has_default is False]


def _passing_lines(facts: Facts) -> tuple[Line, ...]:
    """The lines of one way on which the empty value reaches the column; none when no way is proved from end to end."""
    definition = facts.definition
    if not definition.proved or definition.nullable is not True or definition.generated or not definition.complete:
        return ()
    if definition.others != () or definition.limits or facts.unread != ():
        return ()  # a trigger may still replace it, a CHECK or a change of the table refuse it
    accepted = Line(definition.where, PASSED_ON, facts.column)
    for writer in _left_out_by(facts):
        return Line(writer.where, NOT_NAMED, writer.id), accepted
    # Every statement of the last function has to pass it on: which of them the chain means is not known.
    words: dict[str, set[str]] = {}
    for writer in facts.writers or ():
        if writer.proved and writer.if_empty == NOT_NAMED and writer.rel == UPDATE:
            continue  # it leaves the column as it was
        words.setdefault(writer.id, set()).add(writer.if_empty if writer.proved else UNCONFIRMED)
    for chain in facts.chains:
        first = chain.entrance
        if (chain.steps and first.proved and first.accepts is True and all(s.proved and s.if_empty == PASSED_ON for s in chain.steps)
                and words.get(chain.steps[-1].id) == {PASSED_ON}):
            return Line(first.where, PASSED_ON, first.id), *(Line(s.where, s.if_empty, s.id) for s in chain.steps), accepted
    return ()


def can_it_be(facts: Facts, wished: str = EMPTY) -> Verdict:
    """The verdict on `facts.column`. Another state than EMPTY is refused: nothing here was made to judge it."""
    if wished != EMPTY:
        raise ValueError(f"only the state {EMPTY!r} is judged, not {wished!r}")
    missing = _missing(facts)
    if not missing:
        said, lines = NO_WAY_FOUND, _keeping_lines(facts)
    elif lines := _passing_lines(facts):
        said, missing = CAN, ()
    else:
        said = UNKNOWN
    inserts = [Entrance(id=w.id, where=w.where, why=w.why, tool=w.tool, accepts=True) for w in _left_out_by(facts)] if facts.definition.nullable else []
    return Verdict(
        facts.column, wished, said, lines, missing, tuple(dict.fromkeys([*(chain.entrance for chain in facts.chains), *inserts])), facts.calculated,
        {source.name: source.commit for source in facts.sources or () if source.commit},
    )


__all__ = [
    "CAN", "NO_WAY_FOUND", "CONDITIONS", "Calculated", "Chain", "Definition", "EMPTY", "Entrance", "Facts", "Fact", "ForeignKey", "KEEPS_OUT", "Line",
    "Missing", "NOT_NAMED", "SourceRead", "Step", "UNKNOWN", "VERDICTS", "Verdict", "Writer", "can_it_be",
]
