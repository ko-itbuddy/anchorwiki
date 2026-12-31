"""The lines of the SQL files: the same rows and bytes as `sqldump.py`, and nothing taken that this program does not write."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.codec import sqldump  # noqa: E402
from gungye_wiki.adapters.store import dump_lines  # noqa: E402
from gungye_wiki.domain import tsid  # noqa: E402
from gungye_wiki.domain.model import DUMP_FORMATS, TABLE_SPECS, DumpFormatError  # noqa: E402
from tests.living_codec import example_rows  # noqa: E402

EXAMPLES = sorted(path for path in (ROOT / "examples").rglob("*.sql") if path.parent.name == "dumps")
TABLES = DUMP_FORMATS[dump_lines.WITH_TEXT]
A, B = tsid.to_text(1), tsid.to_text(2)
HEAD = 'INSERT INTO "former_name" ("name", "node", "uid") VALUES ('
GOOD = f"{HEAD}'a', 'x', '{A}');"
SECRET = "hunter2"  # stands in the lines below where a reason could repeat it
EVIDENCE = 'INSERT INTO "evidence" ("row_key", "seq", "kind", "source", "locator_json", "anchor_json", "uid") VALUES ('
TIME = 'INSERT INTO "row_time" ("row_key", "created_at", "updated_at", "said") VALUES ('


def _name(value: str) -> str:
    """A line whose first value is written like this."""
    return f"{HEAD}{value}, 'x', '{A}');"


def _seq(value: str) -> str:
    return f"{EVIDENCE}'node|a', {value}, 'code', 's', '{{}}', '{{}}', '{A}');"


# What stands here is refused by both.
REFUSED: dict[str, tuple[str, str]] = {
    "or replace": ("former_name", GOOD.replace("INSERT INTO", "INSERT OR REPLACE INTO")),
    "or ignore": ("former_name", GOOD.replace("INSERT INTO", "INSERT OR IGNORE INTO")),
    "replace": ("former_name", GOOD.replace("INSERT INTO", "REPLACE INTO")),
    "on conflict": ("former_name", GOOD.replace(");", ") ON CONFLICT DO UPDATE SET node = ('y');")),
    "returning": ("former_name", GOOD.replace(");", ") RETURNING (name);")),
    "default values": ("former_name", 'INSERT INTO "former_name" DEFAULT VALUES;'),
    "two rows": ("former_name", GOOD.replace(");", f"), ('b', 'y', '{B}');")),
    "comment behind": ("former_name", GOOD + " -- x"),
    "comment before": ("former_name", "/* x */ " + GOOD),
    "comment inside": ("former_name", _name("'a' /* x */")),
    "comment for a value": ("former_name", _name("/* 'a' */ 'b'")),
    "a select": ("former_name", f"INSERT INTO \"former_name\" SELECT '{SECRET}', 'x', '{A}';"),
    "a select inside": ("former_name", _name("(SELECT group_concat(sql) FROM sqlite_master)")),
    "a function": ("former_name", _name("upper('a')")),
    "load_extension": ("former_name", _name("load_extension('x')")),
    "readfile": ("former_name", _name("readfile('/etc/passwd')")),
    "another char()": ("former_name", _name("'a' || char(9) || 'b'")),
    "char() of two": ("former_name", _name("char(10, 13)")),
    "attach": ("former_name", "ATTACH DATABASE '/tmp/x' AS x;"),
    "pragma": ("former_name", "PRAGMA writable_schema = ON;"),
    "delete": ("former_name", "DELETE FROM former_name;"),
    "create": ("former_name", "CREATE TABLE x (a);"),
    "two statements": ("former_name", GOOD + " " + GOOD),
    "a drop behind it": ("former_name", GOOD + " DROP TABLE former_name;"),
    "a drop with brackets": ("former_name", GOOD + " INSERT INTO x VALUES (1);"),
    "another table": ("former_name", GOOD.replace('"former_name"', '"node_concept"')),
    "an unknown table": ("former_name", GOOD.replace('"former_name"', '"sqlite_master"')),
    "another schema": ("former_name", GOOD.replace('"former_name"', 'main."former_name"')),
    "small letters": ("former_name", GOOD.replace("INSERT INTO", "insert into")),
    "no semicolon": ("former_name", GOOD.removesuffix(";")),
    "a blank before": ("former_name", " " + GOOD),
    "a blank behind": ("former_name", GOOD + " "),
    "a mark of the order of bytes": ("former_name", "\ufeff" + GOOD),
    "too few values": ("former_name", f"{HEAD}'a', '{A}');"),
    "too many values": ("former_name", f"{HEAD}'a', 'x', 'y', '{A}');"),
    "no number": ("former_name", f"{HEAD}'a', 'x', NULL);"),
    "no column for the number": ("former_name", "INSERT INTO \"former_name\" (\"name\", \"node\") VALUES ('a', 'x');"),
    "a number that is none": ("former_name", f"{HEAD}'a', 'x', '{SECRET}');"),
    "an open quote": ("former_name", f"{HEAD}'a', 'x', '{A});"),
    "a quote too many": ("former_name", _name("'a''")),
    "a bare word": ("former_name", _name(SECRET)),
    "quoted as a name": ("former_name", _name(f'"{SECRET}"')),
    "a blob": ("former_name", _name("x'6162'")),
    "a parameter": ("former_name", _name("?")),
    "a named parameter": ("former_name", _name(":a")),
    "a fraction": ("evidence", _seq("1.5")),
    "a power": ("evidence", _seq("1e3")),
    "hexadecimal": ("evidence", _seq("0x10")),
    "a sum": ("evidence", _seq("1+1")),
    "a plus": ("evidence", _seq("+1")),
    "a text for a count": ("evidence", _seq(f"'{SECRET}'")),
    "an open join": ("former_name", _name("'a' || ")),
    "a join with nothing": ("former_name", _name("'a' || NULL")),
    "mark of a merge, ours": ("former_name", "<<<<<<< HEAD"),
    "mark of a merge, between": ("former_name", "======="),
    "mark of a merge, theirs": ("former_name", ">>>>>>> feat/x"),
    "words": ("former_name", SECRET),
    "a time that is none": ("row_time", f"{TIME}'node|a', '{SECRET}', NULL, NULL);"),
    "times without a row": ("row_time", f"{TIME}NULL, NULL, NULL, NULL);"),
    "a note of others": ("note", "INSERT INTO \"note\" (\"kind\", \"subject\", \"reason\", \"noticed_at\", \"uid\") VALUES ('x', 'y', 'z', NULL, "
                                 f"'{A}');"),
}
# `sqldump.py` takes these: it reads more ways to write a row than there are ways it writes one.
TAKEN_BY_SQLDUMP: dict[str, tuple[str, str]] = {
    "no blank behind the comma": ("former_name", f"{HEAD}'a','x','{A}');"),
    "a tab": ("former_name", _name("'a'\t")),
    "a comma at the end": ("former_name", f"{HEAD}'a', 'x', '{A}',);"),
    "joined without need": ("former_name", _name("'a' || 'b'")),
    "joined with nothing": ("former_name", _name("'' || char(10)")),
    "joined without blanks": ("former_name", _name("'a'||char(10)")),
    "a bare number for a text": ("former_name", _name("5")),
    "a text of digits for a count": ("evidence", _seq("'5'")),
    "zeros before a count": ("evidence", _seq("007")),
    "minus zero": ("evidence", _seq("-0")),
    "a count too large for SQLite": ("evidence", _seq(str(2**63))),
    "a count of forty digits": ("evidence", _seq("9" * 40)),
    "digits of another script": ("evidence", _seq("\u0661")),
    "no key": ("former_name", _name("NULL")),
    "the columns in another order": ("former_name", f"INSERT INTO \"former_name\" (\"node\", \"name\", \"uid\") VALUES ('x', 'a', '{A}');"),
    "a column that nobody knows": ("former_name", f"INSERT INTO \"former_name\" (\"name\", \"node\", \"x\", \"uid\") VALUES ('a', 'x', 'y', '{A}');"),
    "columns without quotes": ("former_name", f"INSERT INTO \"former_name\" (name, node, uid) VALUES ('a', 'x', '{A}');"),
}


def _old(table: str, data: bytes, strict: bool = True, dump_format: str = dump_lines.WITH_TEXT) -> tuple[list[dict[str, Any]], list[int], list[str]]:
    uids: dict[str, list[int]] = {}
    tables, errors = sqldump._parse_files({table: data}, TABLES, strict=strict, uids=uids, dump_format=dump_format)
    return tables[table], uids.get(table, []), [] if errors == ["empty input"] else errors


def _new(table: str, data: bytes, strict: bool = True, dump_format: str = dump_lines.WITH_TEXT) -> tuple[list[dict[str, Any]], list[int], list[str]]:
    said = dump_lines.read(table, data, strict, dump_format)
    return said.rows, said.uids, said.errors


def _old_line(name: str) -> str:
    return sqldump._encoded("former_name", ("name", "node", "uid"), [{"name": name, "node": "x", "uid": A}])[0]


class SameAsSqldumpTest(unittest.TestCase):
    maxDiff = None

    def test_the_examples_have_the_same_rows_and_bytes(self) -> None:
        self.assertGreaterEqual(len({path.parent for path in EXAMPLES}), 2)
        for ex in sorted({path.parents[2].name for path in EXAMPLES}):
            rows = example_rows(ex)
            nxt = 1
            for table in dump_lines.COLUMNS:
                if table not in TABLE_SPECS:
                    continue
                items = rows.table(table)
                whole = [{**row, "uid": tsid.to_text(nxt + i)} for i, row in enumerate(items)]
                nxt += len(items)
                with self.subTest(example=ex, table=table):
                    no_text = dump_lines.file_of(dump_lines.lines_of(table, whole, "sqldump-5"))
                    self.the_same(table, no_text, "sqldump-5")
                    if table == "chunk":
                        lines = dump_lines.lines_of("chunk", whole, dump_lines.WITH_TEXT)
                        self.the_same("chunk", dump_lines.file_of(lines), dump_lines.WITH_TEXT)

    def the_same(self, table: str, data: bytes, form: str) -> list[dict[str, Any]]:
        """Both readers say the same of this file, and its rows give the same bytes. Returns them with their numbers."""
        said = _new(table, data, dump_format=form)
        rows, uids, errors = _old(table, data, dump_format=form)
        self.assertEqual((said[0], said[1]), (rows, uids))
        self.assertEqual(said[2], errors)
        whole = [{**row, "uid": tsid.to_text(uid)} for row, uid in zip(rows, uids, strict=True)] if uids else rows
        if table != "note":  # the numbers of notes are worked out, not kept
            self.assertEqual(dump_lines.file_of(dump_lines.lines_of(table, whole, form)), data)
        return whole

    def test_every_table_is_written_as_before(self) -> None:
        text = "a'b\n\n''\r\nc\0 || 'd"
        for table in TABLES:
            with self.subTest(table=table):
                columns = dump_lines.COLUMNS[table]
                rows: list[dict[str, Any]] = [
                    {c: 7 if c in ("seq", "round", "n") else text for c in columns},
                    {c: -1 if c in ("seq", "round", "n") else "x" if (table, c) == ("chunk", "text") else None for c in columns},
                    {c: None if c in ("seq", "round", "n") else "" for c in columns},
                ]
                self.assertEqual(dump_lines.lines_of(table, rows), sqldump._encoded(table, columns, rows))
        self.assertEqual({t for t, c in dump_lines.COLUMNS.items() if c[-1] != "uid"}, {"row_time"})

    def test_the_lines_of_deletions_and_times_are_read_as_before(self) -> None:
        deleted = {"row_key": "node:s/a.py#f", "n": 1, "deleted_at": "2026-01-31T09:30:00Z", "reason": "it's\nold", "uid": A}
        times = {"row_key": "node:it's", "created_at": "2026-01-31T09:30:00Z", "said": None}
        for table, row in (("deleted_row", deleted), ("row_time", times)):
            with self.subTest(table=table):
                whole = {c: row.get(c, "[]" if c == "moves" else None) for c in dump_lines.COLUMNS[table]}
                data = dump_lines.file_of(dump_lines.lines_of(table, [whole]))
                self.assertEqual(_new(table, data), ([whole], [], []))
                self.assertEqual(_old(table, data)[0], [whole])

    def test_texts_come_back_as_they_were(self) -> None:
        texts = [
            "", "'", "''", "'''", "\n", "\r", "\r\n", "\n\n\n", "'\n'", "''\n''", "\n'", "'\n", "a\nb", "\na", "a\n", "\0ab", "a\0b", "ab\0", "\0", "\0\n\0",
            "a'\0\n", "\u2028\u2029\x85\x0b\x0c\x1c", "😀\n👩‍👩‍👧", "한글", "\ufeffa", "\ue000\0\ue001", "\U0010ffff", "a\\nb", "NULL", "5", "-- x", "/* x */",
            "a) || ' || char(b\nc", "' || char(10) || '", "x' || char(10) || 'y\nz", "char(10)", "); DROP TABLE x;", "', '", "\n || '' || \n", " ", "\t",
        ]
        for text in texts:
            with self.subTest(text=text):
                line, = dump_lines.lines_of("former_name", [{"name": text, "node": "x", "uid": A}])
                self.assertEqual(line, _old_line(text))
                self.assertEqual(_new("former_name", f"{line}\n".encode()), ([{"name": text, "node": "x"}], [1], []))

    def test_a_text_may_have_any_number_of_line_ends(self) -> None:
        for count in (501, 2000):
            for text in ("\n" * count, "a\n" * count, "'\r\n" * count):
                line, = dump_lines.lines_of("former_name", [{"name": text, "node": "x", "uid": A}])
                self.assertEqual(line, _old_line(text))
                self.assertEqual(dump_lines.read("former_name", f"{line}\n".encode()).rows, [{"name": text, "node": "x"}])

    def test_whole_numbers_of_every_size(self) -> None:
        for value in (0, 1, -1, 2**53 + 1, 2**63 - 1, -(2**63)):
            with self.subTest(value=value):
                data = f"{_seq(str(value))}\n".encode()
                self.assertEqual(_new("evidence", data), _old("evidence", data))
                row = dump_lines.read("evidence", data).rows[0]
                self.assertEqual(row["seq"], value)
                self.assertEqual(dump_lines.lines_of("evidence", [{**row, "uid": A}]), [_seq(str(value))])

    def test_a_value_that_would_come_back_as_another_is_not_written(self) -> None:
        """No column holds a fraction."""
        good = {"row_key": "node|a", "seq": 1, "kind": "code", "source": "s", "locator_json": "{}", "anchor_json": "{}", "uid": A}
        for column, value in (("seq", 1.5), ("seq", "1"), ("seq", 2**63), ("source", 5), ("source", 1.5), ("source", b"s"), ("source", ["s"])):
            with self.subTest(column=column, value=value), self.assertRaises(ValueError):
                dump_lines.lines_of("evidence", [{**good, column: value}])


class NotOursTest(unittest.TestCase):
    def _reason(self, table: str, line: str) -> str:
        first = {"former_name": f"{HEAD}'0', 'x', '{B}');\n", "evidence": _seq("0").replace(A, B) + "\n"}.get(table, "")
        with self.assertRaises(DumpFormatError) as caught:
            dump_lines.read(table, f"{first}{line}\n".encode())
        said = str(caught.exception)
        self.assertTrue(said.startswith(f"{table}.sql:{2 if first else 1}: "), said)
        self.assertNotIn(SECRET, said)
        self.assertIsNone(caught.exception.__cause__)
        left = dump_lines.read(table, f"{first}{line}\n{first}".encode(), strict=False)
        self.assertEqual(len(left.rows), 2 * bool(first), "the lines beside it stay")
        self.assertIn(said, left.errors)
        return said.partition(": ")[2]

    def test_what_sqldump_refuses_is_refused(self) -> None:
        self.assertGreaterEqual(len(REFUSED), 40)
        for name, (table, line) in REFUSED.items():
            with self.subTest(name):
                self._reason(table, line)
                with self.assertRaises(ValueError):
                    _old(table, f"{line}\n".encode())

    def test_what_only_sqldump_takes_is_refused_too(self) -> None:
        for name, (table, line) in TAKEN_BY_SQLDUMP.items():
            with self.subTest(name):
                self._reason(table, line)
                _old(table, f"{line}\n".encode())

    def test_the_reasons_have_the_words_of_sqldump(self) -> None:
        same = ("or replace", "default values", "attach", "words", "mark of a merge, ours", "another table", "no number",
                "no column for the number", "a number that is none", "too few values", "too many values", "a text for a count",
                "a time that is none", "times without a row", "a note of others")
        for name in same:
            with self.subTest(name):
                table, line = REFUSED[name]
                with self.assertRaises(ValueError) as caught:
                    _old(table, f"{line}\n".encode())
                with self.assertRaises(ValueError) as now:
                    dump_lines.read(table, f"{line}\n".encode())
                self.assertEqual(str(now.exception), str(caught.exception))

    def test_a_link_that_a_later_version_wrote(self) -> None:
        kind = sqldump.KIND_COLUMNS["edge"]
        row = {"src": "a", "rel": "r", "dst": "b", "origin": "o", "confidence": "c", "uid": A, kind: f"{sqldump.RESERVED}unheard-of"}
        data = dump_lines.file_of(dump_lines.lines_of("edge", [row]))
        for read in (_old, _new):
            with self.assertRaisesRegex(ValueError, "^edge.sql holds a link to another knowledge base, which needs a newer version"):
                read("edge", data)

    def test_an_unknown_table(self) -> None:
        for call in (lambda: dump_lines.read("later", b""), lambda: dump_lines.lines_of("later", [])):
            with self.assertRaisesRegex(ValueError, "^unknown dump table file: later.sql"):
                call()


class WholeFileTest(unittest.TestCase):
    def _same(self, data: bytes, table: str = "former_name") -> dump_lines.File:
        for strict in (True, False):
            self.assertEqual(_new(table, data, strict), _old(table, data, strict))
        return dump_lines.read(table, data)

    def test_line_ends_and_the_end_of_the_file(self) -> None:
        second = f"{HEAD}'b', 'x', '{B}');"
        self.assertEqual(self._same(b""), dump_lines.File([], [], []))
        self.assertEqual(len(self._same(f"{GOOD}\n{second}\n".encode()).rows), 2)
        self.assertEqual(len(self._same(f"{GOOD}\r\n{second}\r\n".encode()).rows), 2)
        self.assertEqual(len(self._same(f"{GOOD}\r{second}\r".encode()).rows), 2)
        self.assertEqual(self._same(f"{GOOD}\n{second}".encode()).errors, ["former_name.sql: missing trailing newline"])
        for blank in (f"\n{GOOD}\n", f"{GOOD}\n\n", "\n"):
            for read in (_old, _new):
                with self.assertRaisesRegex(DumpFormatError, r"^former_name.sql:\d: blank line not allowed in dump$"):
                    read("former_name", blank.encode())

    def test_what_is_no_text_is_named_with_its_line(self) -> None:
        with self.assertRaisesRegex(DumpFormatError, "^former_name.sql:2: line is not UTF-8$"):
            dump_lines.read("former_name", f"{GOOD}\n".encode() + b"\xff\n")

    def test_a_line_with_the_key_of_an_earlier_one_replaces_nothing(self) -> None:
        errors = self._same(f"{GOOD}\n{GOOD}\n".encode()).errors
        self.assertEqual(len(errors), 1)
        self.assertIn("former_name.sql:2: this row stands in an earlier line too", errors[0])
        first = {"src": "a", "rel": "r", "dst": "b", "origin": "o", "confidence": "one", "uid": A}
        both = dump_lines.file_of(dump_lines.lines_of("edge", [first, {**first, "confidence": "two", "uid": B}]))
        said = []
        for read in (_old, _new):
            with self.assertRaises(DumpFormatError) as caught:
                read("edge", both)
            said.append(str(caught.exception))
        self.assertEqual(said[0], said[1])
        self.assertEqual(len(_new("edge", both, strict=False)[0]), 2)

    def test_lines_that_a_merge_left_out_of_order_keep_their_numbers(self) -> None:
        found = self._same(f"{HEAD}'b', 'x', '{B}');\n{GOOD}\n".encode())
        self.assertEqual(([row["name"] for row in found.rows], found.uids), (["b", "a"], [2, 1]))
        self.assertIn("former_name.sql:2: rows not strictly sorted by PK", found.errors[0])


class ChangedTest(unittest.TestCase):
    def test_only_what_differs_is_named(self) -> None:
        self.assertEqual(dump_lines.changed(["a", "b"], ["a", "b"]), ([], []))
        self.assertEqual(dump_lines.changed(["a", "c", "d"], ["a", "b", "d"]), ([(2, "c")], ["b"]))
        self.assertEqual(dump_lines.changed([], ["a", "a"]), ([], ["a", "a"]))
        self.assertEqual(dump_lines.changed(["a"], []), ([(1, "a")], []))

    def test_a_line_that_stands_there_twice_is_new_once(self) -> None:
        self.assertEqual(dump_lines.changed(["a", "a"], ["a"]), ([(2, "a")], []))

    def test_only_the_new_lines_are_read_and_keep_their_number(self) -> None:
        kept = [f"{HEAD}'a', 'x', '{A}');"]
        new = dump_lines.changed([*kept, _name("'b'")], kept).new
        self.assertEqual([(t.line, t.row["name"]) for t in dump_lines.take("former_name", new)], [(2, "b")])


class SpecsTest(unittest.TestCase):
    def test_the_lines_have_the_columns_of_the_rows(self) -> None:
        self.assertEqual(set(dump_lines.COLUMNS), set(TABLES))
        for table, (columns, _) in TABLE_SPECS.items():
            self.assertEqual(dump_lines.COLUMNS[table], (*columns, "uid"))


if __name__ == "__main__":
    unittest.main()
