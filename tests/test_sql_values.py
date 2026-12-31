"""What an SQL text does with an empty value. SQLite is the judge: each word is held against what it does with real rows."""

from __future__ import annotations

import functools
import importlib.util
import sqlite3
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.db_schema import Column, Place, TableName  # noqa: E402
from gungye_wiki.domain.value_use import (  # noqa: E402
    DIFFERS,
    NOT_COUNTED,
    PASSED_ON,
    REFUSED,
    REPLACED,
    ROW_LEFT_OUT,
    UNCONFIRMED,
    together,
)

needs_parser = unittest.skipUnless(importlib.util.find_spec("sqlglot"), "needs the ddl extra (uv run --extra ddl)")
AT = Place("schema.sql", 1, 1)


def column(name: str, nullable: bool | None = True, **more: bool) -> Column:
    return Column(name, "text", AT, nullable, **more)


ORDERS, SCORE = TableName("", "orders"), TableName("", "delivery_score")
TABLES = {
    ORDERS: [column("id", False), column("receiver_name"), column("nick"), column("status"), column("weight")],
    SCORE: [column("order_id", False), column("receiver"), column("score")],
}
STRICT = {**TABLES, SCORE: [column("order_id", False), column("receiver", False), column("score")]}
MADE = "create table orders (id not null, receiver_name, nick, status, weight); create table delivery_score (order_id not null, receiver, score)"
FULL = {
    "orders": [(n, name, nick, status, weight) for n, (name, nick, status, weight) in enumerate(
        [("a", "n", "PAID", 2), ("b", "", "NEW", 0), ("", "m", "PAID", -5), ("x", "a", "", 7), ("azz", "n", "NEW", 2), ("a", "q", "HELD", 1)], 1)],
    "delivery_score": [(1, "a", 10), (2, "b", 0), (3, "", 5), (9, "zz", 3), (4, "a", 7), (5, "azz", 1), (6, "PAID", 2)],
}
HOLED = {
    "orders": [*FULL["orders"], (7, None, "n", "PAID", 3), (8, "h", None, "NEW", 4), (9, "i", "n", None, None), (10, None, None, None, None)],
    "delivery_score": [*FULL["delivery_score"], (7, None, 4), (8, "h", None)],
}
NAMES = {"orders": ["id", "receiver_name", "nick", "status", "weight"], "delivery_score": ["order_id", "receiver", "score"]}


def database(rows: dict[str, list[tuple]], made: str = MADE) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:", isolation_level=None)
    db.executescript(made)
    for table, held in rows.items():
        db.executemany(f"insert into {table} values ({','.join('?' * len(held[0]))})", held)
    return db


@functools.cache
def judged(sql: str, table: str, name: str) -> list[tuple[Counter, Counter, list[tuple], list[tuple]]]:
    """For each row of the table: what it adds to the result while its `name` is empty, and what it takes away."""
    found = []
    for rows in (FULL, HOLED):
        db = database(rows)
        for n in range(1, len(rows[table]) + 1):
            db.execute("begin")
            db.execute(f"update {table} set {name} = null where rowid = {n}")
            got = db.execute(sql).fetchall()
            db.execute(f"delete from {table} where rowid = {n}")
            without = db.execute(sql).fetchall()
            db.execute("rollback")
            found.append((Counter(got) - Counter(without), Counter(without) - Counter(got), got, without))
    return found


def wrong(word: str, place: int | None, sql: str, table: str, name: str) -> str:
    """Why the word is not what SQLite does; "" when it is."""
    found = judged(sql, table, name)
    if word == ROW_LEFT_OUT:
        return "" if all(not added and not gone for added, gone, _, _ in found) else "the row is still in the result"
    if word in (PASSED_ON, REPLACED) and place is not None:
        added = [row[place] for more, _, _, _ in found for row in more]
        if not added:  # an outer join gives NULL with the row and without it
            seen = word == PASSED_ON and any(row[place] is None for _, _, got, _ in found for row in got)
            return "" if seen else "the row never comes through"
        return "" if all((v is None) == (word == PASSED_ON) for v in added) else f"it holds {added}"
    if word == NOT_COUNTED and place is not None:
        for _, _, got, without in found:
            if Counter(r[place] for r in without) - Counter(r[place] for r in got):
                return "it changes the result"
        return ""
    return "" if word == UNCONFIRMED else f"no rule for {word}"


