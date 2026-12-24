"""The number (`uid`) of every row: which one a new row gets, and which one it keeps.

A row gets its number once. The first one is made from its key, so that two branches which draw the same row agree; only a review
has no key of its own and gets one from the time. Rows are handed around without their number: it lies beside them, by table and key.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, Protocol

from kagkit.domain import tsid
from kagkit.domain.model import TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from kagkit.domain.row_hash import content_key, format_row_key

COLUMN = "uid"
NUMBERED = {"evidence": "seq", "review": "round"}
Row = dict[str, Any]
Key = tuple[str, tuple[Any, ...]]  # table, primary key
Uids = Mapping[Key, int]
Held = tuple[str, Row, int | None]  # table, row, its number: a row that a deletion holds
_TURNS = 4


class Maker(Protocol):
    def new(self) -> int: ...
    def from_key(self, table: str, key: Sequence[str | int]) -> int: ...


def key_of(table: str, row: Row) -> Key:
    return table, row_pk_tuple(table, row)


def told_as(key: Key) -> str:
    table, pk = key
    return f"{table} {pk[1]} of {pk[0]}" if table in NUMBERED else format_row_key(table, pk)


def first_key(table: str, row: Row) -> list[str]:
    """What the first number of a row is made of. Never change it: every branch has to make the same number from the same row.

    Evidence and reviews are told apart by what they say: two branches give one count to different ones."""
    if table == "evidence":
        return [str(row["row_key"]), content_key(table, row)]
    if table == "review":
        return [str(row["row_key"]), canonical_json({k: v for k, v in row.items() if k != "round"})]
    return [str(part) for part in row_pk_tuple(table, row)]


def _turn(table: str, row: Row, uid: int) -> int | None:
    """Which turn makes this number from the key that the row has now; None = it has it from an earlier key, or from the time."""
    if uid >= tsid.FIRST:
        return None
    key = first_key(table, row)
    return next((turn for turn in range(_TURNS) if tsid.from_key(table, key, turn) == uid), None)


def older(table: str, row: Row, uids: Iterable[int]) -> int:
    """Of two numbers of one row: the one that it brought along from an earlier name, else the smaller."""
    def order(uid: int) -> tuple[bool, int, int]:
        turn = _turn(table, row, uid)
        return turn is not None, turn or 0, uid
    return min(uids, key=order)


# ---- a write --------------------------------------------------------------------------------------


def _plain(row: Row, number: str) -> str:
    return canonical_json({k: v for k, v in row.items() if k not in ("row_key", number)})


def assign(
    rows: Rows, stored: Rows, uids: Uids, ids: Maker, moved: Mapping[str, Collection[str]] | None = None, held: Iterable[Held] = (),
) -> dict[Key, int]:
    """The number of every row of `rows`, which takes the place of `stored` with its `uids`.

    A row keeps its number by its key. `moved`: the key of a row -> the keys it had before; its number goes along, also when another
    row has the old key now. `held`: a row that comes back gets the number it had.

    A row that is deleted and made anew under the same name has the same number, because the number comes from the name and every
    branch must find the same one. A link from another wiki then finds it, and its stored hash of the text shows whether it still
    says the same.
    """
    moved = moved or {}
    result: dict[Key, int] = {}
    used: set[int] = set()
    back: dict[Key, int | None] = {}
    back_items: dict[tuple[str, str], list[tuple[Row, int | None]]] = {}
    for table, row, uid in held:
        if table in NUMBERED:
            back_items.setdefault((table, str(row["row_key"])), []).append((row, uid))
        else:
            back[key_of(table, row)] = uid

    def give(key: Key, uid: int) -> None:
        result[key] = uid
        used.add(uid)

    named = [t for t in TABLE_ORDER if t not in NUMBERED]
    before = {t: stored.by_key(t) for t in named}
    claims = {old for olds in moved.values() for old in olds}
    left: list[tuple[str, Row]] = []
    for table in named:
        for row in sorted(rows.table(table), key=lambda r: row_pk_tuple(table, r)):
            key = key_of(table, row)
            taken_along = bool(claims) and format_row_key(*key) in claims and before[table].get(key[1]) != row
            if key in uids and not taken_along:
                give(key, uids[key])
            else:
                left.append((table, row))
    earlier = {format_row_key(*key): uid for key, uid in uids.items() if key[0] not in NUMBERED} if moved else {}
    for table, row in left:
        key = key_of(table, row)
        came = [earlier[old] for old in moved.get(format_row_key(*key), ()) if earlier.get(old, 0) not in used | {0}]
        known = older(table, row, came) if came else back.get(key)
        give(key, known if known is not None and known not in used else ids.from_key(table, first_key(table, row)))

    # The number of these went along with a renamed row, and so do their evidence and reviews.
    other_row_now = {format_row_key(*key) for key, uid in result.items() if uids.get(key, uid) != uid} if moved else set()
    for table, number in NUMBERED.items():
        was, now = _by_owner(table, stored), _by_owner(table, rows)
        for owner in sorted(now):
            items = now[owner]
            earlier_owners = [o for o in (owner, *moved.get(owner, ())) if o not in other_row_now or o != owner]
            if owner in earlier_owners and was.get(owner) == items and all((table, (owner, r[number])) in uids for r in items):
                for r in items:
                    give((table, (owner, r[number])), uids[table, (owner, r[number])])
                continue
            pool = [(r, uids.get((table, (o, r[number])))) for o in earlier_owners for r in was.get(o, ())]
            returning = back_items.get((table, owner), [])
            rest = []
            for r in items:  # what says the same is the same, whatever its count is
                found = next((uid for x, uid in [*pool, *returning] if uid is not None and uid not in used and _plain(x, number) == _plain(r, number)), None)
                if found is None:
                    rest.append(r)
                else:
                    give((table, (owner, r[number])), found)
            for r in rest:  # a tool wrote it anew at its count: the text it cites has changed
                found = next((uid for x, uid in pool if uid is not None and uid not in used and x[number] == r[number]), None)
                if found is None:
                    returned = any(_plain(x, number) == _plain(r, number) for x, _ in returning)
                    found = ids.new() if table == "review" and not returned else ids.from_key(table, first_key(table, r))
                give((table, (owner, r[number])), found)
    return result


def _by_owner(table: str, rows: Rows) -> dict[str, list[Row]]:
    found: dict[str, list[Row]] = {}
    for row in rows.table(table):
        found.setdefault(str(row["row_key"]), []).append(row)
    for items in found.values():
        items.sort(key=lambda r: int(r[NUMBERED[table]]))
    return found
