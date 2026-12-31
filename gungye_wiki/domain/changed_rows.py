"""All rows of a wiki with a few of them exchanged, without a copy of the others: so that a change costs what it changes."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from typing import Any

from gungye_wiki.domain.model import TABLE_ORDER, Differences, Rows, ValuesOf, normalize_row, row_pk_tuple

Row = dict[str, Any]
Pk = tuple[Any, ...]


class _WhenAsked(dict[str, list[Row]]):
    """Whole tables, put together for who walks one."""

    def __init__(self, whole: Callable[[str], list[Row]]) -> None:
        super().__init__()
        self._whole = whole

    def __missing__(self, table: str) -> list[Row]:
        self[table] = self._whole(table)
        return self[table]


class ChangedRows(Rows):
    """`base` with other rows in some places. `base` stays as it is, and must while this is used."""

    def __init__(self, base: Rows) -> None:
        self._base = base
        self._new: dict[str, dict[Pk, Row | None]] = {table: {} for table in TABLE_ORDER}  # None: it is gone
        self._tables: dict[str, list[Row]] = _WhenAsked(self._put_together)
        self._found, self._kept = {}, {}

    def _put_together(self, table: str) -> list[Row]:
        there, new = self._base._tables[table], self._new[table]
        if not new:
            return list(there)
        return sorted([*(row for row in there if row_pk_tuple(table, row) not in new), *(row for row in new.values() if row is not None)],
                      key=lambda row: row_pk_tuple(table, row))

    # -- changing it: `_new` alone says what is other -------------------------------------------------------------

    def exchange(self, table: str, pk: Pk, new: Row | None) -> None:
        self._new[table][pk] = new
        self._tables.pop(table, None)
        self._forget(table)

    def upsert(self, table: str, row: Row) -> None:
        norm = normalize_row(table, row)
        self.exchange(table, row_pk_tuple(table, norm), norm)

    def delete(self, table: str, pk: Pk) -> bool:
        there = self.get(table, pk) is not None
        if there:
            self.exchange(table, pk, None)
        return there

    def set_table(self, name: str, items: list[Row]) -> None:
        whole = Rows()
        whole.set_table(name, items)
        had, now = self._base.by_key(name), whole.by_key(name)
        self._new[name] = {**{pk: row for pk, row in now.items() if had.get(pk) != row}, **dict.fromkeys(had.keys() - now.keys())}
        self._tables.pop(name, None)
        self._forget(name)

    def leave(self, name: str, wanted: Callable[[Row], bool]) -> None:
        self.set_table(name, [row for row in self.table(name) if wanted(row)])

    def renew(self, name: str, items: list[Row]) -> None:
        self.set_table(name, items)

    def sort_all(self) -> None:
        """They are in order."""

    # -- asking it ------------------------------------------------------------------------------------------------

    def get(self, table: str, pk: Pk) -> Row | None:
        try:
            if pk in self._new[table]:
                new = self._new[table][pk]
                return None if new is None else dict(new)
        except TypeError:  # a value that is no key of anything, such as a list
            return None
        return self._base.get(table, pk)

    def _with(self, table: str, name: Any, values_of: ValuesOf, value: Any) -> list[Row]:
        there = self._base._with(table, name, values_of, value)
        if not (new := self._new[table]):
            return there
        return [*(row for row in there if row_pk_tuple(table, row) not in new), *(row for row in new.values() if row is not None and value in values_of(row))]

    def once(self, name: Any, tables: Collection[str], make: Callable[[], Any]) -> Any:
        return super().once(name, tables, make) if any(self._new[table] for table in tables) else self._base.once(name, tables, make)

    def _since(self, stored: Rows) -> dict[str, dict[Pk, Row | None]] | None:
        """What was exchanged since `stored`; None: these rows were not made from those."""
        if self is stored:
            return {}
        before = {} if self._base is stored else self._base._since(stored) if isinstance(self._base, ChangedRows) else None
        return None if before is None else {table: {**before.get(table, {}), **new} for table, new in self._new.items()}

    def unlike(self, stored: Rows) -> Differences:
        if (new := self._since(stored)) is None:
            return super().unlike(stored)
        both = {(table, pk): (stored.get(table, pk), new[table][pk]) for table in TABLE_ORDER if table in new for pk in sorted(new[table])}
        other = {key: rows for key, rows in both.items() if rows[0] != rows[1]}
        return {key: rows for gone in (False, True) for key, rows in other.items() if (rows[1] is None) is gone}


def with_differences(stored: Rows, differences: Mapping[tuple[str, Pk], tuple[Row | None, Row | None]]) -> Rows:
    rows = ChangedRows(stored)
    for (table, pk), (_, new) in differences.items():
        rows.exchange(table, pk, new)
    return rows