CONDITIONS = {  # the 20 of the design, then as many again; True: the row with an empty name stays out, for certain
    "receiver_name IS NOT NULL AND status='PAID'": True, "receiver_name <> '' AND status='PAID'": True,
    "receiver_name <> '' OR status='PAID'": False, "NOT (receiver_name IS NULL)": True, "NOT (receiver_name = 'x')": True,
    "receiver_name IN ('a','b')": True, "receiver_name NOT IN ('a')": True, "COALESCE(receiver_name,'')=''": False,
    "LENGTH(receiver_name) > 0": True, "receiver_name LIKE '%a%' AND weight>1": True, "receiver_name IS NULL": False,
    "NOT (receiver_name IS NULL OR status='PAID')": True, "(receiver_name='a' OR receiver_name='b') AND weight>0": True, "weight>0": False,
    "receiver_name BETWEEN 'a' AND 'z'": True, "NOT (receiver_name IS NOT NULL AND weight>0)": False, "TRIM(receiver_name) <> ''": True,
    "IFNULL(receiver_name,'-') <> '-'": True, "receiver_name": True, "weight + LENGTH(receiver_name) > 0": True,
    "receiver_name NOT LIKE 'a%'": True, "receiver_name IS NOT DISTINCT FROM 'a'": True, "receiver_name IS DISTINCT FROM 'a'": False,
    "receiver_name IS NOT DISTINCT FROM NULL": False, "NULLIF(receiver_name,'') IS NOT NULL": True, "NULLIF(receiver_name,'') IS NULL": False,
    "CASE WHEN receiver_name IS NULL THEN 0 ELSE 1 END = 1": True, "CASE WHEN receiver_name = '' THEN 0 ELSE 1 END = 1": False,
    "CASE receiver_name WHEN 'a' THEN 1 END = 1": True, "COALESCE(receiver_name, '') <> ''": True, "TRIM(COALESCE(receiver_name, '')) <> ''": True,
    "LENGTH(COALESCE(receiver_name, '')) > 0": True, "COALESCE(receiver_name, nick) = 'n'": False, "'a' IN (receiver_name, 'b')": True,
    "'a' NOT IN (receiver_name, 'b')": True, "weight NOT BETWEEN 1 AND LENGTH(receiver_name)": False,
    "receiver_name IN (SELECT receiver FROM delivery_score)": True, "receiver_name NOT IN (SELECT receiver FROM delivery_score)": True,
    "receiver_name NOT IN (SELECT receiver FROM delivery_score WHERE score > 99)": False,
    "EXISTS (SELECT 1 FROM delivery_score s WHERE s.receiver = orders.receiver_name)": True,
    "NOT EXISTS (SELECT 1 FROM delivery_score s WHERE s.receiver = orders.receiver_name)": False,
    "(receiver_name <> '' OR nick = 'n') AND nick <> 'n'": True, "receiver_name <> nick": True, "NOT (receiver_name <> '' AND 1 = 0)": False,
    "(SELECT COUNT(*) FROM delivery_score s WHERE s.receiver = receiver_name) = 0": False, "receiver_name || 'x' <> 'x'": True,
}
NOT_PROVED = {  # it does stay out, but only values or an empty list inside decide that
    "receiver_name IN (SELECT receiver FROM delivery_score)", "receiver_name NOT IN (SELECT receiver FROM delivery_score)",
    "(receiver_name <> '' OR nick = 'n') AND nick <> 'n'", "'a' IN (receiver_name, 'b')",
}

