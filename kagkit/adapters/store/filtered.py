"""Reads of the nodes that pass a filter, sorted and in pages."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from operator import eq, ge, gt, le, lt, ne
from typing import Any

import peewee as pw

from kagkit.adapters.store.opened import Opened, among
from kagkit.adapters.store.read_models import NODE, NODE_ATTR, NODE_REVIEW, NODE_SOURCE, NODE_TYPE
from kagkit.domain.filters import TIMES, Condition, Page, Where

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
        # Beside a condition on an attribute the rows are looked up by its value, not by reading every row of the type: `+` keeps
        # SQLite from starting at the index of types. Every row has times, so these say nothing of a type.
        by_value = not where.include_unknown and any(c.field not in TIMES.values() for c in where.conditions)
        out.append((pw.NodeList((pw.SQL("+"), NODE.type)) if by_value else NODE.type).in_(list(where.types)))
    if where.confidences:
        if not any((where.types, where.sources, where.reviewed, where.ids, where.conditions)):
            # The index of types holds the grade behind the type: with every type of the pack named it finds the rows of a grade.
            out.append(NODE.type.in_(NODE_TYPE.select(NODE_TYPE.key)))
        out.append(NODE.confidence.in_(list(where.confidences)))
    if where.sources:
        out.append(NODE.id.in_(NODE_SOURCE.select(NODE_SOURCE.node_id).where(NODE_SOURCE.source.in_(list(where.sources)))))
    if where.reviewed:
        asked = [*where.reviewed, *(["person"] if "pass" in where.reviewed else [])]
        out.append(NODE.id.in_(NODE_REVIEW.select(NODE_REVIEW.node_id).where(NODE_REVIEW.verdict.in_(asked))))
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
