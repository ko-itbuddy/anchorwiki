"""Reads of the nodes that pass a filter, sorted and in pages."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection
from dataclasses import replace
from operator import eq, ge, gt, le, lt, ne
from typing import Any

import peewee as pw

from kagkit.adapters.store.opened import Opened, among
from kagkit.adapters.store.read_models import NODE, NODE_ATTR, NODE_REVIEW, NODE_SOURCE
from kagkit.domain.filters import Condition, Page, Where

_TESTS: dict[str, Callable[[Any, Any], Any]] = {"=": eq, "!=": ne, "<": lt, "<=": le, ">": gt, ">=": ge}


def _test(c: Condition) -> Any:
    if c.op == "in":
        return NODE_ATTR.val.in_(list(c.values))
    if c.op == "~":
        return pw.fn.holds_text(NODE_ATTR.val, c.values[0])
    return NODE_ATTR.val.between(*c.values) if c.op == "within" else _TESTS[c.op](NODE_ATTR.val, c.values[0])


def without_value(field: str, types: Collection[str]) -> Any:
    """A row of these types that has no value for the field."""
    return NODE.type.in_(list(types)) & NODE.id.not_in(NODE_ATTR.select(NODE_ATTR.node_id).where(NODE_ATTR.field == field))


def left(where: Where) -> list[Any]:
    """What a row of `NODE` must be to be left by a filter, for `query.where(…, *left(where))`."""
    out: list[Any] = []
    if where.types:
        out.append(NODE.type.in_(list(where.types)))
    if where.confidences:
        out.append(NODE.confidence.in_(list(where.confidences)))
    if where.sources:
        out.append(NODE.id.in_(NODE_SOURCE.select(NODE_SOURCE.node_id).where(NODE_SOURCE.source.in_(list(where.sources)))))
    if where.reviewed:
        asked = [*where.reviewed, *(["person"] if "pass" in where.reviewed else [])]
        one = NODE.id.in_(NODE_REVIEW.select(NODE_REVIEW.node_id).where(NODE_REVIEW.verdict.in_(asked)))
        out.append(one | NODE.id.not_in(NODE_REVIEW.select(NODE_REVIEW.node_id)) if "no" in where.reviewed else one)
    out += [NODE.id.in_(among(sorted(ids))) for ids in where.ids]
    for c in where.conditions:
        one = NODE.id.in_(NODE_ATTR.select(NODE_ATTR.node_id).where(NODE_ATTR.field == c.field, _test(c)))
        out.append(one | without_value(c.field, c.types) if where.include_unknown else one)
    return out


def paged(query: Any, page: Page, start: tuple[Any, str] | None) -> Any:
    """The same query on `NODE` in the order of a page, from what comes after `start` (the value to sort by, the id) on."""
    v = NODE_ATTR.alias("v")
    query = query.join(v, pw.JOIN.LEFT_OUTER, on=(v.field == page.by) & (v.node_id == NODE.id), src=NODE)
    if start is not None:
        value, last = start
        if value is None:
            query = query.where(v.val.is_null(), NODE.id > last)
        else:
            query = query.where((v.val < value if page.desc else v.val > value) | (v.val == value) & (NODE.id > last) | v.val.is_null())
    return query.order_by(v.val.is_null(), v.val.desc() if page.desc else v.val.asc(), NODE.id)


_SQL_OPS = {op: op for op in ("=", "!=", "<", "<=", ">", ">=")}


_UNKNOWN = "(n.type IN (??) AND n.id NOT IN (SELECT node_id FROM node_attr WHERE field = ?))"


def _where_sql(where: Where) -> tuple[str, list[Any]]:
    """` AND ...` on `node n`. Only our own names enter the statement, every value is bound."""
    parts: list[str] = []
    given: list[Any] = []

    def part(sql: str, values: Collection[Any]) -> None:
        parts.append(f"AND {sql.replace('??', ', '.join('?' for _ in values))} ")
        given.extend(values)

    if where.types:
        part("n.type IN (??)", where.types)
    if where.confidences:
        part("n.confidence IN (??)", where.confidences)
    if where.sources:
        part("n.id IN (SELECT node_id FROM node_source WHERE source IN (??))", where.sources)
    if where.reviewed:
        asked = [*where.reviewed, *(["person"] if "pass" in where.reviewed else [])]
        none = " OR n.id NOT IN (SELECT node_id FROM node_review)" if "no" in where.reviewed else ""
        part(f"(n.id IN (SELECT node_id FROM node_review WHERE verdict IN (??)){none})", asked)
    for ids in where.ids:
        part("n.id IN (SELECT value FROM json_each(?))", [json.dumps(sorted(ids), ensure_ascii=False)])
    for c in where.conditions:
        test = {"in": "val IN (" + ", ".join("?" for _ in c.values) + ")", "~": "holds_text(val, ?)", "within": "val BETWEEN ? AND ?"}.get(c.op) or f"val {_SQL_OPS[c.op]} ?"
        one, values = f"n.id IN (SELECT node_id FROM node_attr WHERE field = ? AND {test})", [c.field, *c.values]
        if where.include_unknown:
            one, values = f"({one} OR {_UNKNOWN.replace('??', ', '.join('?' for _ in c.types))})", [*values, *c.types, c.field]
        parts.append(f"AND {one} ")
        given.extend(values)
    return "".join(parts), given


class Filtered(Opened):
    def matching(self, where: Where) -> set[str]:
        if not self.db_path.is_file():
            return set()
        return {i for i, in self.pairs(NODE.select(NODE.id).where(True, *left(where)))}

    def unknown(self, where: Where) -> dict[str, int]:
        """Field of a condition -> the rows that match all the rest and have no value for it."""
        out: dict[str, int] = {}
        if not self.db_path.is_file():
            return out
        with self.reading():
            for c in where.conditions:
                rest = replace(where, include_unknown=False, conditions=tuple(o for o in where.conditions if o.field != c.field))
                out[c.field] = self.one(NODE.select(pw.fn.COUNT(pw.SQL("*"))).where(without_value(c.field, c.types), *left(rest)))
        return out

    def values(self, field: str, ids: Collection[str] | None = None) -> dict[str, Any]:
        """Row -> its value for a field that rows are filtered by; of the rows `ids`, or of every row that has one."""
        if not self.db_path.is_file():
            return {}
        asked = [] if ids is None else [NODE_ATTR.node_id.in_(among(sorted(ids)))]
        return dict(self.pairs(NODE_ATTR.select(NODE_ATTR.node_id, NODE_ATTR.val).where(NODE_ATTR.field == field, *asked)))

    def list_nodes(self, where: Where, page: Page, start: tuple[Any, str] | None = None) -> list[str]:
        """The ids of one page of what `where` leaves, and one more when there is more."""
        if not self.db_path.is_file():
            return []
        query = NODE.select(NODE.id).where(True, *left(where))
        return [i for i, in self.pairs(paged(query, page, start).limit(page.limit + 1))]