SELECTS = {  # the word for the empty `receiver_name` at each result that it goes to; "": it goes to none
    "SELECT o.id, COALESCE(NULLIF(o.receiver_name, ''), '-') AS receiver FROM orders o": {"receiver": REPLACED},
    "WITH p AS (SELECT * FROM orders WHERE status = 'PAID') SELECT receiver_name AS who FROM p": {"who": PASSED_ON},
    "SELECT o.receiver_name AS receiver FROM orders o WHERE o.receiver_name <> '' AND o.status = 'PAID'": {"receiver": ROW_LEFT_OUT},
    "SELECT o.receiver_name AS receiver FROM orders o WHERE o.receiver_name <> '' OR o.status = 'PAID'": {"receiver": PASSED_ON},
    "SELECT o.status, AVG(o.weight) AS mean, COUNT(o.receiver_name) AS named, COUNT(*) AS every FROM orders o GROUP BY o.status": {"named": NOT_COUNTED},
    "SELECT s.score AS score FROM orders o JOIN delivery_score s ON s.receiver = o.receiver_name": {"": ROW_LEFT_OUT},
    "SELECT o.id AS id FROM orders o LEFT JOIN delivery_score s ON s.receiver = o.receiver_name": {"": UNCONFIRMED},
    "SELECT o.receiver_name || '!' AS t FROM orders o": {"t": PASSED_ON},
    # as many again
    "SELECT s.score, o.receiver_name AS who FROM delivery_score s LEFT JOIN orders o ON o.id = s.order_id": {"who": PASSED_ON},
    "SELECT s.score, o.nick FROM delivery_score s LEFT JOIN orders o ON o.receiver_name = s.receiver": {"": ROW_LEFT_OUT},
    "SELECT s.score, o.id FROM delivery_score s LEFT JOIN orders o ON o.id = s.order_id WHERE o.receiver_name IS NOT NULL": {"": ROW_LEFT_OUT},
    "SELECT s.score FROM delivery_score s LEFT JOIN orders o ON o.id = s.order_id WHERE o.receiver_name <> 'a' OR o.id IS NULL": {"": UNCONFIRMED},
    "SELECT o.id FROM orders o WHERE o.nick NOT IN (SELECT x.receiver_name FROM orders x)": {"": UNCONFIRMED},
    "SELECT o.id FROM orders o WHERE o.id NOT IN (SELECT x.id FROM orders x WHERE x.receiver_name <> '')": {"": UNCONFIRMED},
    "SELECT s.score FROM delivery_score s WHERE s.order_id NOT IN (SELECT x.id FROM orders x WHERE x.receiver_name <> '')": {"": ROW_LEFT_OUT},
    "SELECT a.receiver_name AS one FROM orders a JOIN orders b ON b.id = a.id WHERE a.receiver_name <> ''": {"one": UNCONFIRMED},
    "SELECT a.receiver_name AS one FROM orders a JOIN orders b ON b.receiver_name = a.receiver_name": {"one": ROW_LEFT_OUT, "": ROW_LEFT_OUT},
    "SELECT CASE WHEN receiver_name = '' THEN 'none' ELSE receiver_name END AS who FROM orders": {"who": PASSED_ON},
    "SELECT CASE WHEN receiver_name IS NULL THEN 'none' ELSE receiver_name END AS who FROM orders": {"who": REPLACED},
    "SELECT CASE WHEN status = 'PAID' THEN receiver_name ELSE 'x' END AS who FROM orders": {"who": UNCONFIRMED},
    "SELECT COALESCE(receiver_name, nick) AS who FROM orders": {"who": UNCONFIRMED},
    "SELECT COALESCE(receiver_name, nick) AS who FROM orders WHERE nick IS NOT NULL": {"who": REPLACED},
    "SELECT receiver_name, COUNT(*) AS n FROM orders GROUP BY receiver_name": {"receiver_name": PASSED_ON},
    "SELECT receiver_name, COUNT(*) AS n FROM orders GROUP BY receiver_name HAVING receiver_name <> ''": {"receiver_name": ROW_LEFT_OUT},
    "SELECT receiver_name, COUNT(receiver_name) AS n FROM orders GROUP BY receiver_name HAVING COUNT(receiver_name) > 0": {
        "receiver_name": UNCONFIRMED, "n": UNCONFIRMED},
    "SELECT status, COUNT(*) AS n FROM orders o GROUP BY status HAVING status <> (SELECT s.score FROM delivery_score s WHERE s.receiver = o.receiver_name)": {
        "": UNCONFIRMED},
    "SELECT status, receiver_name FROM orders GROUP BY status": {"receiver_name": UNCONFIRMED},
    "SELECT COALESCE(receiver_name, '-') AS who, COUNT(*) AS n FROM orders GROUP BY COALESCE(receiver_name, '-')": {"who": REPLACED},
    "SELECT COUNT(DISTINCT receiver_name) AS n FROM orders": {"n": NOT_COUNTED},
    "SELECT status, COUNT(CASE WHEN receiver_name <> '' THEN 1 END) AS n FROM orders GROUP BY status": {"n": NOT_COUNTED},
    "SELECT status, COUNT(*) FILTER (WHERE receiver_name IS NOT NULL) AS n FROM orders GROUP BY status": {"n": NOT_COUNTED},
    "SELECT status, COUNT(COALESCE(receiver_name, '')) AS n FROM orders GROUP BY status": {"n": REPLACED},
    "SELECT receiver_name AS who FROM orders UNION SELECT receiver FROM delivery_score": {"who": PASSED_ON},
    "SELECT receiver AS who FROM delivery_score UNION ALL SELECT receiver_name FROM orders WHERE receiver_name IS NOT NULL": {"who": ROW_LEFT_OUT},
    "SELECT receiver AS who FROM delivery_score EXCEPT SELECT receiver_name FROM orders": {"who": UNCONFIRMED},
    "SELECT id, COUNT(receiver_name) OVER (PARTITION BY status) AS n FROM orders": {"n": NOT_COUNTED},
    "SELECT id, ROW_NUMBER() OVER (ORDER BY receiver_name) AS n FROM orders": {"n": UNCONFIRMED},
    "SELECT id, COUNT(receiver_name) OVER w AS n FROM orders WINDOW w AS (PARTITION BY receiver_name)": {"n": UNCONFIRMED},
    "SELECT q.who FROM (SELECT receiver_name AS who, status FROM orders) q WHERE q.who IS NOT NULL": {"who": ROW_LEFT_OUT},
    "SELECT q.named + 1 AS n FROM (SELECT status, COUNT(receiver_name) AS named FROM orders GROUP BY status) q": {"n": NOT_COUNTED},
    "SELECT s.order_id, (SELECT o.receiver_name FROM orders o WHERE o.id = s.order_id) AS who FROM delivery_score s": {"who": PASSED_ON},
    "SELECT receiver_name IS NULL AS missing FROM orders": {"missing": REPLACED},
    "SELECT id FROM orders ORDER BY receiver_name": {"": UNCONFIRMED},
    "SELECT DISTINCT LOWER(receiver_name) AS who FROM orders LIMIT 100": {"who": PASSED_ON},
}

