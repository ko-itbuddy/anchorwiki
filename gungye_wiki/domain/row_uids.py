"""The number (`uid`) of every row: which one a new row gets, and which one it keeps.

A row gets its number once. The first one is made from its key, so that two branches which draw the same row agree; only a review
has no key of its own and gets one from the time. Rows are handed around without their number: it lies beside them, by table and key.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any, Protocol

from gungye_wiki.domain import tsid
from gungye_wiki.domain.joined_lines import each_once, say_differently
from gungye_wiki.domain.model import TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.row_hash import content_key, format_row_key, parse_row_key

COLUMN = "uid"
NUMBERED = {"evidence": "seq", "review": "round"}
Row = dict[str, Any]
Key = tuple[str, tuple[Any, ...]]  # table, primary key
Uids = Mapping[Key, int]
Held = tuple[str, Row, int | None]  # table, row, its number: a row that a deletion holds
_TURNS = 4
_STRICTER = {"pass": 0, "unresolved": 1, "refuted": 2}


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
        # First those that nothing happened to: a renamed row may have come from one that is still here.
        same = {owner for owner, items in now.items() if owner not in other_row_now and was.get(owner) == items
                and all((table, (owner, r[number])) in uids for r in items)}
        for owner in sorted(same):
            for r in now[owner]:
                give((table, (owner, r[number])), uids[table, (owner, r[number])])
        for owner in sorted(now.keys() - same):
            items = now[owner]
            earlier_owners = [o for o in (owner, *moved.get(owner, ())) if o not in other_row_now or o != owner]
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


# ---- after a merge --------------------------------------------------------------------------------


def settle_lines(table: str, rows: list[Row], uids: list[int], file: str = "") -> tuple[list[Row], list[int]]:
    """The lines of one file that a merge has joined: every row once, `uids` beside `rows`. Neither side nor order matters. `file`: its
    name, where it is a part of the table.

    Two pieces of evidence or two reviews with one count are both right: the later one gets the next count that is free."""
    if table not in NUMBERED:
        numbers: dict[tuple[Any, ...], set[int]] = {}
        for row, uid in zip(rows, uids, strict=True):
            numbers.setdefault(row_pk_tuple(table, row), set()).add(uid)
        once = each_once(table, rows, file)
        return once, [older(table, row, numbers[row_pk_tuple(table, row)]) for row in once]
    number = NUMBERED[table]
    by_uid: dict[tuple[str, int], int] = {}
    for at, (row, uid) in enumerate(zip(rows, uids, strict=True)):
        before = by_uid.setdefault((str(row["row_key"]), uid), at)
        if rows[before] == row:
            continue
        if _said(table, rows[before]) != _said(table, row):
            raise ValueError(say_differently(file or table, f"the {table} {tsid.to_text(uid)}", before, at))
        by_uid[str(row["row_key"]), uid] = max(before, at, key=lambda n: (int(rows[n][number]), canonical_json(rows[n])))
    same: dict[str, list[tuple[Row, int]]] = {}
    for (_, uid), at in by_uid.items():
        same.setdefault(canonical_json(rows[at]), []).append((rows[at], uid))
    single = [(items[0][0], older(table, items[0][0], [uid for _, uid in items])) for items in same.values()]
    single.sort(key=lambda x: (str(x[0]["row_key"]), int(x[0][number]), _STRICTER.get(str(x[0].get("verdict")), 0), x[1]))
    last: dict[str, int] = {}
    settled = []
    for row, uid in single:
        owner = str(row["row_key"])
        last[owner] = max(last.get(owner, 0) + 1, int(row[number]))
        settled.append(({**row, number: last[owner]}, uid))
    return [row for row, _ in settled], [uid for _, uid in settled]


def _said(table: str, row: Row) -> str:
    return content_key(table, row) if table == "evidence" else canonical_json({k: v for k, v in row.items() if k != NUMBERED[table]})


def drop_old_places(rows: dict[str, list[Row]], uids: dict[str, list[int]]) -> list[str]:
    """Takes out of `rows` and `uids` a review that a merge has brought back at a key its row has left. Returns what a reader is told.

    A review goes along when its row is renamed, and git may keep its line at the old key as well. It is that line when no row has its
    key and another review has its number, whose row is there. Without such a twin it stays. Nothing goes while a table is not read."""
    numbers = uids.get("review", [])
    seen: set[int] = set()
    shared: set[int] = set()
    for uid in numbers:
        (shared if uid in seen else seen).add(uid)
    if not shared:
        return []
    keys: dict[str, set[tuple[str, ...]]] = {}

    def has_row(row: Row) -> bool | None:
        table, pk = parse_row_key(str(row["row_key"]))
        if table not in rows:
            return None
        if table not in keys:
            keys[table] = {tuple(str(part) for part in row_pk_tuple(table, r)) for r in rows[table]}
        return pk in keys[table]

    reviews = list(zip(rows["review"], numbers, strict=True))
    living = {uid: row for row, uid in reviews if uid in shared and has_row(row)}
    left, told = [], []
    for row, uid in reviews:
        if uid in living and has_row(row) is False:
            told.append(
                f"{told_as(key_of('review', row))} is the older place of {told_as(key_of('review', living[uid]))}, which has the same "
                f"number {tsid.to_text(uid)}: it is left out, and the next command that writes takes its line away")
        else:
            left.append((row, uid))
    if told:
        rows["review"], uids["review"] = [row for row, _ in left], [uid for _, uid in left]
    return told


def one_row_each(rows: Mapping[str, list[Row]], uids: dict[str, list[int]]) -> list[str]:
    """Gives a number of its own to a row whose number another row has too, in `uids`. Returns what a reader is told.

    The row that brought the number along from an earlier name keeps it: the other one can make a new one from its name.

    Three branches that rename the same functions crosswise can, in rare cases, give other numbers in another order of joining.
    Every row still has one number of its own, and what the person who joins commits holds for all."""
    seen: dict[int, list[tuple[str, int]]] = {}
    for table in TABLE_ORDER:
        for at, uid in enumerate(uids.get(table, ())):
            seen.setdefault(uid, []).append((table, at))
    told = []
    kept: set[str] = set()  # the rows that kept a number which another one had too: their evidence and reviews go before

    def order(place: tuple[str, int]) -> tuple[bool, bool, int, list[str]]:
        table, at = place
        row = rows[table][at]
        return (
            _turn(table, row, uids[table][at]) is not None, table in NUMBERED and row["row_key"] not in kept,
            TABLE_ORDER.index(table), first_key(table, row))

    def turn_of(entry: tuple[int, list[tuple[str, int]]]) -> tuple[bool, int]:
        return all(table in NUMBERED for table, _ in entry[1]), entry[0]

    for uid, places in sorted(((u, p) for u, p in seen.items() if len(p) > 1), key=turn_of):
        keeper, *others = sorted(places, key=order)
        if keeper[0] not in NUMBERED:
            kept.add(format_row_key(*key_of(keeper[0], rows[keeper[0]][keeper[1]])))
        for table, at in others:
            row, turn = rows[table][at], 0
            while (fresh := tsid.from_key(table, first_key(table, row), turn)) in seen:
                turn += 1
            uids[table][at] = fresh
            seen[fresh] = [(table, at)]
            told.append(
                f"{told_as(key_of(table, row))} has the number {tsid.to_text(fresh)} now: {tsid.to_text(uid)} belongs to "
                f"{told_as(key_of(keeper[0], rows[keeper[0]][keeper[1]]))}, which had it first; the next command that writes stores this")
    return told
