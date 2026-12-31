"""Fields and values to filter by: what cannot be compared fails with a reason, it is not left out in silence."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from gungye_wiki.domain.asked_dates import GIVE as GIVE_DATE
from gungye_wiki.domain.asked_dates import Calendar
from gungye_wiki.domain.disclosure import PEER_ITEM
from gungye_wiki.domain.model import CONFIDENCE_VALUES
from gungye_wiki.domain.pack_schema import CATEGORIES, DATE_RE, DECISION, FieldSpec, NodeTypeSpec, Pack
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.row_time import as_text
from gungye_wiki.domain.told import in_text

_ORDER: dict[str, Callable[[Any, Any], bool]] = {
    "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}
_ORDERED = ("a text", "a number", "true or false")
Value = Callable[[dict[str, Any], str], Any]

# When a row was written down and last changed. No attribute of a pack can have such a name.
TIMES = {"created": "@created", "updated": "@updated"}

_WHERE = re.compile(r"^\s*(\w+)(?:\s*(!=|<=|>=|==|=|<|>|~)|\s+(in)\s)\s*(.*?)\s*$", re.DOTALL)
_GIVE = {"int": "a whole number", "float": "a number", "bool": "true or false", "date": "a date, such as 2026-12-01"}


class FilterError(ValueError):
    """A filter that cannot be carried out as it was written."""


@dataclass(frozen=True)
class Condition:
    """`FIELD OP VALUE` on a declared field; more than one value only with `in`."""

    field: str
    op: str  # = != < <= > >= ~ in within
    values: tuple[Any, ...]
    types: tuple[str, ...] = ()  # the node types that declare the field
    asked: str = ""  # the date as it was written, when that is not what it was read as
    shown: str = ""  # the time in the zone of the reader; `values` has it as it is stored

    def holds(self, held: Any) -> bool | None:
        """None when the row has no value: that is not known, and neither a yes nor a no."""
        if held is None:
            return None
        if self.op == "~":
            return str(self.values[0]).lower() in str(held).lower()
        if self.op in _ORDER:
            return _ORDER[self.op](held, self.values[0])
        if self.op == "within":
            return self.values[0] <= held <= self.values[1]
        return (held in self.values) != (self.op == "!=")


    def said(self) -> str:
        values = ["true" if v is True else "false" if v is False else str(v) for v in self.values]
        text = f"{self.field.removeprefix('@')} {self.op} {self.shown or (' to ' if self.op == 'within' else ', ').join(values)}"
        return f"{text} (asked {self.asked})" if self.asked else text


def _types(pack: Pack) -> dict[str, NodeTypeSpec]:
    """Those that a search can find: links to other KBs are in none."""
    return {key: spec for key, spec in pack.node_types.items() if key != PEER_ITEM}


def declared(pack: Pack, types: Collection[str] = ()) -> dict[str, dict[str, list[str]]]:
    """Field -> its kind -> the node types that declare it so, of `types` or of the whole pack."""
    if unknown := sorted(set(types) - set(_types(pack))):
        raise FilterError(f"unknown type {', '.join(map(repr, unknown))}; there are: {', '.join(sorted(_types(pack)))}")
    out: dict[str, dict[str, list[str]]] = {}
    for key, spec in sorted(_types(pack).items()):
        if not types or key in types:
            for name, given in spec.fields.items():
                out.setdefault(name, {}).setdefault(given.field_type, []).append(key)
    return out


def is_day(text: str) -> bool:
    try:
        return bool(DATE_RE.match(text) and date.fromisoformat(text))
    except ValueError:
        return False


def _typed(name: str, wanted: str, text: str) -> Any:
    try:
        if wanted == "text":
            return text
        if wanted == "bool":
            return {"true": True, "false": False}[text.lower()]
        if wanted in ("int", "float"):
            number = int(text) if wanted == "int" else float(text)
            if number - number == 0:  # neither infinite nor "nan"
                return number
        if wanted == "date" and is_day(text):
            return text
    except (KeyError, ValueError):
        pass
    raise FilterError(f"{name} is {_GIVE.get(wanted, wanted)}; {text!r} is not")


def _by_days(name: str, op: str, text: str, calendar: Calendar) -> Condition:
    """A comparison with a day or a period: before it, after it, or inside it."""
    if not (found := calendar.days(text)):
        raise FilterError(f"{name} is a date; give {GIVE_DATE}; {text!r} is not")
    first, last = (day.isoformat() for day in found)
    asked = "" if text == first else text
    if op in ("=", "!=") and first != last:
        if op == "!=":
            raise FilterError(f"{text!r} is more than one day: != needs one")
        return Condition(name, "within", (first, last), (), asked)
    return Condition(name, op, (last if op in ("<=", ">") else first,), (), asked)


def parse_condition(text: str, pack: Pack, types: Collection[str] = (), calendar: Calendar | None = None) -> Condition:
    """`decided_on >= 2026-12-01`, `status in open,done`, `owner ~ team`; the pack says what the field holds."""
    found = _WHERE.match(text)
    if not found or not found[4]:
        raise FilterError(f"cannot read {text!r}; write FIELD OP VALUE with one of = != < <= > >= ~ or `in a,b`")
    name, op = found[1], (found[2] or found[3]).replace("==", "=")
    fields = declared(pack, types)
    if name not in fields:
        raise FilterError(f"unknown field {name!r}; there are: {', '.join(sorted(fields)) or 'none'}")
    if len(fields[name]) > 1:
        said = "; ".join(f"{one} in {', '.join(held)}" for one, held in sorted(fields[name].items()))
        raise FilterError(f"the field {name!r} is not the same in all types ({said}): name the type")
    (wanted,) = fields[name]
    if op == "~" and wanted != "text":
        raise FilterError(f"~ looks inside a text, and {name} is {_GIVE[wanted]}")
    if op in _ORDER and wanted == "bool":
        raise FilterError(f"{name} is true or false: it has no order, use = or !=")
    if wanted == "date" and op != "in" and calendar:
        return replace(_by_days(name, op, found[4], calendar), types=tuple(fields[name][wanted]))
    parts = [v for part in found[4].split(",") if (v := part.strip())] if op == "in" else [found[4]]
    if not parts:
        raise FilterError(f"cannot read {text!r}; `in` needs one or more values")
    return Condition(name, op, tuple(_typed(name, wanted, part) for part in parts), tuple(fields[name][wanted]))


REVIEWED = ("no", "pass", "person", "refuted", "unresolved")
STATES = ("open", "valid", "replaced")


@dataclass(frozen=True)
class Where:
    """What a row must be to be found at all. All parts must hold; the values inside one part are alternatives."""

    types: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    confidences: tuple[str, ...] = ()
    reviewed: tuple[str, ...] = ()
    states: tuple[str, ...] = ()  # of a decision, as worked out and not as stored
    in_force: bool = False  # a decision that is valid, and nothing is wrong with what it rests on
    conditions: tuple[Condition, ...] = ()
    include_unknown: bool = False  # also rows whose type declares the field of a condition and that have no value
    ids: tuple[frozenset[str], ...] = ()  # the parts that a store cannot work out, as the rows they leave
    calendar: Calendar | None = None  # for the dates of this search, also those in a plan
    group: str = ""  # the calculated group that the rows are in, as it was asked for; its members become `ids`
    passages: bool = False  # `search_chunks` judges a passage by its own source, and not by the rows that it is linked to
    categories: tuple[str, ...] = ()  # top-level pack categories (`--category` / `--only`)
    exclude_categories: tuple[str, ...] = ()  # top-level pack categories excluded (`--exclude-category`)
    exclude_sources: tuple[str, ...] = ()  # sources excluded (`--exclude-source`)
    impossible: bool = False  # category/type/exclude combination leaves zero eligible types in this pack
    types_from_category: bool = False  # `types` was expanded from `categories`/`exclude_categories` alone

    def __bool__(self) -> bool:
        return any((
            self.types, self.sources, self.confidences, self.reviewed, self.states, self.in_force,
            self.conditions, self.ids, self.group, self.categories, self.exclude_categories,
            self.exclude_sources, self.impossible,
        ))

    def said(self) -> str:
        shown_types = () if self.types_from_category else self.types
        parts = [
            ("type", shown_types), ("category", self.categories),
            ("exclude-category", self.exclude_categories),
            ("source", self.sources), ("exclude-source", self.exclude_sources),
            ("confidence", self.confidences), ("reviewed", self.reviewed),
            ("state", self.states), ("group", (self.group,) if self.group else ()),
        ]
        now = [as_of(self.calendar)] if self.calendar and any(c.asked for c in self.conditions) else []
        return mask_values("; ".join([f"{name} {' or '.join(given)}" for name, given in parts if given] + ["in force"] * self.in_force + [
            c.said() for c in self.conditions] + now))

    @property
    def times(self) -> bool:
        return any(c.field in TIMES.values() for c in self.conditions)

    def asks(self, time: str) -> bool:
        """`time`: a value of TIMES."""
        return any(c.field == time for c in self.conditions)

    @property
    def fits_passages(self) -> bool:
        """Whether a passage has all that is asked for: a source and the date of its text. The rest only a row has."""
        rows_only = (
            self.types, self.confidences, self.reviewed, self.states, self.in_force,
            self.ids, self.group, self.categories, self.exclude_categories, self.impossible,
        )
        return not any(rows_only) and all(c.field in TIMES.values() for c in self.conditions)

    def by_date(self, changed: str | None, put_in: str | None) -> tuple[bool, list[str]]:
        """(whether a passage may be found whose text last changed then in its original, and that was put into the wiki then; the
        dates asked for that nobody knows of it)."""
        held = [(c.field, c.holds(changed if c.field == TIMES["updated"] else put_in)) for c in self.conditions if c.field in TIMES.values()]
        blank = [name for name, yes in held if yes is None]
        return all(yes or yes is None and self.include_unknown for _, yes in held), blank


def settled(where: Where, nodes: Mapping[str, dict[str, Any]], states: Mapping[str, str], in_force: Collection[str], value: Value) -> Where:
    """The states as rows: whether a decision holds is worked out for each answer, and a store has only what is recorded."""
    ids = list(where.ids)
    if where.states:
        ids.append(frozenset(i for i, state in states.items() if state in where.states))
    if where.in_force:
        ids.append(frozenset(in_force))
    for c in (c for c in where.conditions if c.field == "state"):
        ids.append(frozenset(
            i for i, n in nodes.items()
            if (yes := c.holds(value(n, "state"))) or yes is None and where.include_unknown and n["type"] in c.types
        ))
    return replace(where, states=(), in_force=False, conditions=tuple(c for c in where.conditions if c.field != "state"), ids=tuple(ids))


@dataclass(frozen=True)
class Page:
    """Which part of what was found is shown, and in what order: rows without a value for `by` come last, equal ones by id."""

    by: str = ""  # a declared field; "" is the rank for a question, else the id
    desc: bool = False
    limit: int = 20
    after: str = ""  # the id of the last row that was shown

    def order(self, ids: Collection[str], held: Callable[[str], Any]) -> list[str]:
        known = [i for i in sorted(ids) if held(i) is not None]
        return sorted(known, key=held, reverse=self.desc) + [i for i in sorted(ids) if held(i) is None]


@dataclass(frozen=True)
class Filtered:
    """What a filter did, for the reader."""

    said: str
    matched: int
    unknown: Mapping[str, int]  # field -> rows that would match but for a value that nobody recorded
    unknown_shown: bool = False
    order: str = ""
    next: str = ""  # give it to --after for the next page
    passages: int = 0  # passages that match the question and that the filter could not judge: left out
    undated: bool = False  # it asks a passage for its source and date only: those left out have no such date, and show when asked
    texts: bool = False  # of a list without a question and without rows: there are passages, which nobody judged
    short: tuple[str, ...] = ()  # why the list may lack rows: a library that is used and not read, and one place

    def to_dict(self) -> dict[str, Any]:
        return {
            "conditions": self.said, "matched": self.matched, ("unknown" if self.unknown_shown else "left_out_unknown"): dict(self.unknown),
            "sort": self.order, "next": self.next, **({"passages": self.passages} if self.passages else {}), **({"texts": self.texts} if self.texts else {}),
            **({"may_be_short": list(self.short)} if self.short else {}),
        }


def as_of(calendar: Calendar) -> str:
    now = calendar.now.isoformat(timespec="seconds")
    return f"now {now}" + ("" if now.endswith(calendar.zone) else f" {calendar.zone}")


# The dates of a row in the steps of a plan, by the names they have in an answer.
STEP_TIMES = {"recorded_at": TIMES["updated"], "first_recorded_at": TIMES["created"]}


def in_time(where: str, calendar: Calendar | None, name: str, op: str, wanted: Any) -> Callable[[str | None], bool]:
    """The test of a `Filter` step on one of `STEP_TIMES`. A row without a date passes none."""
    if op not in _ORDER or not isinstance(wanted, str):
        raise FilterError(f"{where}: {name} is a moment; compare it by >=, >, <= or < with {GIVE_DATE}")
    if calendar is None:
        raise FilterError(f"{where}: {name} needs a clock, and this search has none")
    _, stored, _ = bound(calendar, f"{where}: {name}{'-until' if op in ('<=', '>') else '-since'}", wanted)
    whole = op in ("<=", ">") and "T" not in wanted.upper()  # then `stored` is the start of the next day
    return {
        ">=": lambda held: held is not None and held >= stored, "<": lambda held: held is not None and held < stored,
        "<=": lambda held: held is not None and (held < stored if whole else held <= stored),
        ">": lambda held: held is not None and (held >= stored if whole else held > stored),
    }[op]


def bound(calendar: Calendar, option: str, text: str) -> tuple[str, str, str]:
    """(comparison, the moment as it is stored, the moment as it is shown) for `--x-since` or `--x-until`."""
    found = calendar.until(text) if option.endswith("-until") else (at, True) if (at := calendar.since(text)) else None
    if not found:
        raise FilterError(f"{option}: give {GIVE_DATE}, or a full time with its zone such as 2026-12-01T09:00:00+09:00; {text!r} is not")
    moment, counts = found
    try:
        stored = as_text(moment)
    except OverflowError:
        raise FilterError(f"{option}: {text!r} is out of range") from None
    return ">=" if option.endswith("-since") else "<=" if counts else "<", stored, moment.isoformat()


def read_times(calendar: Calendar, types: Collection[str], given: Mapping[str, str | None]) -> tuple[Condition, ...]:
    """`given`: `created_since`, `updated_until` and so on -> what was written."""
    out = []
    for option, text in given.items():
        if text is None:
            continue
        field, way = option.split("_")
        op, stored, shown = bound(calendar, f"--{field}-{way}", text)
        out.append(Condition(TIMES[field], op, (stored,), tuple(types), "" if text == shown else text, shown))
    return tuple(out)


def read_page(pack: Pack, where: Where, *, sort: str | None, desc: bool, limit: int | None, after: str | None, asc: bool = False) -> Page:
    by = "" if sort in (None, "rank") else str(sort)
    if by in TIMES:
        by, desc = TIMES[by], not asc  # the newest first
    elif by:
        fields = declared(pack, () if where.impossible else where.types)
        if by not in fields:
            raise FilterError(f"cannot sort by {by!r}; there are: {', '.join(['rank', *TIMES, *sorted(fields)])}")
        if len(fields[by]) > 1:
            raise FilterError(f"the field {by!r} is not the same in all types: name the type")
    if limit is not None and not 1 <= limit <= pack.max_rows:
        raise FilterError(f"--limit goes from 1 to {pack.max_rows}, the row budget of the pack; use --after <next> for the next page")
    if desc and not by:
        raise FilterError("--desc needs --sort with a field")
    return Page(by, desc, limit or min(20, pack.max_rows), after or "")


def _listed(what: str, given: str, allowed: Collection[str]) -> tuple[str, ...]:
    parts = tuple(dict.fromkeys(v for part in given.split(",") if (v := part.strip())))
    wrong = [p for p in parts if allowed and p not in allowed]
    if wrong or not parts:
        there = f"; there are: {', '.join(allowed)}" if allowed else ""
        raise FilterError(f"unknown {what} {', '.join(map(repr, wrong)) or repr(given)}{there}")
    return parts


def _narrow_categories(
    pack: Pack,
    types: str | None,
    categories: str | None,
    exclude_categories: str | None,
) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...], bool, bool]:
    """Return `(effective_types, cats, ex_cats, impossible, from_category)`."""
    all_types = tuple(sorted(_types(pack)))
    explicit = _listed("type", types, all_types) if types is not None else ()
    cats = _listed("category", categories, CATEGORIES) if categories is not None else ()
    ex_cats = _listed("category", exclude_categories, CATEGORIES) if exclude_categories is not None else ()
    cat_types = set(pack.types_in_categories(cats)) if cats else set()
    ex_types = set(pack.types_in_categories(ex_cats)) if ex_cats else set()

    if types is not None and categories is not None:
        effective = tuple(t for t in explicit if t in cat_types)
    elif types is not None:
        effective = explicit
    elif categories is not None:
        effective = tuple(t for t in all_types if t in cat_types)
    elif ex_types:
        effective = tuple(t for t in all_types if t not in ex_types)
    else:
        effective = ()

    if ex_types and effective:
        effective = tuple(t for t in effective if t not in ex_types)
    impossible = bool((categories is not None or (exclude_categories is not None and ex_types)) and not effective)
    from_category = types is None and (categories is not None or bool(ex_types))
    return effective, cats, ex_cats, impossible, from_category


def read_where(
    pack: Pack, *, types: str | None = None, sources: str | None = None, confidence: str | None = None,
    reviewed: str | None = None, state: str | None = None, in_force: bool = False, conditions: Collection[str] = (),
    include_unknown: bool = False, calendar: Calendar | None = None, times: Mapping[str, str | None] = {}, group: str | None = None,
    categories: str | None = None, exclude_categories: str | None = None, exclude_sources: str | None = None,
) -> Where:
    """The options of a command, checked against the pack; which sources there are is checked with the rows."""
    kinds, cats, ex_cats, impossible, from_cat = _narrow_categories(pack, types, categories, exclude_categories)
    if (state is not None or in_force) and not impossible and not any(pack.node_types[t].role == DECISION for t in kinds or pack.node_types):
        raise FilterError("a state belongs to decisions, and " + ("the types asked for are none" if kinds else "this pack has none"))
    if group is not None and not group.strip():
        raise FilterError("--group needs the key of a group")
    cond_types: Collection[str] = () if impossible else kinds
    return Where(
        kinds,
        _listed("source", sources, ()) if sources is not None else (),
        _listed("confidence", confidence, CONFIDENCE_VALUES) if confidence is not None else (),
        _listed("review", reviewed, REVIEWED) if reviewed is not None else (),
        _listed("state", state, STATES) if state is not None else (),
        in_force,
        (*tuple(parse_condition(text, pack, cond_types, calendar) for text in conditions),
         *(read_times(calendar, cond_types or sorted(_types(pack)), times) if calendar else ())),
        include_unknown,
        calendar=calendar,
        group=(group or "").strip(),
        categories=cats,
        exclude_categories=ex_cats,
        exclude_sources=_listed("exclude-source", exclude_sources, ()) if exclude_sources is not None else (),
        impossible=impossible,
        types_from_category=from_cat,
    )


def _blob(row: Mapping[str, Any], column: str) -> dict[str, Any]:
    try:
        held = json.loads(row.get(column) or "{}")
    except ValueError:
        return {}
    return held if isinstance(held, dict) else {}


def fields_of(row: Mapping[str, Any]) -> dict[str, Any]:
    """The columns of a row, then its attributes or, without any, what its place and anchor say."""
    inside = [_blob(row, "attrs_json")] if "attrs_json" in row else [_blob(row, "locator_json"), _blob(row, "anchor_json")]
    out = dict(row)
    for held in inside:
        for name, value in held.items():
            out.setdefault(name, value)
    return out


def kind(value: Any) -> str:
    if value is None:
        return "nothing"
    if isinstance(value, bool):
        return "true or false"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "a text"
    return "a list" if isinstance(value, (list, tuple)) else "an object"


def declared_for(row: Mapping[str, Any], name: str, pack: Pack) -> FieldSpec | None:
    spec = pack.node_types.get(str(row.get("type"))) if "attrs_json" in row else None
    return spec.fields.get(name) if spec else None


def argument(op: str, out: str, args: Mapping[str, Any], name: str) -> Any:
    if name not in args:
        raise FilterError(f"{op} {out!r} needs `{name}`")
    return args[name]


def check_field(where: str, items: Iterable[dict[str, Any]], name: str, value: Value, pack: Pack) -> None:
    """A row has the fields it holds and those the pack declares for its type. Without a row in hand all passes."""
    there: set[str] = set()
    for row in items:
        spec = pack.node_types.get(str(row.get("type"))) if "attrs_json" in row else None
        held = {**dict.fromkeys(spec.fields if spec else ()), **fields_of(row)}
        if name in held or value(row, name) is not None:
            return
        there |= {k for k, v in held.items() if not k.endswith("_json") and kind(v) not in ("a list", "an object")}
    if there:
        raise FilterError(f"{where}: no row in hand has the field {name!r}; fields there are: {', '.join(map(in_text, sorted(there)))}")


def matches(where: str, row: Mapping[str, Any], name: str, held: Any, op: str, wanted: Any, spec: FieldSpec | None = None) -> bool:
    """A row without a value matches nothing but `== null` and `!= <value>`. `spec`: what the pack declares."""
    if op in ("contains", "~"):
        return held is not None and str(wanted).lower() in str(held).lower()
    if op == "in":
        if not isinstance(wanted, list) or not wanted:
            raise FilterError(f"{where}: `in` needs a list of values for the field {name!r}")
        return any([matches(where, row, name, held, "==", one, spec) for one in wanted])
    if op not in ("==", "=", "!=", *_ORDER):
        raise FilterError(f"{where}: unknown comparison {op!r}; there are ==, !=, <, <=, >, >=, in, contains")
    if spec and spec.field_type == "date" and isinstance(wanted, str) and not is_day(wanted):
        raise FilterError(f"{where}: {name} is {_GIVE['date']}; {wanted!r} is not")
    if op in _ORDER and kind(wanted) not in _ORDERED:
        raise FilterError(f"{where}: {op} needs a text or a number for the field {name!r}, and the plan gives {kind(wanted)}")
    if held is not None and wanted is not None and kind(held) != kind(wanted):
        one = row.get("id") or row.get("chunk_id") or "a row"
        raise FilterError(f"{where}: unlike values for the field {name!r}: {one} holds {kind(held)} and the plan gives {kind(wanted)}")
    if op in _ORDER:
        return held is not None and _ORDER[op](held, wanted)
    return (held == wanted) != (op == "!=")


def in_order_of(where: str, items: list[dict[str, Any]], name: str, value: Value, desc: bool) -> list[dict[str, Any]]:
    kinds = sorted({kind(v) for r in items if (v := value(r, name)) is not None})
    if len(kinds) > 1 or not set(kinds) <= set(_ORDERED):
        raise FilterError(f"{where}: the values of the field {name!r} cannot be put in order: the rows hold {' and '.join(kinds)}")
    empty = "" if kinds == ["a text"] else 0
    return sorted(items, key=lambda r: ((v := value(r, name)) is None, empty if v is None else v), reverse=desc)