# Reported by random statements against SQLite as "not-counted, and it changes the result", and judged a fault of that comparison: it takes the
# whole row away, and HAVING asks another column of the same row. So that anybody can check it, here is what SQLite answers (sorted) for
# `y`: with the name of row `n` empty; with that row gone; and with the name still empty and only that other column changed, so that HAVING
# lets the group through. The last two are the same: the empty name never counted, the other column took the group away.
# The second statement has a column in HAVING that is neither grouped nor counted: MySQL (as it is set up) and PostgreSQL refuse it.
JUDGED = [
    ('SELECT (SELECT COUNT(*) FROM delivery_score s WHERE s.receiver = o.receiver_name) AS x, COUNT((SELECT s.score FROM delivery_score s WHERE s.receiver = o.receiver_name)) AS y '
     'FROM orders o WHERE (o.receiver_name || 0) IS NULL GROUP BY (SELECT COUNT(*) FROM delivery_score s WHERE s.receiver = o.receiver_name) '
     'HAVING AVG(o.weight) > 0',
     HOLED, 3, [], [(0, 0)],
     ('weight', 5), [(0, 0)]),
    ("SELECT ('a' + 1) AS x, MIN(o.receiver_name) AS y "
     "FROM orders o WHERE CASE WHEN NULL NOT BETWEEN 'a' AND o.status THEN o.status ELSE o.receiver_name END IS NULL GROUP BY ('a' + 1) "
     "HAVING ('a' + 1) <> o.status",
     HOLED, 10, [], [(1, None)],
     ('status', 'x'), [(1, None)]),
    ('SELECT o.receiver_name AS x, SUM(o.receiver_name) AS y '
     'FROM orders o FULL JOIN delivery_score d ON o.receiver_name = d.receiver WHERE NOT ((o.weight = o.receiver_name) IS TRUE) GROUP BY o.receiver_name '
     'HAVING TOTAL(o.weight) > 0',
     HOLED, 3, [('a', 0.0), ('azz', 0.0), ('h', 0.0), ('x', 0.0)], [(None, None), ('a', 0.0), ('azz', 0.0), ('h', 0.0), ('x', 0.0)],
     ('weight', 5), [(None, None), ('a', 0.0), ('azz', 0.0), ('h', 0.0), ('x', 0.0)]),
    ('SELECT o.receiver_name AS x, COUNT(o.receiver_name) AS y '
     "FROM orders o WHERE (CASE WHEN '' LIKE o.weight THEN o.status END <> o.status) IS NOT FALSE GROUP BY o.receiver_name "
     'HAVING COALESCE(SUM(o.weight),0) > 0',
     HOLED, 3, [('a', 2), ('azz', 1), ('h', 1), ('x', 1)], [(None, 0), ('a', 2), ('azz', 1), ('h', 1), ('x', 1)],
     ('weight', 5), [(None, 0), ('a', 2), ('azz', 1), ('h', 1), ('x', 1)]),
    ('SELECT NULLIF(o.status, o.nick) AS x, COUNT(DISTINCT o.receiver_name) AS y '
     "FROM orders o JOIN delivery_score d ON 0 NOT IN ('', '') GROUP BY NULLIF(o.status, o.nick) "
     'HAVING SUM(o.weight) > 0',
     FULL, 3, [('', 1), ('HELD', 1), ('NEW', 2)], [('', 1), ('HELD', 1), ('NEW', 2), ('PAID', 1)],
     ('weight', 5), [('', 1), ('HELD', 1), ('NEW', 2), ('PAID', 1)]),
    ('SELECT o.receiver_name AS x, COUNT(DISTINCT (o.receiver_name + 1)) AS y '
     'FROM orders o JOIN delivery_score d ON d.order_id = o.id GROUP BY o.receiver_name '
     'HAVING MIN(ABS(o.weight)) > 0',
     HOLED, 2, [('', 1), ('a', 1), ('azz', 1), ('h', 1), ('x', 1)], [(None, 0), ('', 1), ('a', 1), ('azz', 1), ('h', 1), ('x', 1)],
     ('weight', 5), [(None, 0), ('', 1), ('a', 1), ('azz', 1), ('h', 1), ('x', 1)]),
]


