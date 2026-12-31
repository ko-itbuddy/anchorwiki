"""Reads of the nodes that pass a filter, sorted and in pages."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from operator import eq, ge, gt, le, lt, ne
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store.opened import CHUNK_SIZE, Opened, chunks_of
from gungye_wiki.adapters.store.read_models import NODE, NODE_ATTR, NODE_REVIEW, NODE_SOURCE, NODE_TYPE
from gungye_wiki.domain.filters import TIMES, Condition, Page, Where

_TESTS: dict[str, Callable[[Any, Any], Any]] = {"=": eq, "!=": ne, "<": lt, "<=": le, ">": gt, ">=": ge}


def sqlite_sort_key(val: Any) -> tuple[int, Any]:
    """SQLite storage-class ordering for non-NULL values: numbers < text < blob."""
    if isinstance(val, (int, float)):
        return (0, val)
    if isinstance(val, str):
        return (1, val)
    if isinstance(val, (bytes, bytearray)):
        return (2, bytes(val))
    return (3, str(val))


def _test(c: Condition) -> Any:
    if c.op == "in":
        return NODE_ATTR.val.in_(list(c.values))
    if c.op == "~":
        return pw.fn.holds_text(NODE_ATTR.val, c.values[0])
    return NODE_ATTR.val.between(*c.values) if c.op == "within" else _TESTS[c.op](NODE_ATTR.val, c.values[0])


def without_value(field: str, types: Collection[str]) -> Any:
    """A row of these types that has no value for the field."""
    return NODE.type.in_(list(types)) & NODE.id.not_in(NODE_ATTR.select(NODE_ATTR.node_id).where(NODE_ATTR.field == field))


def id_chunks_of(where: Where, size: int = CHUNK_SIZE) -> list[list[str] | None]:
    """`[None]` when no id filter is set, `[]` when id sets have empty intersection, else chunks of sorted ids."""
    if not where.ids:
        return [None]
    common = set(where.ids[0])
    for ids in where.ids[1:]:
        common &= set(ids)
    if not common:
        return []
    return list(chunks_of(sorted(common), size))


def left(where: Where, id_chunk: Collection[str] | None = None) -> list[Any]:
    """What a row of `NODE` must be to be left by a filter, for `query.where(…, *left(where))`."""
    if where.impossible:
        return [pw.SQL("1 = 0")]
    out: list[Any] = []
    if where.types:
        # Beside a condition on an attribute the rows are looked up by its value, not by reading every row of the type: `+` keeps
        # SQLite from starting at the index of types. Every row has times, so these say nothing of a type.
        by_value = not where.include_unknown and any(c.field not in TIMES.values() for c in where.conditions)
        out.append((pw.NodeList((pw.SQL("+"), NODE.type)) if by_value else NODE.type).in_(list(where.types)))
    if where.confidences:
        if not any((where.types, where.sources, where.exclude_sources, where.reviewed, where.ids, where.conditions)):
            # The index of types holds the grade behind the type: with every type of the pack named it finds the rows of a grade.
            out.append(NODE.type.in_(NODE_TYPE.select(NODE_TYPE.key)))
        out.append(NODE.confidence.in_(list(where.confidences)))
    if where.sources:
        out.append(NODE.id.in_(NODE_SOURCE.select(NODE_SOURCE.node_id).where(NODE_SOURCE.source.in_(list(where.sources)))))
    if where.exclude_sources:
        out.append(NODE.id.not_in(NODE_SOURCE.select(NODE_SOURCE.node_id).where(NODE_SOURCE.source.in_(list(where.exclude_sources)))))
    if where.reviewed:
        asked = [*where.reviewed, *(["person"] if "pass" in where.reviewed else [])]
        out.append(NODE.id.in_(NODE_REVIEW.select(NODE_REVIEW.node_id).where(NODE_REVIEW.verdict.in_(asked))))
    if id_chunk is not None:
        out.append(NODE.id.in_(list(id_chunk)))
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
        if not self.db_path.is_file() or where.impossible:
            return set()
        out: set[str] = set()
        with self.reading():
            for id_chunk in id_chunks_of(where, self._chunk_size()):
                out |= {i for i, in self.pairs(NODE.select(NODE.id).where(True, *left(where, id_chunk)))}
        return out

    def unknown(self, where: Where) -> dict[str, int]:
        """Field of a condition -> the rows that match all the rest and have no value for it."""
        out: dict[str, int] = {}
        if not self.db_path.is_file() or where.impossible:
            return out
        with self.reading():
            for c in where.conditions:
                rest = replace(where, include_unknown=False, conditions=tuple(o for o in where.conditions if o.field != c.field))
                total = 0
                for id_chunk in id_chunks_of(rest, self._chunk_size()):
                    total += int(self.one(NODE.select(pw.fn.COUNT(pw.SQL("*"))).where(without_value(c.field, c.types), *left(rest, id_chunk))) or 0)
                out[c.field] = total
        return out

    def values(self, field: str, ids: Collection[str] | None = None) -> dict[str, Any]:
        """Row -> its value for a field that rows are filtered by; of the rows `ids`, or of every row that has one."""
        if not self.db_path.is_file():
            return {}
        if ids is None:
            return dict(self.pairs(NODE_ATTR.select(NODE_ATTR.node_id, NODE_ATTR.val).where(NODE_ATTR.field == field)))
        return dict(self.pairs_chunked(sorted(set(ids)), lambda chunk: NODE_ATTR.select(NODE_ATTR.node_id, NODE_ATTR.val).where(NODE_ATTR.field == field, NODE_ATTR.node_id.in_(chunk))))

    def list_nodes(self, where: Where, page: Page, start: tuple[Any, str] | None = None) -> list[str]:
        """The ids of one page of what `where` leaves, and one more when there is more."""
        if not self.db_path.is_file() or where.impossible:
            return []
        with self.reading():
            chunks = id_chunks_of(where, self._chunk_size())
            if not chunks:
                return []
            if len(chunks) == 1:
                query = NODE.select(NODE.id).where(True, *left(where, chunks[0]))
                return [i for i, in self.pairs(paged(query, page, start).limit(page.limit + 1))]
            matched: list[str] = []
            for id_chunk in chunks:
                matched.extend(i for i, in self.pairs(NODE.select(NODE.id).where(True, *left(where, id_chunk))))
            if not matched:
                return []
            with_val = dict(self.pairs_chunked(sorted(set(matched)), lambda chunk: NODE_ATTR.select(NODE_ATTR.node_id, NODE_ATTR.val).where(NODE_ATTR.field == page.by, NODE_ATTR.node_id.in_(chunk))))
        def _after_start(nid: str) -> bool:
            if start is None:
                return True
            sv, last = start
            v = with_val.get(nid)
            if sv is None:
                return v is None and nid > last
            if v is None:
                return True
            kv, ksv = sqlite_sort_key(v), sqlite_sort_key(sv)
            if kv == ksv:
                return nid > last
            return bool(kv < ksv if page.desc else kv > ksv)
        candidates = [nid for nid in set(matched) if _after_start(nid)]
        non_null = [nid for nid in candidates if with_val.get(nid) is not None]
        nulls = sorted(nid for nid in candidates if with_val.get(nid) is None)
        non_null.sort(key=lambda nid: nid)
        non_null.sort(key=lambda nid: sqlite_sort_key(with_val[nid]), reverse=page.desc)
        return (non_null + nulls)[: page.limit + 1]
