"""What may break when a thing is removed: from it along the relations, ring by ring, to the last thing that they lead to.

packs/relations.toml says where a relation leads (`follows`, `stands_in`, `once`); nothing here knows one by its name.
That two things are linked says that the one may break with the other, never that it does.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from kagkit.domain.look_at import leads_on, meanings
from kagkit.domain.model import CONFIDENCE_VALUES, REFUTED
from kagkit.domain.pack_schema import Pack
from kagkit.domain.relations import IN, OUT

LIMIT = 20_000  # things, against a walk that takes in a whole wiki
COUNTED = ("door", "queue", "clock", "view")  # roles that somebody outside the code meets: always an end, whatever follows them
_PURPOSES = ("execution", "data")
_TEXT = "text"  # a page that names a table does not break with it

# Why the walk may have missed something.
LIMIT_HIT, NEVER_READ, READ_FAILED, BEHIND, OPEN_PLACE, UNRESOLVED, UNTIED, NO_READER, NOT_ASKED = SHORT = (
    "limit", "never-read", "read-failed", "behind", "open-place", "calls-unresolved", "untied", "no-reader", "wikis-not-asked")


@dataclass(frozen=True)
class Thing:
    id: str
    type: str = ""
    label: str = ""
    role: str = ""
    steps: int = 0  # 0: it is what was asked about


@dataclass(frozen=True)
class Link:
    src: str
    rel: str
    dst: str
    confidence: str = ""
    why: str = ""  # "" when it holds, else as in LEFT_OUT of domain/relations.py

    @property
    def row(self) -> str:
        return f"edge:{self.src}|{self.rel}|{self.dst}"


@dataclass(frozen=True)
class End:
    """The last thing on a way, or one that somebody outside the code meets."""

    id: str
    steps: int
    chain: tuple[Link, ...]  # from what was asked about to here, one of the shortest
    grade: str  # of the weakest link in it
    circle: tuple[str, ...] = ()  # the others of a circle that nothing outside it follows


@dataclass(frozen=True)
class Short:
    """One reason why more may break than was found."""

    reason: str  # one of SHORT
    total: int
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Reach:
    starts: tuple[str, ...]
    things: Mapping[str, Thing]  # with the starts
    links: tuple[Link, ...]  # all that were walked
    ends: tuple[End, ...]
    counts: Mapping[str, int]  # role of COUNTED -> how many of the ends
    between: Mapping[str, int]  # type -> how many things that are no end and in no circle that is one
    farthest: int
    short: tuple[Short, ...] = ()
    sources: int = 0  # registered code sources; 0: nobody has looked how far they were read
    places: Mapping[str, str] = field(default_factory=dict)  # row key of an end or of a link in a chain -> where it stands

    @property
    def looked_everywhere(self) -> bool:
        """Only then may an answer say that all registered code sources were read."""
        return self.sources > 0 and not self.short


State = tuple[str, str]  # a thing, and the relation it may not be left by the other way round ("": it may be left by all)
Near = Callable[[Sequence[str]], tuple[Iterable[Thing], Iterable[Link]]]  # ids -> their relations and the things at both ends
# (relation, way, thing at its src, at its dst, the state it is left from, first step) -> None: it does not lead on; else what `State` keeps
Leads = Callable[[Link, str, Thing, Thing, State, bool], str | None]


@dataclass(frozen=True)
class Rings:
    """What a walk entered."""

    things: Mapping[str, Thing]
    links: tuple[Link, ...]
    entered: Mapping[str, State]  # thing -> how it was entered first
    came: Mapping[State, tuple[State, Link] | None]
    after: Mapping[str, frozenset[str]]  # thing -> what follows it, without itself and the starts
    unfollowed: frozenset[str]  # nobody knows what follows these: the limit was hit

    def chain(self, one: str) -> tuple[Link, ...]:
        links, at = list[Link](), self.came[self.entered[one]]
        while at:
            links.append(at[1])
            at = self.came[at[0]]
        return tuple(reversed(links))


def _doubt(link: Link) -> tuple[int, bool]:
    return (-CONFIDENCE_VALUES.index(link.confidence) if link.confidence in CONFIDENCE_VALUES else 1), bool(link.why)


def _worse(a: tuple[int, bool], b: tuple[int, bool]) -> tuple[int, bool]:
    return max(a[0], b[0]), a[1] or b[1]


def rings(starts: Iterable[str], near: Near, leads: Leads, limit: int = LIMIT) -> Rings:
    """All things of one ring are read together. A thing is entered once, or once more when it was entered by a way that may not
    be left by every relation; so circles end. Of two ways of one length the one with the surer links is kept."""
    begin = dict.fromkeys(starts)
    things, walked, after = dict[str, Thing](), dict[str, Link](), dict[str, set[str]]()
    came: dict[State, tuple[State, Link] | None] = {(one, ""): None for one in begin}
    doubt = dict.fromkeys(came, (-len(CONFIDENCE_VALUES), False))
    entered, steps = {state[0]: state for state in came}, dict.fromkeys(begin, 0)
    ring, unfollowed, depth = list(came), set[str](), 0
    while ring:
        at: dict[str, list[State]] = {}
        for state in ring:
            at.setdefault(state[0], []).append(state)
        found, links = near(sorted(at))
        for thing in found:
            things.setdefault(thing.id, thing)
        offers = []
        for link in links:
            src, dst = (things.get(end) or Thing(end) for end in (link.src, link.dst))
            for way, here, other in ((IN, link.dst, link.src), (OUT, link.src, link.dst)):
                if link.why == REFUTED or other in begin or other == here:
                    continue
                for state in at.get(here, ()):
                    if (keeps := leads(link, way, src, dst, state, not depth)) is not None:
                        offers.append((_worse(doubt[state], _doubt(link)), state, link, (other, keeps)))
        ring, depth = [], depth + 1
        for sure, state, link, new in sorted(offers, key=lambda offer: (offer[0], offer[1], offer[2].row)):
            if new[0] not in entered and len(entered) - len(begin) >= limit:
                unfollowed.add(state[0])
                continue
            walked.setdefault(link.row, link)
            after.setdefault(state[0], set()).add(new[0])
            if new not in came and (new[0], "") not in came:
                came[new], doubt[new] = (state, link), sure
                entered.setdefault(new[0], new)
                steps.setdefault(new[0], depth)
                ring.append(new)
        if unfollowed:
            unfollowed |= {one for one, _ in ring}
            break
    return Rings({one: replace(things.get(one) or Thing(one), steps=steps[one]) for one in entered}, tuple(walked.values()), entered, came,
                 {one: frozenset(those) for one, those in after.items()}, frozenset(unfollowed))


def _all_from(some: Iterable[str], along: Mapping[str, Collection[str]]) -> set[str]:
    """These and everything that they lead to."""
    seen, wait = set[str](), list(some)
    while wait:
        if (one := wait.pop()) not in seen:
            seen.add(one)
            wait += along.get(one, ())
    return seen


def _circles(lost: Collection[str], after: Mapping[str, Collection[str]], before: Mapping[str, Collection[str]]) -> list[set[str]]:
    """The circles that nothing outside them follows, among things of which each leads into one."""
    out, rest = list[set[str]](), {*lost}
    while rest:
        one = min(rest)
        while away := (ahead := _all_from([one], after)) - _all_from([one], before):
            one = min(away)
        out.append(ahead)
        rest -= _all_from(ahead, before)
    return out


def _ends(found: Rings, starts: Collection[str]) -> list[End]:
    reached = found.entered.keys() - {*starts}
    before: dict[str, set[str]] = {}
    for one, those in found.after.items():
        for other in those:
            before.setdefault(other, set()).add(one)
    last = {one for one in reached if found.things[one].role in COUNTED or one not in found.after and one not in found.unfollowed}
    circles = {min(ring, key=lambda one: (found.things[one].steps, one)): ring
               for ring in _circles(reached - _all_from(last | found.unfollowed, before), found.after, before)}
    out = []
    for one in last | circles.keys():
        chain = found.chain(one)
        sure = max((_doubt(link)[0] for link in chain), default=1)
        grade = CONFIDENCE_VALUES[-sure] if sure <= 0 else CONFIDENCE_VALUES[0]
        out.append(End(one, found.things[one].steps, chain, grade, tuple(sorted(circles.get(one, {one}) - {one}))))
    return sorted(out, key=lambda end: (end.steps, end.id))


def can_break(pack: Pack, kind: str) -> bool:
    """Whether a thing of this type stands at an end of a relation that is walked at all. A ticket and a rule do not."""
    role = spec.part if (spec := pack.node_types.get(kind)) else ""
    return role not in ("", _TEXT) and any(
        role in pair and _TEXT not in pair for rel in pack.rels for meant in meanings(pack, rel) if meant.purpose in _PURPOSES for pair in meant.between)


def what_breaks(pack: Pack, starts: Iterable[str], near: Near, limit: int = LIMIT) -> Reach:
    """`starts`: the thing that is removed and all that goes with it. What was not read is not known here: `short` has the limit only."""

    def with_roles(ring: Sequence[str]) -> tuple[Iterable[Thing], Iterable[Link]]:
        things, links = near(ring)
        return [replace(one, role=spec.part) if (spec := pack.node_types.get(one.type)) else one for one in things], links

    def leads(link: Link, way: str, src: Thing, dst: Thing, state: State, first: bool) -> str | None:
        meant = pack.meaning(link.rel, src.type, dst.type)
        if meant is None or meant.purpose not in _PURPOSES or _TEXT in (src.role, dst.role) or meant.once and not first:
            return None
        if way == IN:
            return "" if leads_on(meant, IN) and state[1] != link.rel else None
        if not (leads_on(meant, OUT) or meant.stands_in):
            return None
        return link.rel if leads_on(meant, IN) else ""  # the others that stand in for it, or draw it, do not break with this one

    begin = tuple(dict.fromkeys(starts))
    found = rings(begin, with_roles, leads, limit)
    ends = _ends(found, begin)
    named = {*begin, *(one for end in ends for one in (end.id, *end.circle))}
    roles = Counter(found.things[end.id].role for end in ends)
    return Reach(
        begin, found.things, found.links, tuple(ends), {role: roles[role] for role in COUNTED},
        dict(sorted(Counter(thing.type for one, thing in found.things.items() if one not in named).items())),
        max((thing.steps for thing in found.things.values()), default=0),
        (Short(LIMIT_HIT, limit),) if found.unfollowed else (),
    )


__all__ = ["BEHIND", "COUNTED", "LIMIT", "LIMIT_HIT", "NEVER_READ", "NOT_ASKED", "NO_READER", "OPEN_PLACE", "READ_FAILED", "UNRESOLVED", "UNTIED", "End", "Link", "Near",
           "Reach", "Rings", "Short", "State", "Thing", "can_break", "rings", "what_breaks"]