def words(sql: str, source: str = "receiver_name", *, tables: dict = TABLES, dialect: str = "sqlite") -> dict[str, str]:
    from gungye_wiki.adapters.table_access.sql_values import read_values
    found = read_values(sql, tables, dialect)
    return {s.target.column if s.target else s.output: s.if_empty for s in found.steps if (s.source.column if s.source else "") == source}


class TestWords(unittest.TestCase):
    def test_several_places_are_one_word_only_when_all_are_decided(self) -> None:
        self.assertEqual(together([PASSED_ON, PASSED_ON]), PASSED_ON)
        self.assertEqual(together([PASSED_ON, REFUSED]), DIFFERS)
        self.assertEqual(together([PASSED_ON, REFUSED, UNCONFIRMED]), UNCONFIRMED)
        self.assertEqual(together([]), UNCONFIRMED)


@needs_parser
class TestConditions(unittest.TestCase):
    def test_a_row_is_left_out_only_where_sqlite_leaves_it_out(self) -> None:
        for condition, stays_out in CONDITIONS.items():
            sql = f"SELECT id, receiver_name AS who FROM orders WHERE {condition}"
            for dialect in ("sqlite", "mysql", "postgres", ""):
                with self.subTest(condition, dialect=dialect):
                    word = words(sql, dialect=dialect)["who"]
                    self.assertEqual(wrong(word, 1, sql, "orders", "receiver_name"), "")
                    if dialect == "sqlite" and condition not in NOT_PROVED:
                        self.assertEqual(word == ROW_LEFT_OUT, stays_out)

    def test_a_row_that_is_left_out_is_left_out_in_sqlite(self) -> None:
        for condition, stays_out in CONDITIONS.items():
            if stays_out:
                with self.subTest(condition):
                    self.assertEqual(wrong(ROW_LEFT_OUT, None, f"SELECT id FROM orders WHERE {condition}", "orders", "receiver_name"), "")


