"""Where one value comes from and where it goes, step by step, and what becomes of an empty one at each of them.

Two walks of domain/reach.py: back to where the value begins, and on to where it goes. A function is entered with the value that led
to it, so that only what it makes from that value is followed. What nobody could follow is a reason in `short`, never left out.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from gungye_wiki.domain.model import REFUTED
from gungye_wiki.domain.reach import LIMIT, LIMIT_HIT, Link, Near, Rings, Short, State, Thing, rings
from gungye_wiki.domain.relations import IN, OUT
from gungye_wiki.domain.value_use import (
    DIFFERS, FIELD_LEFT_OUT, IF_EMPTY, PASSED_ON, SAME_VALUE, SETS_VALUE, UNCONFIRMED, USES_VALUE,
)

COLUMN, FIELD = VALUE_TYPES = ("column", "field")
BEFORE, AFTER = "before", "after"

# Why the table may lack a step, beside the reasons of domain/reach.py.
UNDECIDED, CHANGED, NOT_FOLLOWED, LEAVES, ENTERS, FIELD_ENDS = REASONS = (
    "undecided", "changed", "not-followed", "goes-on-in-code", "comes-from-code", "field-ends")
_STILL_EMPTY = frozenset({PASSED_ON, FIELD_LEFT_OUT, UNCONFIRMED, DIFFERS})  # after these the program may hold the empty value


def _is_column(one: str) -> bool:
    """By its id: a value that the walk did not enter has no type here."""
    return one.startswith(f"{COLUMN}.")


@dataclass(frozen=True)
class Place:
    """One statement that a relation cites."""

    where: str = ""  # source:file:line; "": the relation cites nothing
    commit: str = ""
    if_empty: str = UNCONFIRMED
    made_from: frozenset[str] = frozenset()  # of `sets_value`: the values that this very statement makes it from


@dataclass(frozen=True)
class Step:
    number: int
    way: str  # BEFORE: on the way to the value that was asked about; AFTER: from it on
    distance: int  # in relations, from the value that was asked about
    by: str  # the function; "" when one program hands the value to another
    takes: tuple[str, ...]
    gives: str  # the column or field that gets it; "": it stays in the function, or only picks rows
    if_empty: str
    where: str
    commit: str
    confidence: str  # of the relation; as `Link.confidence`
    confirmed_by: str = ""
    why: str = ""  # why the relation does not hold as it was read: its text has changed …
    differs: bool = False  # another step does something else with the empty value

    @property
    def decided(self) -> bool:
        return not self.why and self.if_empty not in (UNCONFIRMED, DIFFERS)


@dataclass(frozen=True)
class ValueTable:
    start: str
    things: Mapping[str, Thing]  # all values and functions that were met
    steps: tuple[Step, ...]  # as the value goes
    short: tuple[Short, ...] = ()
    sources: int = 0  # registered code sources; 0: nobody has looked how far they were read

    @property
    def looked_everywhere(self) -> bool:
        """Only then may an answer say that these are all steps."""
        return self.sources > 0 and not self.short

    @property
    def calculated(self) -> tuple[Step, ...]:
        """The steps that store something made from the value: a change of the value by hand leaves these as they were."""
        return tuple(s for s in self.steps if s.way == AFTER and _is_column(s.gives) and s.gives != self.start)


def _lead_on(made_from: Callable[[Link], Collection[str]]) -> Callable[[Link, str, Thing, Thing, State, bool], str | None]:
    """A function is left only towards what it makes from the value that it was entered with: `State` keeps that value."""
    def leads(link: Link, way: str, src: Thing, dst: Thing, state: State, first: bool) -> str | None:
        if link.rel == USES_VALUE and way == IN:
            return state[0]
        if link.rel == SAME_VALUE and way == OUT or link.rel == SETS_VALUE and way == OUT and state[1] in made_from(link):
            return ""
        return None
    return leads


def _lead_back(made_from: Callable[[Link], Collection[str]]) -> Callable[[Link, str, Thing, Thing, State, bool], str | None]:
    """A function is left only towards what the value is made from that it was entered with."""
    def leads(link: Link, way: str, src: Thing, dst: Thing, state: State, first: bool) -> str | None:
        if link.rel == SETS_VALUE and way == IN:
            return state[0]
        if link.rel == SAME_VALUE and way == IN:
            return ""
        if link.rel == USES_VALUE and way == OUT and link.dst in made_from(Link(link.src, SETS_VALUE, state[1])):
            return ""
        return None
    return leads


class _Table:
    """Collects the steps of both walks. `cited` gives the places of relations, asked once for all of them."""

    def __init__(self, start: str, followed: Collection[str]) -> None:
        self.start, self.followed = start, followed
        self.steps: dict[tuple[str, tuple[str, ...], str, str, str], Step] = {}
        self.names: dict[str, set[str]] = defaultdict(set)

    def add(self, way: str, distance: int, link: Link, place: Place, by: str, takes: Iterable[str], gives: str) -> None:
        word = place.if_empty if place.where and place.if_empty in IF_EMPTY else UNCONFIRMED
        step = Step(0, way, distance, by, tuple(sorted(takes)), gives, word, place.where, place.commit, link.confidence, link.by, link.why)
        self.steps.setdefault((step.by, step.takes, step.gives, step.where, step.if_empty), step)

    def on(self, distance: int, state: State, links: Sequence[Link], places: Mapping[str, Sequence[Place]]) -> None:
        """From a value: it is handed over. From a function: each statement that takes the value, and each that gives it on."""
        here, taken = state
        if not taken:
            for link in links:
                if link.rel == SAME_VALUE and link.src == here:
                    for place in places[link.row]:
                        self.add(AFTER, distance + 1, link, place, "", [here], link.dst)
            return
        gives = [(link, place) for link in links if link.rel == SETS_VALUE and link.src == here for place in places[link.row] if taken in place.made_from]
        for link in links:
            if link.rel != USES_VALUE or (link.src, link.dst) != state:
                continue
            for place in places[link.row]:
                same = [given for _, given in gives if given.where == place.where]
                if not same or any(given.if_empty != place.if_empty for given in same):
                    self.add(AFTER, distance, link, place, here, [taken], "")
                if not same and (place.if_empty in _STILL_EMPTY or not place.where):
                    self.names[LEAVES].add(place.where or here)
        for link, place in gives:
            self.add(AFTER, distance + 1, link, place, here, [taken], link.dst)

    def back(self, distance: int, state: State, links: Sequence[Link], places: Mapping[str, Sequence[Place]]) -> None:
        here, given = state
        for link in links:
            if not given and link.rel == SAME_VALUE and link.dst == here:
                for place in places[link.row]:
                    self.add(BEFORE, distance + 1, link, place, "", [link.src], here)
            elif given and link.rel == SETS_VALUE and (link.src, link.dst) == state:
                for place in places[link.row]:
                    self.add(BEFORE, distance, link, place, here, place.made_from, given)
                    if not place.made_from:
                        self.names[ENTERS].add(place.where or here)
                    self.names[NOT_FOLLOWED] |= {one for one in place.made_from if _is_column(one) and one not in self.followed}

    def done(self) -> tuple[Step, ...]:
        """In the order of the value, each marked when another step does something else with the empty value."""
        words = {s.if_empty for s in self.steps.values() if s.decided}
        found = sorted(self.steps.values(), key=lambda s: (
            s.way == AFTER, -s.distance if s.way == BEFORE else s.distance, s.by, s.where, s.gives, s.takes, s.if_empty))
        return tuple(replace(s, number=n, differs=s.decided and len(words) > 1 or s.if_empty == DIFFERS) for n, s in enumerate(found, 1))


def _ends_of_fields(way: Rings, links: Mapping[str, Sequence[Link]], *rels: tuple[str, str]) -> set[str]:
    """The fields that none of these relations leads on from. Another program may still hold their value."""
    def leads(one: str) -> bool:
        return any(link.rel == rel and one == (link.dst if way == IN else link.src) and link.why != REFUTED for link in links[one] for rel, way in rels)
    return {one for one, thing in way.things.items() if thing.type == FIELD and one not in way.unfollowed and not leads(one)}


def value_table(
    start: str, near: Near, made_from: Callable[[Link], Collection[str]], cited: Callable[[Sequence[str]], Mapping[str, Sequence[Place]]],
    followed: Collection[str], limit: int = LIMIT,
) -> ValueTable:
    """`start`: a column or a field. `made_from`: the `from` of a stored `sets_value` that `near` has given. `cited`: row keys -> their places.
    `followed`: the columns whose rows are stored at all. What was not read is not known here."""
    links: dict[str, list[Link]] = defaultdict(list)

    def kept(ring: Sequence[str]) -> tuple[Iterable[Thing], Iterable[Link]]:
        things, found = near(ring)
        found = list(found)
        for one in ring:
            links[one] = [link for link in found if one in (link.src, link.dst) and link.why != REFUTED]
        return things, found

    on, back = rings([start], kept, _lead_on(made_from), limit), rings([start], kept, _lead_back(made_from), limit)
    wanted = [link.row for way in (on, back) for one in way.entered for link in links[one]]
    known = cited(list(dict.fromkeys(wanted))) if wanted else {}
    places = {row: known.get(row) or (Place(),) for row in wanted}
    table = _Table(start, followed)
    for way, collect in ((on, table.on), (back, table.back)):
        for state in way.came:
            collect(way.things[state[0]].steps, state, links[state[0]], places)
    things = {**back.things, **on.things}
    names, steps = table.names, table.done()
    names[NOT_FOLLOWED] |= {one for one in things if _is_column(one) and one not in followed}
    names[FIELD_ENDS] = _ends_of_fields(on, links, (USES_VALUE, IN), (SAME_VALUE, OUT)) | _ends_of_fields(back, links, (SETS_VALUE, IN), (SAME_VALUE, IN))
    names[UNDECIDED] = {s.where or s.by or s.gives for s in steps if s.if_empty in (UNCONFIRMED, DIFFERS)}
    names[CHANGED] = {s.where or s.by or s.gives for s in steps if s.why}
    short = [Short(LIMIT_HIT, limit)] if on.unfollowed or back.unfollowed else []
    return ValueTable(start, things, steps, (*short, *(Short(reason, len(names[reason]), tuple(sorted(names[reason]))) for reason in REASONS if names[reason])))


__all__ = ["AFTER", "BEFORE", "CHANGED", "ENTERS", "FIELD_ENDS", "LEAVES", "NOT_FOLLOWED", "REASONS", "UNDECIDED", "VALUE_TYPES", "Place", "Step", "ValueTable", "value_table"]
