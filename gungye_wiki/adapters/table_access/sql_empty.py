"""One SELECT, read by `sqlglot`, while one value in it is empty: is the row still there, and what does each result hold.

Every column has the name of its table (`qualify`). A form that is not known here gives "it may be anything", and a
form that changes how rows are put together stops the reading (`Unsettled`)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from functools import cached_property, reduce

from sqlglot import exp
from sqlglot.optimizer.scope import Scope, find_all_in_scope, walk_in_scope

from gungye_wiki.domain.value_use import (
    NO,
    NULL,
    SOME,
    YES,
    Held,
    Truth,
    both,
    either,
    goes_through,
    is_word,
    mixed,
    opposite,
)

EMPTY = Held(frozenset({NULL}), touched=True)
_SOME, _BOTH = frozenset({SOME}), frozenset({NULL, SOME})
_COMPARES = (exp.EQ, exp.NEQ, exp.LT, exp.LTE, exp.GT, exp.GTE, exp.Like, exp.ILike, exp.RegexpLike, exp.SimilarTo, exp.Glob)
_WHOLE_ROWS = (exp.Any, exp.All, exp.Tuple, exp.Array)  # a comparison with these has rules of its own for NULL
_PASSES_NULL = (  # NULL when one part is NULL
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.IntDiv, exp.Neg, exp.DPipe, exp.Lower, exp.Upper, exp.Trim, exp.Length, exp.Abs,
    exp.Round, exp.Floor, exp.Ceil, exp.Substring, exp.Cast, exp.Date, exp.Collate, exp.Interval)
_NEVER_NULL = (exp.Add, exp.Sub, exp.Mul, exp.Neg, exp.DPipe, exp.Lower, exp.Upper, exp.Trim, exp.Length, exp.Abs, exp.Collate)  # unless a part is
_SKIPS_NULL = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max, exp.GroupConcat)
_GIVEN_BY_THE_SERVER = (exp.CurrentTimestamp, exp.CurrentDate, exp.CurrentTime, exp.Uuid)
PARAMS = (exp.Placeholder, exp.Parameter)


class Unsettled(Exception):
    """The statement has a form that is not read here."""


@dataclass(frozen=True)
class Facts:
    """What is known of the tables: by the name that each has in the tree, whether a column takes NULL."""

    nullable: Mapping[str, Mapping[str, bool | None]]
    dialect: str


@dataclass(frozen=True)
class Result:
    out: bool  # the result is the same as without the row
    sure: bool  # the row gets through, when the other columns are right
    columns: tuple[tuple[str, Held], ...]


def param_key(node: exp.Expr) -> str:
    """`?` is another value each time, a named one is always the same."""
    return f"param {node.sql()}" if node.args.get("this") is not None else f"param {id(node)}"


def parts_of(e: exp.Expr) -> list[exp.Expr]:
    found = [x for v in e.args.values() for x in (v if isinstance(v, list) else [v])]
    return [x for x in found if isinstance(x, exp.Expr) and not isinstance(x, (exp.Var, exp.DataType, exp.Identifier))]


def params_in(e: exp.Expr) -> list[exp.Expr]:
    """Those of this SELECT, not of one inside it."""
    return [x for x in walk_in_scope(e) if isinstance(x, PARAMS)]


def conjuncts(e: exp.Expr) -> Iterator[exp.Expr]:
    while isinstance(e, exp.Paren):
        e = e.this
    if isinstance(e, exp.And):
        yield from conjuncts(e.this)
        yield from conjuncts(e.expression)
    else:
        yield e


def _settled(op: exp.Expr, left: Held, right: Held) -> str | None:
    """YES or NO for two constants, where no setting of the server can make it another one."""
    if left.literal is None or right.literal is None:
        return None
    (one, text), (other, other_text) = left.literal, right.literal
    if text != other_text:
        return None
    if not text:
        try:
            a, b = Decimal(one), Decimal(other)
        except InvalidOperation:
            return None
        answers: dict[type[exp.Expr], bool] = {exp.EQ: a == b, exp.NEQ: a != b, exp.LT: a < b, exp.LTE: a <= b, exp.GT: a > b, exp.GTE: a >= b}
        known = answers.get(type(op))
        return None if known is None else YES if known else NO
    if isinstance(op, (exp.EQ, exp.NEQ)) and (one == other or not one.strip() and not other.strip() or bool(one.strip()) != bool(other.strip())):
        if one != other and not one.strip() and not other.strip():
            return None  # spaces at the end count in one database and not in another
        return YES if (one == other) == isinstance(op, exp.EQ) else NO
    return None


@dataclass(frozen=True)
class Empty:
    """One SELECT while something in it is empty. `columns`: what hangs on it, by (alias, column)."""

    facts: Facts
    scope: Scope
    columns: Mapping[tuple[str, str], Held] = field(default_factory=dict)
    params: frozenset[str] = frozenset()
    inner: Mapping[int, Held] = field(default_factory=dict)  # what a SELECT inside gives, where it hangs on the value
    outer: Empty | None = None
    kept: frozenset[tuple[str, str]] = frozenset()  # NULL never gets through the conditions
    gone: str = ""  # an alias without a row, as an outer join leaves it
    keys: tuple[str, ...] | None = None  # the text of the group keys, in a SELECT with groups
    in_having: bool = False

    # --- where a column comes from ---

    @cached_property
    def sources(self) -> dict[str, exp.Table | Scope]:
        return {alias: source for alias, (_, source) in self.scope.selected_sources.items()}

    @cached_property
    def _around(self) -> Empty | None:
        return self.outer or (Empty(self.facts, self.scope.parent) if self.scope.is_subquery and self.scope.parent else None)

    def _takes_null(self, alias: str, name: str) -> bool | None:
        """None: not known."""
        source = self.sources.get(alias)
        if source is None:
            return self._around._takes_null(alias, name) if self._around else None
        if self.scope.is_null_extended(alias):
            return True
        return self.facts.nullable.get(source.name, {}).get(name) if isinstance(source, exp.Table) else None

    def _column(self, e: exp.Column) -> Held:
        alias, name = e.table, e.name
        if alias not in self.sources:
            return self._around._column(e) if self._around else Held()
        if alias == self.gone:
            return EMPTY
        if (held := self.columns.get((alias, name))) is not None:
            return held
        return Held(_SOME if (alias, name) in self.kept or self._takes_null(alias, name) is False else _BOTH)

    # --- values ---

    def value(self, e: exp.Expr) -> Held:
        if isinstance(e, (exp.Paren, exp.Alias)):
            return self.value(e.this)
        if self.keys is not None:
            if e.sql() in self.keys:
                return replace(self, keys=None).value(e)
            if isinstance(e, exp.AggFunc):
                held = replace(self, keys=None).counted(e)
                return Held(touched=True) if self.in_having and held.touched and not held.uncounted else held
            if isinstance(e, exp.Column):  # not a key: any row of the group may give it
                return Held(touched=self._column(e).touched)
        if isinstance(e, exp.Null):
            return Held(frozenset({NULL}))
        if isinstance(e, exp.Literal):
            return Held(_SOME, literal=(str(e.this), bool(e.is_string)))
        if isinstance(e, (exp.Boolean, *_GIVEN_BY_THE_SERVER)):
            return Held(_SOME)
        if isinstance(e, exp.Column):
            return self._column(e)
        if isinstance(e, PARAMS):
            return EMPTY if param_key(e) in self.params else Held()
        if isinstance(e, (exp.Subquery, exp.Query)):
            return self._nested(e)
        if isinstance(e, (exp.Predicate, exp.Connector, exp.Not, exp.Escape)):
            t = self.truth(e)
            return Held(frozenset(NULL if x == NULL else SOME for x in t.may), t.touched)
        return self._made(e)

    def _made(self, e: exp.Expr) -> Held:
        if isinstance(e, exp.Coalesce):
            return self._first(self.value(x) for x in (e.this, *e.expressions))
        if isinstance(e, exp.Case):
            return self._case(e)
        if isinstance(e, exp.If):
            return self._chosen([(self.truth(e.this), e.args.get("true"))], e.args.get("false"))
        if isinstance(e, exp.Window):
            return self._window(e)
        if isinstance(e, exp.Filter):
            return self._filter(e)
        parts = [self.value(x) for x in parts_of(e)]
        some = all(p.is_some for p in parts)
        if isinstance(e, exp.Nullif):
            return mixed(parts, {NULL} if parts[0].is_null or _settled(exp.EQ(), *parts) == YES else _BOTH)
        if isinstance(e, exp.Concat) and self.facts.dialect != "mysql":  # the others leave the NULL out
            return mixed(parts, _SOME)
        if isinstance(e, exp.ConcatWs):
            return mixed(parts, parts[0].may)
        if isinstance(e, (exp.Greatest, exp.Least)) and self.facts.dialect == "postgres":
            return mixed(parts, _SOME if any(p.is_some for p in parts) else {NULL} if all(p.is_null for p in parts) else _BOTH)
        if isinstance(e, (*_PASSES_NULL, exp.Concat, exp.Greatest, exp.Least)):
            if any(p.is_null for p in parts):
                return mixed(parts, {NULL})
            total = isinstance(e, (*_NEVER_NULL, exp.Concat, exp.Greatest, exp.Least)) and not any(isinstance(x, exp.Interval) for x in parts_of(e))
            return mixed(parts, _SOME if some and total else _BOTH, self._constant(e, parts))
        return mixed(parts, _BOTH)

    @staticmethod
    def _constant(e: exp.Expr, parts: list[Held]) -> tuple[str, bool] | None:
        """`TRIM('')`, `LENGTH('')`, `-1`: only where every database gives the same."""
        if len(parts) != 1 or (literal := parts[0].literal) is None:
            return None
        text, is_text = literal
        if is_text and not text:
            return ("0", False) if isinstance(e, exp.Length) else ("", True) if isinstance(e, (exp.Trim, exp.Lower, exp.Upper)) else None
        return (f"-{text}", False) if isinstance(e, exp.Neg) and not is_text and text[:1].isdigit() else None

    def _first(self, values: Iterable[Held]) -> Held:
        """The first that is not NULL."""
        seen: list[Held] = []
        some = False
        for held in values:
            seen.append(held)
            if held.is_some:
                return mixed(seen, _SOME, None if some else held.literal)
            some |= SOME in held.may
        return mixed(seen, _BOTH if some else {NULL})

    def _case(self, e: exp.Case) -> Held:
        on = e.args.get("this")
        asked = [self._compared(exp.EQ(), on, w.this) if on is not None else self.truth(w.this) for w in e.args["ifs"]]
        return self._chosen(list(zip(asked, (w.args.get("true") for w in e.args["ifs"]))), e.args.get("default"))

    def _chosen(self, ways: list[tuple[Truth, exp.Expr | None]], otherwise: exp.Expr | None) -> Held:
        found: list[Held] = []
        asked = [Held(_SOME, t.touched) for t, _ in ways]
        for t, then in ways:
            if YES in t.may and then is not None:
                found.append(self.value(then))
            if t.may == {YES}:
                break
        else:
            found.append(self.value(otherwise) if otherwise is not None else Held(frozenset({NULL})))
        literal = found[0].literal if len(found) == 1 else None
        return mixed([*found, *asked], frozenset().union(*(h.may for h in found)), literal)

    # --- groups and windows ---

    def counted(self, e: exp.Expr) -> Held:
        """An aggregate, asked with the columns of one row. NULL is no part of the sum: the value is not counted."""
        what, single = e.this, True
        beside = [x for x in parts_of(e) if x is not what]
        while isinstance(what, (exp.Distinct, exp.Order)):
            if isinstance(what, exp.Order):
                beside += what.expressions
                what = what.this
            else:
                single = len(what.expressions) == 1
                beside += parts_of(what)[1:] if single else parts_of(what)
                what = what.expressions[0] if single else exp.Tuple(expressions=[])
        held = Held(_SOME) if isinstance(what, exp.Star) else self.value(what)
        always = isinstance(e, exp.Count)
        touched = any(self._touches(x) for x in beside)
        if touched or not single or not isinstance(e, _SKIPS_NULL):
            return Held(touched=touched or held.touched)
        if not held.touched:
            return Held(_SOME if always else _BOTH)
        if held.is_null or held.uncounted:
            return Held(_SOME if always else _BOTH, touched=True, uncounted=True)
        return Held(_SOME if held.is_some else _BOTH, touched=True)

    def _aggregate(self, e: exp.Expr) -> Held:
        if isinstance(e, exp.Filter):
            return self._filter(e)
        return replace(self, keys=None).counted(e) if isinstance(e, exp.AggFunc) else mixed([self.value(x) for x in parts_of(e)], _BOTH)

    def _filter(self, e: exp.Filter) -> Held:
        """`COUNT(*) FILTER (WHERE ..)`"""
        row = replace(self, keys=None)
        asked, held = row.truth(e.expression.this), self._aggregate(e.this)
        always = _SOME if isinstance(e.this, exp.Count) else _BOTH
        if asked.touched and YES not in asked.may or held.uncounted:
            return Held(always, touched=True, uncounted=True)
        return Held(always if not (asked.touched or held.touched) else _BOTH, touched=asked.touched or held.touched)

    def _window(self, e: exp.Window) -> Held:
        beside = [x for x in parts_of(e) if x is not e.this]
        if e.args.get("alias") is not None or isinstance(e.args.get("over"), exp.Expr):
            beside += self.scope.expression.args.get("windows") or []  # `OVER w`: the window stands at the end
        touched = any(self._touches(x) for x in beside)
        held = self._aggregate(e.this)
        if touched or self.keys is not None or e.args.get("spec") is not None or not isinstance(e.this, (exp.AggFunc, exp.Filter)):
            return Held(touched=touched or held.touched)
        return held

    def _touches(self, e: exp.Expr) -> bool:
        return any(self.value(x).touched for x in e.find_all(exp.Column, *PARAMS)) or any(self._nested(x).touched for x in e.find_all(exp.Query))

    # --- a SELECT inside ---

    def _scope_of(self, query: exp.Expr) -> Scope | None:
        return next((s for s in self.scope.subquery_scopes if s.expression is query), None)

    def _nested(self, e: exp.Expr) -> Held:
        """The value of `(SELECT ..)`; without a row it is NULL."""
        query = e.unnest()
        if (held := self.inner.get(id(query))) is not None:
            return held
        if not self._hangs(query):
            return Held()
        return Held(frozenset({NULL}) if self._no_row(query) else _BOTH, touched=True)

    def _hangs(self, query: exp.Expr) -> bool:
        """Whether a SELECT that no followed row is in still names the empty value."""
        found = self._scope_of(query)
        if found is None:
            return any(self._column(c).touched for c in query.find_all(exp.Column)) or any(param_key(p) in self.params for p in query.find_all(*PARAMS))
        return any(self._column(c).touched for c in found.external_columns) or any(param_key(p) in self.params for p in query.find_all(*PARAMS))

    def _no_row(self, query: exp.Expr) -> bool:
        found = self._scope_of(query)
        if self.keys is not None:
            return False  # which row of the group is asked for is not known
        if found is None or not isinstance(found.expression, exp.Select) or found.expression.args.get("group") is None and aggregates(found.expression):
            return False
        return Empty(self.facts, found, params=self.params, outer=self).select(None).out

    # --- conditions ---

    def truth(self, e: exp.Expr) -> Truth:
        found = self._plain(e)
        return opposite(found) if e.args.get("negate") else found

    def _plain(self, e: exp.Expr) -> Truth:
        if isinstance(e, exp.Paren):
            return self.truth(e.this)
        if isinstance(e, exp.And):
            return both(self.truth(e.this), self.truth(e.expression))
        if isinstance(e, exp.Or):
            return either(self.truth(e.this), self.truth(e.expression))
        if isinstance(e, exp.Not):
            return opposite(self.truth(e.this))
        if isinstance(e, exp.Boolean):
            return Truth(frozenset({YES if e.this else NO}), frozenset({YES if e.this else NO}))
        if isinstance(e, exp.Escape):
            return self.truth(e.this)
        if isinstance(e, exp.Is):
            return self._is(e)
        if isinstance(e, exp.Exists):
            return self._exists(e)
        if isinstance(e, (exp.NullSafeEQ, exp.NullSafeNEQ)):
            return self._same(e)
        if isinstance(e, exp.In):
            return self._in(e)
        if isinstance(e, exp.Between):
            parts = [self.value(e.this), self.value(e.args["low"]), self.value(e.args["high"])]
            may = {NULL} if parts[0].is_null else {NULL, NO} if any(p.is_null for p in parts) else {YES, NO} | {NULL for p in parts if NULL in p.may}
            return self._open(e, parts, may)
        if isinstance(e, _COMPARES):
            return self._compared(e, e.this, e.expression)
        if isinstance(e, (exp.Predicate, exp.Connector)):
            return self._open(e, [self.value(x) for x in parts_of(e)], {YES, NO, NULL})
        held = self.value(e)
        zero = _settled(exp.EQ(), held, Held(literal=("0", False)))
        may = {NULL} if held.is_null else {NO if zero == YES else YES} if zero else {YES, NO} | (held.may & {NULL})
        return self._open(e, [held], may)

    def _open(self, e: exp.Expr | Sequence[exp.Expr], parts: list[Held], may: Iterable[str]) -> Truth:
        """A comparison that is one of `may`. It is up to the other columns only when the followed value is not in it."""
        found, touched = frozenset(may), any(p.touched for p in parts)
        if len(found) == 1:
            return Truth(found, found, touched)
        names = frozenset(
            f"{x.table}.{x.name}" if isinstance(x, exp.Column) else param_key(x) if isinstance(x, PARAMS) else str(id(x))
            for part in ([e] if isinstance(e, exp.Expr) else e) for x in part.find_all(exp.Column, exp.Query, *PARAMS))
        return Truth(found, found if names and not touched else frozenset(), touched, (names,) if names else ())

    def _compared(self, op: exp.Expr, *sides: exp.Expr) -> Truth:
        parts = [self.value(x) for x in sides]
        if any(isinstance(x.unnest(), _WHOLE_ROWS) for x in sides):
            return self._open(sides, [*parts, Held(touched=any(self._touches(x) for x in sides))], {YES, NO, NULL})
        if any(p.is_null for p in parts):
            return self._open(sides, parts, {NULL})
        if (known := _settled(op, *parts)) is not None:
            return self._open(sides, parts, {known})
        return self._open(sides, parts, {YES, NO} | {NULL for p in parts if NULL in p.may})

    def _is(self, e: exp.Is) -> Truth:
        right = e.expression
        if isinstance(right, exp.Boolean):
            return is_word(self.truth(e.this), YES if right.this else NO)
        held = self.value(e.this)
        if not isinstance(right, exp.Null) or isinstance(e.this.unnest(), _WHOLE_ROWS):
            return self._open(e, [held, self.value(right)], {YES, NO})
        found = self._open(e, [held], {YES if x == NULL else NO for x in held.may})
        column = e.this.unnest()
        known = isinstance(column, exp.Column) and self._takes_null(column.table, column.name)
        return found if len(found.may) == 1 or known else Truth(found.may, found.can - {YES}, found.touched, found.free)

    def _same(self, e: exp.Expr) -> Truth:
        """`<=>`, `IS [NOT] DISTINCT FROM`: two empty values are the same, and it is never NULL."""
        parts = [self.value(e.this), self.value(e.expression)]
        if all(p.is_null for p in parts):
            may = {YES}
        elif any(p.is_null for p in parts) and any(p.is_some for p in parts):
            may = {NO}
        else:
            may = {known} if (known := _settled(exp.EQ(), *parts)) else {YES, NO}
        found = self._open(e, parts, may)
        return found if isinstance(e, exp.NullSafeEQ) else opposite(found)

    def _in(self, e: exp.In) -> Truth:
        held, listed = self.value(e.this), [self.value(x) for x in e.expressions]
        query = e.args.get("query")
        if query is not None or e.args.get("unnest") is not None or e.args.get("field") is not None or isinstance(e.this.unnest(), _WHOLE_ROWS):
            touched = Held(touched=any(self._touches(x) for x in parts_of(e)) or query is not None and self._nested(query).touched)
            return self._open(e, [held, touched], {NO, NULL} if held.is_null else {YES, NO, NULL})  # with no row in there it is NO, not NULL
        if held.is_null and listed:
            return self._open(e, [held], {NULL})
        if listed and all(x.is_null for x in listed):
            return self._open(e, [held, *listed], {NULL})
        may = {YES, NULL} if any(x.is_null for x in listed) else {YES, NO} | {NULL for x in (held, *listed) if NULL in x.may}
        return self._open(e, [held, *listed], may)

    def _exists(self, e: exp.Exists) -> Truth:
        query = e.this.unnest()
        hangs = id(query) in self.inner or self._hangs(query)
        if hangs and id(query) not in self.inner and self._no_row(query):
            return self._open(e, [Held(touched=True)], {NO})
        return self._open(e, [Held(touched=hangs)], {YES, NO})

    # --- the rows ---

    def _joins(self) -> list[exp.Join]:
        tree = self.scope.expression
        joins: list[exp.Join] = tree.args.get("joins") or []
        start = tree.args.get("from_")
        for each in [*([start.this] if start is not None else []), *(j.this for j in joins)]:
            if isinstance(each, (exp.Lateral, exp.Unnest)) or each.args.get("joins") or not isinstance(each, (exp.Table, exp.Subquery)):
                raise Unsettled("a form of join")
        for join in joins:
            if join.args.get("using") or join.args.get("method") or join.kind not in ("", "INNER", "CROSS", "OUTER", "STRAIGHT", "JOIN"):
                raise Unsettled("a form of join")
        return joins

    def _filters(self, alias: str | None) -> list[tuple[exp.Expr, bool]]:
        """The conditions that take the row of `alias` out when they are not true; whether what is left without it is the
        same is asked again for all but the outer join that adds it."""
        tree, joins = self.scope.expression, self._joins()
        start = tree.args.get("from_")
        order = [x.alias_or_name for x in ([start.this] if start is not None else []) + [j.this for j in joins]]
        at = order.index(alias) if alias is not None else -1
        found: list[tuple[exp.Expr, bool]] = []
        for n, join in enumerate(joins, 1 if start is not None else 0):
            on, side = join.args.get("on"), join.side
            if on is None:
                continue
            if side == "" or side == "LEFT" and at == n or side == "RIGHT" and 0 <= at < n:
                found.append((on, side == "LEFT"))
        if (where := tree.args.get("where")) is not None:
            found.append((where.this, False))
        return found

    @cached_property
    def _kept_by_conditions(self) -> frozenset[tuple[str, str]]:
        """Columns that are never NULL behind the conditions."""
        tree = self.scope.expression
        asked = [c for j in tree.args.get("joins") or [] if j.side == "" and j.args.get("on") is not None for c in conjuncts(j.args["on"])]
        asked += conjuncts(tree.args["where"].this) if tree.args.get("where") is not None else []
        names = {(c.table, c.name) for e in asked for c in e.find_all(exp.Column)}
        plain = Empty(self.facts, self.scope)
        return frozenset(
            name for name in names if name[0] in self.sources and not self.scope.is_null_extended(name[0])
            and any(YES not in replace(plain, columns={name: EMPTY}).truth(e).may for e in asked))

    def _takes_out(self, on: exp.Expr) -> tuple[list[Truth], bool]:
        asked = [self.truth(c) for c in conjuncts(on)]
        return asked, YES not in reduce(both, asked).may

    def select(self, alias: str | None, *, inside: bool = False) -> Result:
        """`alias`: whose row holds the empty value; None when no row of its own does. `inside`: another SELECT reads it."""
        tree = self.scope.expression
        if tree.args.get("qualify") is not None or tree.args.get("laterals") or tree.args.get("into") is not None:
            raise Unsettled("a form of SELECT")
        out, sure, asked = False, True, []
        for on, adds in self._filters(alias):
            truths, taken = self._takes_out(on)
            asked += truths
            if taken and not adds and alias is not None and self.scope.is_null_extended(alias):
                # Without its row the outer join puts an empty one in its place: is that one taken out as well?
                taken = replace(self, gone=alias)._takes_out(on)[1]
                sure = sure and taken
            out = out or taken
        group, having = tree.args.get("group"), tree.args.get("having")
        if group is not None and any(group.args.get(x) for x in ("rollup", "cube", "grouping_sets", "totals", "all")):
            raise Unsettled("sums of groups")
        grouped = self
        if group is not None or aggregates(tree):
            grouped = replace(self, keys=tuple(e.sql() for e in group.expressions) if group is not None else ())
        if having is not None:
            truths, taken = replace(grouped, in_having=True)._takes_out(having.this)
            out = out or taken and group is not None
            sure = sure and (group is not None or not any(t.touched for t in truths))
            asked += truths
        shown = replace(grouped, kept=self._kept_by_conditions)
        columns = []
        for e in tree.expressions:
            if isinstance(e, exp.Star) or isinstance(e, exp.Column) and isinstance(e.this, exp.Star):
                raise Unsettled("`*` of a table whose columns are not known")
            held = shown.value(e)
            if inside and grouped.keys is not None and held.touched and not held.uncounted and next(e.find_all(exp.AggFunc), None) is not None:
                held = Held(touched=True)  # the other rows of the group are in it as well
            columns.append((e.alias_or_name, held))
        return Result(out, sure and goes_through(asked), tuple(columns))


def aggregates(tree: exp.Expr) -> bool:
    """Whether the rows become groups; `SUM(x) OVER (..)` leaves them as they are."""
    def is_window(e: exp.Expr) -> bool:
        above = e.parent.parent if isinstance(e.parent, exp.Filter) else e.parent
        return isinstance(above, exp.Window)

    return any(not is_window(e) for e in find_all_in_scope(tree, exp.AggFunc))