@needs_parser
class TestSelects(unittest.TestCase):
    def test_each_result_has_the_word_that_sqlite_confirms(self) -> None:
        for sql, expected in SELECTS.items():
            with self.subTest(sql):
                found = words(sql)
                self.assertEqual(found, expected)
                names = [d[0] for d in database(FULL).execute(sql).description]
                for name, word in found.items():
                    self.assertEqual(wrong(word, names.index(name) if name else None, sql, "orders", "receiver_name"), "")

    def test_a_group_that_another_column_takes_away_is_no_fault_of_the_empty_name(self) -> None:
        for sql, rows, n, empty, gone, (other, value), let_through in JUDGED:
            with self.subTest(sql):
                self.assertEqual(words(sql)["y"], NOT_COUNTED)
                db = database(rows)
                db.execute(f"update orders set receiver_name = null where rowid = {n}")
                self.assertEqual(Counter(db.execute(sql).fetchall()), Counter(empty))
                self.assertNotEqual(empty, gone)
                db.execute(f"update orders set {other} = ? where rowid = {n}", (value,))
                self.assertEqual(Counter(db.execute(sql).fetchall()), Counter(let_through))
                self.assertEqual(let_through, gone)
                db.execute(f"delete from orders where rowid = {n}")
                self.assertEqual(Counter(db.execute(sql).fetchall()), Counter(gone))

    def test_the_columns_are_those_that_sqlglot_leads_to(self) -> None:
        from sqlglot import exp
        from sqlglot.lineage import lineage
        schema = {"orders": dict.fromkeys(NAMES["orders"], "text"), "delivery_score": dict.fromkeys(NAMES["delivery_score"], "text")}
        for sql in SELECTS:
            if "FILTER" in sql or "OVER w" in sql:  # there a condition or a window is all that names it, and `lineage` leads through columns
                continue
            with self.subTest(sql):
                led = {
                    name for name in words(sql) if name and any(
                        n.name.rpartition(".")[2].strip('"') == "receiver_name" for n in lineage(name, sql, schema=schema, dialect="sqlite").walk()
                        if isinstance(n.source, exp.Table))}
                self.assertEqual(led, set(words(sql)) - {""})


