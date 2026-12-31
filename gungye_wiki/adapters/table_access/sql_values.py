"""Where the values of one SQL statement come from, where they go, and what becomes of them when they are empty.

`sqlglot` parses, and gives every column the name of its table. UPDATE, INSERT and DELETE are read as the SELECT that
picks their rows and values. What is not settled is `unconfirmed`, never left out."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope

from gungye_wiki.adapters.table_access.sql import HOLE, before_open_end, holes_are_values, prepared
from gungye_wiki.adapters.table_access.sql_empty import EMPTY, PARAMS, Empty, Facts, Result, Unsettled, param_key, params_in
from gungye_wiki.domain.db_schema import Column, TableName
from gungye_wiki.domain.table_access import Spot, SqlAt
from gungye_wiki.domain.value_use import (
    NULL,
    PASSED_ON,
    REFUSED,
    REPLACED,
    ROW_LEFT_OUT,
    UNCONFIRMED,
    ColumnOf,
    Held,
    SqlValues,
    Tables,
    ValueStep,
    together,
    word_of,
)

_PATHS = 200  # a value that takes more ways than this through one statement is not followed
_TAKES_MORE_THAN_A_VALUE = (exp.Select, exp.Connector, exp.Not, exp.Where, exp.Having, exp.Join, exp.Paren, exp.Group)  # there the text may go on
_VARIABLE = "a part of the statement from a variable"
_UNKNOWN = "the columns or the form of the statement are not settled"


def sql_at(spot: Spot, base: str, text: str) -> SqlAt:
    return SqlAt(spot, base, partial(read_values, text))


def read_values(text: str, tables: Tables, dialect: str = "") -> SqlValues:
    """The steps of every column of `tables` that the statement names. Without a dialect only what MySQL and
    PostgreSQL do alike is said."""
    if dialect:
        return _read(text, tables, dialect)
    one, other = _read(text, tables, "mysql"), _read(text, tables, "postgres")
    if not one.steps or not other.steps:  # one of them does not accept the text
        return one if one.steps else other
    words = [{(s.source, s.target, s.output): s.if_empty for s in found.steps} for found in (one, other)]
    both = dict.fromkeys([*words[0], *words[1]])
    return SqlValues(
        tuple(ValueStep(*key, words[0][key] if words[0].get(key) == words[1].get(key) else UNCONFIRMED) for key in both), one.unsure or other.unsure)


@dataclass
class _Tree:
    """A statement whose tables have names of their own, so that the same table twice is two."""

    tree: exp.Expr
    dialect: str
    named: dict[str, TableName] = field(default_factory=dict)  # name in the tree -> as the statement writes it
    columns: dict[str, dict[str, Column]] = field(default_factory=dict)  # name in the tree -> name in lower case -> column

    def of(self, table: str, column: str) -> ColumnOf:
        known = self.columns.get(table, {}).get(column.lower())
        return ColumnOf(self.named[table], known.name if known else column)

    def scope(self, query: exp.Expr) -> Scope:
        schema: dict[str, object] = {name: dict.fromkeys(found, "text") for name, found in self.columns.items() if found}
        found = build_scope(qualify(query, schema=schema, dialect=self.dialect, quote_identifiers=False))
        if found is None:
            raise Unsettled(_UNKNOWN)
        return found

    @property
    def facts(self) -> Facts:
        return Facts({t: {name: c.nullable for name, c in found.items()} for t, found in self.columns.items()}, self.dialect)


def _named(statement: exp.Expr, tables: Tables, dialect: str) -> _Tree:
    found = _Tree(statement, dialect)
    local = {c.alias.lower() for c in statement.find_all(exp.CTE)}
    for n, table in enumerate(list(statement.find_all(exp.Table))):
        if not isinstance(table.this, exp.Identifier) or HOLE in table.name or HOLE in table.db:
            raise Unsettled("a table name from a variable")
        if not table.db and table.name.lower() in local:
            if (cte := table.find_ancestor(exp.CTE)) is not None and cte.alias.lower() == table.name.lower():
                raise Unsettled("a WITH name hides a table")
            continue
        name, known = f"anc_t{n}", TableName(table.db, table.name, folds=not table.this.args.get("quoted"))
        columns = tables.get(known) or ()
        found.named[name] = known
        found.columns[name] = {c.name.lower(): c for c in columns}
        if len(found.columns[name]) != len(columns):
            raise Unsettled("two columns whose names differ in capital letters only")
        alias = table.alias or table.name
        for part in ("db", "catalog"):
            table.set(part, None)
        table.set("this", exp.to_identifier(name))
        if table.args.get("alias") is None:
            table.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
    for column in statement.find_all(exp.Column):
        if column.name.startswith(HOLE) and not column.table:
            if isinstance(column.parent, _TAKES_MORE_THAN_A_VALUE):
                raise Unsettled(_VARIABLE)
            column.replace(exp.Placeholder(this=column.name))
            continue
        for part in ("db", "catalog"):
            column.set(part, None)
    for word in statement.find_all(exp.Identifier):
        word.set("this", str(word.this).lower())
        word.set("quoted", False)
    return found


# --- the ways of one column through the SELECTs ----------------------------------------------


def _results(scope: Scope) -> list[exp.Expr]:
    query = scope.expression
    return query.selects if isinstance(query, exp.Query) else []


def _paths(facts: Facts, scope: Scope, table: str, column: str, *, inside: bool = False) -> Iterator[Result]:
    """What the row of `table` does to the result of `scope`, once for each way that it takes there."""
    arms = scope.set_operation_scopes
    if arms:
        names = [e.alias_or_name for e in _results(arms[0])]
        for arm in arms:
            for found in _paths(facts, arm, table, column, inside=inside):
                columns = tuple(zip(names, (h for _, h in found.columns)))
                if not isinstance(scope.expression, exp.Union) and not found.out:
                    columns = tuple((name, Held(touched=True)) for name in names)  # INTERSECT, EXCEPT
                yield Result(found.out, found.sure and isinstance(scope.expression, exp.Union), columns)
        return
    if not isinstance(scope.expression, exp.Select):
        raise Unsettled(_UNKNOWN)
    for alias, (_, source) in scope.selected_sources.items():
        if isinstance(source, exp.Table):
            if source.name == table:
                yield Empty(facts, scope, {(alias, column): EMPTY}).select(alias, inside=inside)
            continue
        for found in _paths(facts, source, table, column, inside=True):
            here = Empty(facts, scope, {(alias, name): h for name, h in found.columns if h.touched}).select(alias, inside=inside)
            yield Result(found.out or here.out, found.sure and here.sure, here.columns)
    for sub in scope.subquery_scopes:
        for found in _paths(facts, sub, table, column, inside=True):
            first = found.columns[0][1] if found.columns else Held()
            held = Held(touched=True)  # another row, or none, may be the one that counts
            if found.sure and not found.out and (first.is_null or first.uncounted):
                held = Held(first.may | {NULL}, True, uncounted=first.uncounted)
            here = Empty(facts, scope, inner={id(sub.expression): held}).select(None, inside=inside)
            yield Result(found.out, found.sure and here.sure and not here.out, here.columns)


def _ways(facts: Facts, scope: Scope, table: str, column: str) -> list[Result]:
    found = []
    for way in _paths(facts, scope, table, column):
        found.append(way)
        if len(found) > _PATHS:
            raise Unsettled("too many ways through the statement")
    return found


def _tables(scope: Scope) -> list[str]:
    return [s.name for part in scope.traverse() for _, s in part.selected_sources.values() if isinstance(s, exp.Table)]


def _used(scope: Scope, names: Iterable[str]) -> list[tuple[str, str]]:
    """Each (table, column) that a SELECT names, a SELECT inside included."""
    known = set(names)
    return list(dict.fromkeys(
        (source.name, c.name) for part in scope.traverse() for alias, (_, source) in part.selected_sources.items()
        if isinstance(source, exp.Table) and source.name in known for c in part.source_columns(alias)))


# --- what a target does with it -------------------------------------------------------------


@dataclass(frozen=True)
class _Target:
    at: ColumnOf
    column: Column | None  # None: its definition is not known
    dialect: str
    single: bool = False  # one row of VALUES: there MySQL refuses NULL in every mode
    ignores: bool = False  # INSERT IGNORE

    def takes(self, word: str) -> str:
        """What the column makes of a value that the statement passes on empty."""
        if word != PASSED_ON:
            return word
        if self.column is None or self.column.nullable is None or self.column.generated:
            return UNCONFIRMED
        if self.column.nullable:
            return PASSED_ON
        if self.column.auto_increment and self.dialect == "mysql":
            return REPLACED if self.single else UNCONFIRMED
        if self.ignores or self.column.auto_increment or self.dialect == "mysql" and not self.single:
            return UNCONFIRMED  # outside its strict mode MySQL stores 0 or '' in place of NULL
        return REFUSED

    def left_out(self) -> str:
        """The statement does not name the column."""
        if self.column is None or self.column.has_default or self.column.generated or self.column.auto_increment:
            return UNCONFIRMED if self.column is None or self.column.nullable is not False or self.column.generated else REPLACED
        return self.takes(PASSED_ON)


def _outputs(tree: _Tree, query: exp.Expr, targets: Sequence[_Target | None]) -> list[ValueStep]:
    """`targets`: where each result goes, by its place; None: out of the statement."""
    scope, facts = tree.scope(query), tree.facts
    steps: list[ValueStep] = []
    words: dict[int, list[str]] = {}

    def step(source: ColumnOf | None, at: int, name: str, word: str) -> None:
        target = targets[at] if at < len(targets) else None
        words.setdefault(at, []).append(word)
        steps.append(ValueStep(source, target.at if target else None, "" if target else name, target.takes(word) if target else word))

    used = _used(scope, tree.named)
    for table, column in used:
        source, ways = tree.of(table, column), _ways(facts, scope, table, column)
        # The same row can come in at another place of the statement, where nothing asks for this value.
        out = all(w.out for t in _tables(scope) if tree.named.get(t) == source.table for w in (ways if t == table else _ways(facts, scope, t, column)))
        # … and there something may refuse it: then nobody knows whether the row gets through.
        again = sum(tree.named.get(t) == source.table for t in _tables(scope)) > 1
        goes: dict[int, list[str]] = {}
        for way in ways:
            for at, (_, held) in enumerate(way.columns):
                if held.touched:
                    word = word_of(held, out=way.out, sure=way.sure)
                    goes.setdefault(at, []).append(UNCONFIRMED if word == ROW_LEFT_OUT and not out or word == PASSED_ON and again else word)
        for at, said in goes.items():
            step(source, at, ways[0].columns[at][0], together(said))
        if not goes:  # it only decides which rows are taken
            steps.append(ValueStep(source, None, "", ROW_LEFT_OUT if ways and out else UNCONFIRMED))
    if any(targets):
        for at, name, word in _from_the_program(facts, scope, words):
            step(None, at, name, word)
    return steps


def _from_the_program(facts: Facts, scope: Scope, words: Mapping[int, Sequence[str]]) -> Iterator[tuple[int, str, str]]:
    """What a target holds beside the columns that go there: parameters, constants, and NULL that no column explains."""
    arms = [scope]
    while any(a.set_operation_scopes for a in arms):
        arms = [x for a in arms for x in (a.set_operation_scopes or [a])]
    for arm in arms:
        plain = Empty(facts, arm).select(None)
        here = {id(p) for p in params_in(arm.expression)}
        elsewhere = {param_key(p) for p in scope.expression.find_all(*PARAMS) if id(p) not in here}
        for at, e in enumerate(_results(arm)):
            own = {param_key(p) for p in params_in(e)}
            if own & elsewhere:
                yield at, plain.columns[at][0], UNCONFIRMED
                own -= elsewhere
            for param in own:
                found = Empty(facts, arm, params=frozenset({param})).select(None)
                yield at, plain.columns[at][0], word_of(found.columns[at][1], out=False, sure=found.sure and not found.out)
            held = plain.columns[at][1]
            if not own and at not in words:
                yield at, plain.columns[at][0], PASSED_ON if held.is_null else REPLACED if held.is_some else UNCONFIRMED
            elif NULL in held.may and not own and set(words.get(at, ())) <= {ROW_LEFT_OUT, REPLACED}:
                yield at, plain.columns[at][0], UNCONFIRMED


# --- the statements -------------------------------------------------------------------------


def _with(statement: exp.Expr, query: exp.Expr) -> exp.Expr:
    if (given := statement.args.get("with_")) is not None:
        if query.args.get("with_") is not None:
            raise Unsettled("two WITH")
        query.set("with_", given)
    return query


def _insert(tree: _Tree, statement: exp.Insert, replaces: bool) -> list[ValueStep]:
    into = statement.this.this if isinstance(statement.this, exp.Schema) else statement.this
    if not isinstance(into, exp.Table) or into.name not in tree.named:
        raise Unsettled(_UNKNOWN)
    known = tree.columns[into.name]
    names = [x.name for x in statement.this.expressions] if isinstance(statement.this, exp.Schema) else [n for n, c in known.items()]
    if not names:
        raise Unsettled("the columns of the table are not known")
    given = statement.expression
    rows = given.expressions if isinstance(given, exp.Values) else []
    ignores = bool(statement.args.get("ignore")) or str(statement.args.get("alternative") or "").upper() not in ("", "REPLACE")

    def target(name: str) -> _Target:
        return _Target(tree.of(into.name, name), known.get(name), tree.dialect, len(rows) == 1, ignores)

    steps: list[ValueStep] = []
    queries: list[exp.Expr] = []
    if rows:
        for row in rows:
            values = row.expressions if isinstance(row, exp.Tuple) else [row]
            if len(values) != len(names):
                raise Unsettled(_UNKNOWN)
            taken = [(n, v) for n, v in zip(names, values) if not (isinstance(v, exp.Var) and v.name.upper() == "DEFAULT")]
            steps += [ValueStep(None, target(n).at, "", target(n).left_out()) for n in names if n not in [x for x, _ in taken]]
            if not taken:
                continue
            query = exp.select(*[exp.alias_(v.copy(), n) for n, v in taken])
            queries.append(query)
            steps += _outputs(tree, _with(statement, query.copy()), [target(n) for n, _ in taken])
    elif isinstance(given, (exp.Query, exp.Subquery)):
        queries.append(given.unnest())
        steps += _outputs(tree, _with(statement, given.unnest().copy()), [target(n) for n in names])
    else:
        raise Unsettled(_UNKNOWN)
    steps += [ValueStep(None, target(n).at, "", target(n).left_out()) for n in known if n not in names]
    conflict = statement.args.get("conflict")
    if conflict is not None and conflict.expressions:
        steps += _on_conflict(tree, into, conflict, queries, names, target)
    return steps


def _on_conflict(
    tree: _Tree, into: exp.Table, conflict: exp.Expr, queries: list[exp.Expr], names: list[str], target: Callable[[str], _Target]
) -> list[ValueStep]:
    """`ON DUPLICATE KEY UPDATE a = VALUES(a)`, `DO UPDATE SET a = excluded.a`: a SELECT on the new rows beside the old one."""
    old = into.alias_or_name
    conflict = conflict.copy()
    for call in list(conflict.find_all(exp.Anonymous)):
        if str(call.this).upper() == "VALUES" and len(call.expressions) == 1:
            call.replace(exp.column(call.expressions[0].name, table="excluded"))
    for column in conflict.find_all(exp.Column):
        if not column.table:
            column.set("table", exp.to_identifier(old))
    pairs = _pairs(conflict.expressions)
    where = conflict.args.get("where")
    if where is None:  # `a = excluded.a` stores what the INSERT would have stored
        pairs = [(n, e) for n, e in pairs if not (isinstance(e, exp.Column) and (e.table, e.name) == ("excluded", n) and n in names)]
    if not pairs:
        return []
    if len(queries) != 1:
        raise Unsettled("several rows with an update of the one that is there")
    new = queries[0].copy()
    if not isinstance(new, exp.Select) or any(isinstance(e, exp.Star) for e in new.expressions) or len(new.expressions) != len(names):
        raise Unsettled(_UNKNOWN)
    new.set("expressions", [exp.alias_(e.unalias(), n) for e, n in zip(new.expressions, names)])
    query = exp.select(*[exp.alias_(e.copy(), n) for n, e in pairs]).from_(new.subquery("excluded")).join(into.copy(), join_type="cross")
    if where is not None:
        query.set("where", where.copy())
    steps = _outputs(tree, query, [replace(target(name), single=False) for name, _ in pairs])
    return [s for s in steps if s.target is not None]


def _pairs(expressions: Sequence[exp.Expr]) -> list[tuple[str, exp.Expr]]:
    if not all(isinstance(e, exp.EQ) and isinstance(e.this, exp.Column) for e in expressions):
        raise Unsettled("a form of SET")
    return [(e.this.name, e.expression) for e in expressions]


def _rows_of(statement: exp.Expr, base: exp.Expr, beside: Sequence[exp.Expr], values: Sequence[exp.Expr]) -> exp.Select:
    """The SELECT with the rows that an UPDATE or DELETE takes."""
    first = base.copy()
    joins = [j.copy() for j in first.args.get("joins") or []]
    first.set("joins", None)
    for each in beside:
        table = each.copy()
        own = [j.copy() for j in table.args.get("joins") or []]
        table.set("joins", None)
        if any(j.side in ("RIGHT", "FULL") for j in own):
            raise Unsettled("a form of join")
        joins += [exp.Join(this=table), *own]
    where = statement.args.get("where")
    query = exp.Select(expressions=list(values), from_=exp.From(this=first), joins=joins, where=where.copy() if where is not None else None)
    _with(statement, query)
    return query


def _update(tree: _Tree, statement: exp.Update) -> list[ValueStep]:
    pairs = _pairs(statement.expressions)
    start = statement.args.get("from_")
    beside = [start.this] if start is not None else []
    joined = [statement.this, *(j.this for j in statement.this.args.get("joins") or [])]
    tables = {x.alias_or_name: x.name for x in joined if isinstance(x, exp.Table) and x.name in tree.named}
    targets: list[_Target | None] = []
    changed: list[str] = []
    for e, (name, value) in zip(statement.expressions, pairs):
        if tree.dialect == "mysql" and any(c.name in changed for c in value.find_all(exp.Column)):
            raise Unsettled("MySQL reads a column that the same statement has changed already")
        changed.append(name)
        holds = [t for a, t in tables.items() if (a == e.this.table if e.this.table else name in tree.columns[t])]
        if len(tables) == 1 and not e.this.table:
            holds = list(tables.values())
        if len(holds) != 1:
            raise Unsettled("which table is written")
        targets.append(_Target(tree.of(holds[0], name), tree.columns[holds[0]].get(name), tree.dialect, ignores=bool(statement.args.get("ignore"))))
    query = _rows_of(statement, statement.this, beside, [exp.alias_(v.copy(), f"anc_v{n}") for n, (_, v) in enumerate(pairs)])
    return _outputs(tree, query, targets)


def _steps(tree: _Tree, statement: exp.Expr, replaces: bool) -> list[ValueStep]:
    if any(w.args.get("recursive") for w in statement.find_all(exp.With)):
        raise Unsettled("a WITH that reads itself")
    if any(not isinstance(c.this, exp.Query) for c in statement.find_all(exp.CTE)):
        raise Unsettled("a WITH that changes rows")
    for having in statement.find_all(exp.Having):
        made = {e.alias for e in getattr(having.parent, "expressions", ()) if isinstance(e, exp.Alias) and not (isinstance(e.this, exp.Column) and e.this.name == e.alias)}
        if any(not c.table and c.name in made for c in having.find_all(exp.Column)) and made & {n for found in tree.columns.values() for n in found}:
            raise Unsettled("a name in HAVING that is a column and a result")
    if isinstance(statement, exp.Query):
        return _outputs(tree, statement.unnest().copy(), [])
    if isinstance(statement, exp.Insert):
        return _insert(tree, statement, replaces)
    if isinstance(statement, exp.Update):
        return _update(tree, statement)
    if isinstance(statement, exp.Delete):
        listed = statement.args.get("using") or []
        return [ValueStep(s.source, None, "", s.if_empty) for s in _outputs(tree, _rows_of(statement, statement.this, listed, [exp.alias_(exp.Literal.number(1), "one")]), [])]
    if isinstance(statement, exp.TruncateTable):
        return []
    raise Unsettled("a statement that is not followed")


def _named_only(statement: exp.Expr, tables: Tables) -> list[ValueStep]:
    """Of a statement that is not settled: every column that it may mean, unconfirmed."""
    named = {c.name.lower() for c in statement.find_all(exp.Column)}
    every = next(statement.find_all(exp.Star), None) is not None
    insert = next(statement.find_all(exp.Insert), None)
    changes = insert is not None or next(statement.find_all(exp.Update), None) is not None
    into = next(insert.find_all(exp.Table), None) if insert is not None else None  # it sets every column of its table, also the ones left out
    found = []
    for name in dict.fromkeys(TableName(t.db, t.name) for t in statement.find_all(exp.Table)):
        for column in tables.get(name) or ():
            if every or column.name.lower() in named:
                found.append(ValueStep(ColumnOf(name, column.name), None, "", UNCONFIRMED))
            if changes and column.name.lower() in named or into is not None and name == TableName(into.db, into.name):
                found.append(ValueStep(None, ColumnOf(name, column.name), "", UNCONFIRMED))
    return found


def _read(text: str, tables: Tables, dialect: str) -> SqlValues:
    given, replaces = prepared(text)
    known = before_open_end(given)
    unsure = "" if known is None and holes_are_values(given, dialect) else _VARIABLE
    try:
        parsed = [s for s in sqlglot.parse(known or given, read=dialect) if s is not None]
    except (SqlglotError, RecursionError):
        return SqlValues(unsure="unreadable SQL")
    steps: list[ValueStep] = []
    for statement in parsed:
        try:
            tree = _named(statement.copy(), tables, dialect)
            steps += _steps(tree, tree.tree, replaces)
        except (Unsettled, SqlglotError, RecursionError) as problem:
            unsure = unsure or (str(problem) if isinstance(problem, Unsettled) else _UNKNOWN)
            steps += _named_only(statement, tables)
    words: dict[tuple[ColumnOf | None, ColumnOf | None, str], list[str]] = {}
    for s in steps:
        words.setdefault((s.source, s.target, s.output), []).append(s.if_empty)
    open_end = unsure == _VARIABLE
    return SqlValues(tuple(ValueStep(*key, UNCONFIRMED if open_end else together(said)) for key, said in words.items()), unsure)