@needs_parser
class TestStored(unittest.TestCase):
    def stored(self, sql: str, tables: dict, params: tuple = ()) -> list:
        made = MADE.replace("receiver, score", "receiver not null, score") if tables is STRICT else MADE
        db = database({"orders": [(1, None, "n", "PAID", 2)], "delivery_score": [(1, "old", 1)]}, made=made)
        db.execute("create unique index one on delivery_score (order_id)")
        try:
            db.execute(sql, params)
        except sqlite3.IntegrityError:
            return [REFUSED]
        return [r[0] for r in db.execute("select receiver from delivery_score order by rowid")]

    def test_what_a_column_gets_from_an_empty_one(self) -> None:
        select = "INSERT INTO delivery_score (order_id, receiver) SELECT o.id + 5, o.receiver_name FROM orders o"
        cases = [
            (select, TABLES, PASSED_ON, ["old", None]),
            (select, STRICT, REFUSED, [REFUSED]),
            (f"{select} WHERE o.receiver_name IS NOT NULL AND o.status = 'PAID'", STRICT, ROW_LEFT_OUT, ["old"]),
            (select.replace("o.receiver_name", "IFNULL(o.receiver_name, '-')"), STRICT, REPLACED, ["old", "-"]),
            ("INSERT INTO delivery_score SELECT id + 5, receiver_name, 1 FROM orders", TABLES, PASSED_ON, ["old", None]),
            ("UPDATE delivery_score SET receiver = (SELECT o.receiver_name FROM orders o WHERE o.id = order_id)", TABLES, PASSED_ON, [None]),
            ("UPDATE delivery_score SET receiver = (SELECT o.receiver_name FROM orders o WHERE o.id = order_id)", STRICT, REFUSED, [REFUSED]),
            ("UPDATE delivery_score SET receiver = o.receiver_name FROM orders o WHERE o.id = order_id AND o.receiver_name <> ''", TABLES, ROW_LEFT_OUT, ["old"]),
            ("UPDATE delivery_score SET receiver = COALESCE(o.receiver_name, '?') FROM orders o WHERE o.id = order_id", TABLES, REPLACED, ["?"]),
            ("INSERT INTO delivery_score (order_id, receiver) SELECT id, receiver_name FROM orders WHERE true "
             "ON CONFLICT (order_id) DO UPDATE SET receiver = excluded.receiver", TABLES, PASSED_ON, [None]),
            ("INSERT INTO delivery_score (order_id, receiver) SELECT id, receiver_name FROM orders WHERE true "
             "ON CONFLICT (order_id) DO UPDATE SET receiver = COALESCE(excluded.receiver, delivery_score.receiver)", TABLES, UNCONFIRMED, ["old"]),
        ]
        for sql, tables, word, held in cases:
            with self.subTest(sql, word=word):
                self.assertEqual(words(sql, tables=tables).get("receiver"), word)
                self.assertEqual(self.stored(sql, tables), held)

    def test_what_a_column_gets_when_the_program_gives_nothing(self) -> None:
        cases = [
            ("INSERT INTO delivery_score (order_id, receiver) VALUES (7, ?)", TABLES, PASSED_ON, ["old", None]),
            ("INSERT INTO delivery_score (order_id, receiver) VALUES (7, ?)", STRICT, REFUSED, [REFUSED]),
            ("INSERT INTO delivery_score (order_id, receiver) VALUES (7, COALESCE(?, '-'))", STRICT, REPLACED, ["old", "-"]),
            ("INSERT INTO delivery_score (order_id, receiver) VALUES (7, COALESCE(?, NULL))", TABLES, PASSED_ON, ["old", None]),
            ("INSERT OR IGNORE INTO delivery_score (order_id, receiver) VALUES (7, ?)", STRICT, UNCONFIRMED, ["old"]),
            ("UPDATE delivery_score SET receiver = ? WHERE order_id = 1", TABLES, PASSED_ON, [None]),
            ("UPDATE delivery_score SET receiver = COALESCE(?, receiver) WHERE order_id = 1", TABLES, UNCONFIRMED, ["old"]),
        ]
        for sql, tables, word, held in cases:
            with self.subTest(sql, word=word):
                self.assertEqual(words(sql, "", tables=tables).get("receiver"), word)
                self.assertEqual(self.stored(sql, tables, (None,)), held)

    def test_a_column_that_is_set_without_a_value_from_outside(self) -> None:
        for sql, tables, word, held in [
            ("INSERT INTO delivery_score (order_id, score) VALUES (7, 1)", TABLES, PASSED_ON, ["old", None]),
            ("INSERT INTO delivery_score (order_id, score) VALUES (7, 1)", STRICT, REFUSED, [REFUSED]),
            ("INSERT INTO delivery_score (order_id, receiver) VALUES (7, 'x')", TABLES, REPLACED, ["old", "x"]),
            ("UPDATE delivery_score SET receiver = NULL", TABLES, PASSED_ON, [None]),
            ("UPDATE delivery_score SET receiver = NULL", STRICT, REFUSED, [REFUSED]),
        ]:
            with self.subTest(sql, word=word):
                self.assertEqual(words(sql, "", tables=tables).get("receiver"), word)
                self.assertEqual(self.stored(sql, tables), held)

    def test_an_empty_value_that_no_column_explains_is_told(self) -> None:
        """The order without a name stays out, and the score gets an empty receiver all the same: nothing was joined to it."""
        sql = ("UPDATE delivery_score SET receiver = o.receiver_name FROM delivery_score s LEFT JOIN orders o "
               "ON o.id = s.order_id AND o.receiver_name IS NOT NULL WHERE s.order_id = delivery_score.order_id")
        self.assertEqual((words(sql)["receiver"], words(sql, "")["receiver"]), (ROW_LEFT_OUT, UNCONFIRMED))
        self.assertEqual(self.stored(sql, TABLES), [None])


@needs_parser
class TestDialects(unittest.TestCase):
    def word(self, sql: str, dialect: str, tables: dict = TABLES, source: str = "receiver_name", to: str = "receiver") -> str | None:
        return words(sql, source, tables=tables, dialect=dialect).get(to)

    def test_where_the_servers_differ_nothing_is_said_without_knowing_which_one_it_is(self) -> None:
        for given, mysql, postgres in [("CONCAT(receiver_name, '!')", PASSED_ON, REPLACED), ("GREATEST(receiver_name, 'a')", PASSED_ON, REPLACED),
                                       ("receiver_name || '!'", UNCONFIRMED, PASSED_ON), ("UPPER(receiver_name)", PASSED_ON, PASSED_ON)]:
            with self.subTest(given):
                sql = f"SELECT {given} AS receiver FROM orders"
                both = mysql if mysql == postgres else UNCONFIRMED
                self.assertEqual([self.word(sql, d) for d in ("mysql", "postgres", "")], [mysql, postgres, both])

    def test_mysql_refuses_null_for_certain_only_in_a_single_row(self) -> None:
        one, more = "INSERT INTO delivery_score (order_id, receiver) VALUES (1, ?)", "INSERT INTO delivery_score (order_id, receiver) VALUES (1, ?), (2, ?)"
        change = "UPDATE delivery_score SET receiver = ? WHERE order_id = 1"
        for sql, mysql in ((one, REFUSED), (more, UNCONFIRMED), (change, UNCONFIRMED), (one.replace("INSERT", "INSERT IGNORE"), UNCONFIRMED)):
            with self.subTest(sql):
                self.assertEqual(self.word(sql, "mysql", STRICT, ""), mysql)
        self.assertEqual(self.word(change, "postgres", STRICT, ""), REFUSED)

    def test_mysql_forms(self) -> None:
        joined = "UPDATE delivery_score s JOIN orders o ON o.id = s.order_id SET s.receiver = o.receiver_name"
        self.assertEqual(self.word(joined, "mysql"), PASSED_ON)
        self.assertEqual(self.word(f"{joined} WHERE o.receiver_name <> ''", "mysql"), ROW_LEFT_OUT)
        self.assertEqual(self.word("UPDATE orders SET nick = 'x', receiver_name = nick", "mysql", source="nick", to="receiver_name"), None)
        self.assertEqual(words("SELECT id FROM orders WHERE receiver_name <=> 'a'", dialect="mysql"), {"": ROW_LEFT_OUT})
        upsert = "INSERT INTO delivery_score (order_id, receiver) VALUES (?, ?) ON DUPLICATE KEY UPDATE receiver = VALUES(receiver)"
        self.assertEqual(self.word(upsert, "mysql", source=""), PASSED_ON)
        self.assertEqual(self.word("REPLACE INTO delivery_score (order_id, receiver) VALUES (?, ?)", "mysql", STRICT, ""), REFUSED)

    def test_names_in_other_letters_and_with_a_schema(self) -> None:
        self.assertEqual(words("SELECT O.Receiver_Name AS Who FROM orders O", dialect="mysql"), {"who": PASSED_ON})
        there = {TableName("shop", "orders"): TABLES[ORDERS]}
        self.assertEqual(words("SELECT shop.orders.receiver_name AS who FROM shop.orders", tables=there), {"who": PASSED_ON})


@needs_parser
class TestNotSettled(unittest.TestCase):
    def test_what_cannot_be_read_is_unconfirmed_and_has_a_reason(self) -> None:
        from gungye_wiki.adapters.table_access.sql_values import read_values
        for sql in (
            "SELECT receiver_name FROM orders WHERE receiver_name IS NOT NULL AND anc_hole_0",
            "SELECT anc_hole_0, receiver_name FROM orders WHERE receiver_name IS NOT NULL",
            "SELECT receiver_name FROM orders WHERE receiver_name IS NOT NULL anc_hole_0",
            "SELECT * FROM orders o JOIN unknown_table u ON u.id = o.id",
            "WITH RECURSIVE t AS (SELECT receiver_name FROM orders UNION ALL SELECT receiver_name FROM t) SELECT receiver_name FROM t",
            "MERGE INTO delivery_score s USING orders o ON s.order_id = o.id WHEN MATCHED THEN UPDATE SET receiver = o.receiver_name",
            "SELECT receiver_name, COUNT(*) FROM orders GROUP BY receiver_name WITH ROLLUP",
            "SELECT q.receiver_name FROM orders o, LATERAL (SELECT o.receiver_name) q",
        ):
            with self.subTest(sql):
                found = read_values(sql, TABLES, "postgres" if "LATERAL" in sql or "MERGE" in sql else "mysql")
                self.assertTrue(found.unsure)
                self.assertEqual({s.if_empty for s in found.steps if s.source and s.source.column == "receiver_name"}, {UNCONFIRMED})

    def test_a_text_that_is_no_sql_says_so(self) -> None:
        from gungye_wiki.adapters.table_access.sql_values import read_values
        self.assertEqual((read_values("SELECT FROM WHERE (", TABLES).steps, read_values("SELECT FROM WHERE (", TABLES).unsure), ((), "unreadable SQL"))

    def test_a_table_without_a_definition_takes_nothing_for_certain(self) -> None:
        self.assertEqual(words("INSERT INTO other (who) SELECT receiver_name FROM orders").get("who"), UNCONFIRMED)


if __name__ == "__main__":
    unittest.main()
