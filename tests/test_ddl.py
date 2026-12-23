"""Database structure from invented MySQL definition files: exact facts and reason codes."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.ddl.files import load_sql_files  # noqa: E402
from kagkit.adapters.ddl.mysql_lexer import split  # noqa: E402
from kagkit.application.db_schema_uc import DbSchema, DdlSource, read_db_schema  # noqa: E402
from kagkit.domain.db_schema import (  # noqa: E402
    AddColumn,
    AddForeignKey,
    Catalog,
    Column,
    ForeignKey,
    Place,
    SourceDdl,
    Statement,
    TableName,
    is_undo_file,
    order_files,
)

FIXTURES = ROOT / "tests" / "fixtures" / "ddl"
HAS_PARSER = importlib.util.find_spec("sqlglot") is not None
needs_parser = unittest.skipUnless(HAS_PARSER, "needs the ddl extra (uv run --extra ddl)")


def read(sql: str | dict[str, str], schema: str = "app", dialect: str = "mysql") -> DbSchema:
    from kagkit.adapters.ddl.sql_files import SqlDdlReader

    files = {"a.sql": sql} if isinstance(sql, str) else sql
    return read_db_schema([DdlSource("s", files, schema=schema, dialect=dialect)], SqlDdlReader())


class TestWithoutParser(unittest.TestCase):
    def test_file_order(self) -> None:
        names = ["V10__c.sql", "V2__b.sql", "V1_1__x.sql", "V1__a.sql", "R__view.sql"]
        self.assertEqual(
            order_files(names),
            (["V1__a.sql", "V1_1__x.sql", "V2__b.sql", "V10__c.sql", "R__view.sql"], []),
        )
        self.assertEqual(order_files(["001_a.sql", "002_b.sql"])[1], [])
        ordered, doubtful = order_files(["10_b.sql", "2_a.sql"])
        self.assertEqual(ordered, ["2_a.sql", "10_b.sql"])
        self.assertTrue(doubtful)

    def test_undo_files(self) -> None:
        for name in ("U3__x.sql", "db/0001_x.down.sql", "x.rollback.sql"):
            self.assertTrue(is_undo_file(name), name)
        for name in ("V3__x.sql", "0001_x.up.sql", "Users__x.sql", "down.sql"):
            self.assertFalse(is_undo_file(name), name)

    def test_split_keeps_quotes_bodies_and_delimiters_whole(self) -> None:
        script = (
            "SELECT 'a;b\\';', \"c;\", `d;`; -- e;\n# f;\n/* g; */ DO 1;\n"
            "DELIMITER $$\nCREATE PROCEDURE p() BEGIN DO 1; DO 2; END$$\nDELIMITER ;\nDO 3"
        )
        found = [" ".join(t.text for t in s.tokens) for s in split(script)]
        self.assertEqual(len(found), 4)
        self.assertTrue(found[2].endswith("END"))
        self.assertEqual(found[3], "DO 3")
        self.assertTrue(list(split("DO 1; SELECT 'open"))[-1].broken)

    def test_same_name_on_another_server_is_another_table(self) -> None:
        place = Place("a.sql", 1, 1)
        columns = (AddColumn(Column("id", "int", place)),)
        make = Statement("create", place, table=TableName("app", "t"), changes=columns)
        point = Statement(
            "alter",
            place,
            table=TableName("app", "t"),
            changes=(AddForeignKey(ForeignKey("f", ("id",), "app", "only_a", ("id",), place)),),
        )
        catalog = Catalog()
        only_a = Statement("create", place, table=TableName("app", "only_a"), changes=columns)
        catalog.apply(SourceDdl("one", "server-a", "", (("a.sql", (make, only_a)),)))
        catalog.apply(SourceDdl("two", "server-b", "", (("a.sql", (make, point)),)))
        self.assertEqual(
            sorted(t.id for t in catalog.tables.values()),
            ["table.server-a/app/only_a", "table.server-a/app/t", "table.server-b/app/t"],
        )
        links, gaps = catalog.references()
        self.assertEqual((links, [g.reason for g in gaps]), ([], ["reference-unresolved"]))

    def test_loader_leaves_out_and_reports(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "ok.sql").write_text("DO 1;", encoding="utf-8")
            (Path(folder) / "bad.sql").write_bytes(b"\xff\xfe\xfa")
            (Path(folder) / ("sec" + "ret.sql")).write_text("DO 1;", encoding="utf-8")
            files, gaps = load_sql_files("s", folder)
        self.assertEqual(list(files), ["ok.sql"])
        self.assertEqual(sorted(g.reason for g in gaps), ["not-utf8", "sensitive-name"])


@needs_parser
class TestFixture(unittest.TestCase):
    data: dict
    raw: str

    @classmethod
    def setUpClass(cls) -> None:
        done = subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts" / "ddl.py"),
                f"--source=shop={FIXTURES / 'shop'},dialect=mysql",
                f"--source=archive={FIXTURES / 'archive'},group=cold,schema=shop,dialect=mysql",
                "--json",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        assert done.returncode == 0, done.stderr
        cls.raw = done.stdout + done.stderr
        cls.data = json.loads(done.stdout)
        cls.tables = {t["id"]: t for t in cls.data["tables"]}

    def test_tables_and_columns(self) -> None:
        found = {i: [(c["name"], c["type"]) for c in t["columns"]] for i, t in self.tables.items()}
        self.assertEqual(
            found,
            {
                "table.cold/shop/orders": [("id", "bigint")],
                "table.shop/shop/copied": [],
                "table.shop/shop/member": [
                    ("member_id", "bigint(20) unsigned"),
                    ("email", "varchar(120)"),
                    ("grade", "enum(2 values)"),
                    ("spot", "point"),
                    ("seen_at", "timestamp"),
                ],
                "table.shop/shop/odd": [("id", "int"), ("parent", "int")],
                "table.shop/shop/orders": [
                    ("id", "int"),
                    ("memo", "text"),
                    ("customer_id", "bigint unsigned"),
                    ("amount", "decimal(12,2)"),
                ],
            },
        )
        incomplete = {i.rsplit("/", 1)[1] for i, t in self.tables.items() if t["incomplete"]}
        self.assertEqual(incomplete, {"copied", "odd", "member"})

    def test_attributes_and_places(self) -> None:
        member = self.tables["table.shop/shop/member"]
        self.assertEqual(member["options"], {"engine": "InnoDB", "charset": "utf8mb4", "comment": "people"})
        self.assertEqual((member["place"]["file"], member["place"]["line"]), ("V1__init.sql", 4))
        self.assertEqual([p["file"] for p in member["changed_at"]], ["V2__change.sql"] * 2)
        self.assertEqual([(k["kind"], k["columns"]) for k in member["keys"]], [("primary", ["member_id"])])
        key, email, grade, _, seen = member["columns"]
        self.assertEqual((key["comment"], key["nullable"], key["auto_increment"]), ("it's; the, key", False, True))
        self.assertEqual((email["has_default"], email["charset"], grade["has_default"]), (True, "ascii", False))
        self.assertIsNone(seen["nullable"])
        amount = self.tables["table.shop/shop/orders"]["columns"][3]
        self.assertEqual((amount["place"]["file"], amount["place"]["line"]), ("V2__change.sql", 3))

    def test_reference_follows_renames(self) -> None:
        self.assertEqual(
            [(r["src"], r["dst"], r["name"]) for r in self.data["references"]],
            [("column.shop/shop/orders::customer_id", "column.shop/shop/member::member_id", "orders_ibfk_1")],
        )

    def test_everything_unread_is_a_gap(self) -> None:
        self.assertEqual(
            [(g["reason"], g["place"]["line"]) for g in self.data["gaps"]],
            [
                ("unknown-type", 4),
                ("inline-reference", 5),
                ("columns-from-query", 7),
                ("unknown-table", 8),
                ("reference-unresolved", 9),
                ("dynamic-ddl", 10),
                ("unsupported-statement", 11),
            ],
        )
        coverage = self.data["coverage"]
        self.assertEqual((coverage["create_tables_read"], coverage["create_tables_in_text"]), (5, 5))
        self.assertEqual(coverage["undo_files"], ["shop:U10__gaps.sql"])

    def test_no_data_values_in_the_output(self) -> None:
        for value in ("hidden_value", "gold", "silver", "1.5", "77"):
            self.assertNotIn(value, self.raw)


@needs_parser
class TestStatements(unittest.TestCase):
    def check(self, sql: str, columns: list[str], reasons: tuple[str, ...] = ()) -> DbSchema:
        found = read("CREATE TABLE t (a int, b int, KEY k (b));" + sql)
        table = next(t for t in found.catalog.tables.values() if t.name in ("t", "u"))
        self.assertEqual([c.name for c in table.columns], columns, sql)
        self.assertEqual(tuple(g.reason for g in found.gaps), reasons, sql)
        return found

    def test_alter_forms(self) -> None:
        for sql, columns in {
            "ALTER TABLE t ADD (c int, d varchar(3) NOT NULL)": ["a", "b", "c", "d"],
            "ALTER TABLE t ADD c int FIRST, DROP COLUMN a": ["c", "b"],
            "ALTER TABLE t MODIFY a bigint COMMENT 'x' AFTER b": ["b", "a"],
            "ALTER TABLE t ADD KEY k2 (c), ADD c int": ["a", "b", "c"],
            "ALTER TABLE t ADD KEY k (a), DROP KEY k": ["a", "b"],
            "ALTER TABLE t RENAME INDEX k TO j; DROP INDEX j ON t": ["a", "b"],
            "ALTER TABLE t RENAME u": ["a", "b"],
            "ALTER TABLE t CONVERT TO CHARACTER SET utf8mb4 COLLATE utf8mb4_bin": ["a", "b"],
            "ALTER TABLE t ADD PARTITION (PARTITION p2 VALUES LESS THAN (9))": ["a", "b"],
            "ALTER TABLE t ADD CONSTRAINT c CHECK (a > 0) NOT ENFORCED; ALTER TABLE t DROP CHECK c": ["a", "b"],
            "ALTER TABLE t ALTER a SET DEFAULT 5, ALTER b DROP DEFAULT": ["a", "b"],
            "CREATE UNIQUE INDEX i ON t (a, b DESC) ALGORITHM=INPLACE LOCK=NONE": ["a", "b"],
            "CREATE TABLE IF NOT EXISTS t (z int)": ["a", "b"],
        }.items():
            with self.subTest(sql):
                self.check(sql, columns)

    def test_a_change_that_cannot_apply_is_reported(self) -> None:
        for sql, reason in {
            "ALTER TABLE t DROP z": "unknown-column",
            "ALTER TABLE t ADD a int": "duplicate-column",
            "ALTER TABLE t DROP KEY z": "unknown-key",
            "ALTER TABLE t ADD KEY (z)": "unknown-column",
            "CREATE TABLE t (z int)": "duplicate-table",
            "ALTER TABLE t ADD COLUMN IF NOT EXISTS z int": "unknown-type",
            "ALTER TABLE t WOBBLE": "unsupported-action",
        }.items():
            with self.subTest(sql):
                found = self.check(sql, ["a", "b"], (reason,))
                self.assertTrue(all(t.incomplete for t in found.catalog.tables.values()))

    def test_the_extra_pins_the_version_the_reader_accepts(self) -> None:
        from kagkit.adapters.ddl.mysql_sqlglot import PINNED

        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(project["project"]["optional-dependencies"]["ddl"], [f"sqlglot=={PINNED}"])

    def test_types_are_kept_as_written(self) -> None:
        for text in ("real", "double precision", "tinyint(1)", "geometry", "float unsigned", "national varchar(5)"):
            table = next(iter(read(f"CREATE TABLE t (a {text} NOT NULL)").catalog.tables.values()))
            self.assertEqual(table.columns[0].type, text)

    def test_schema_must_be_known(self) -> None:
        found = read("CREATE DATABASE d; CREATE TABLE t (a int); CREATE TABLE d.u (a int)", schema="")
        self.assertEqual([t.id for t in found.catalog.tables.values()], ["table.s/d/u"])
        self.assertEqual([g.reason for g in found.gaps], ["schema-unknown"])

    def test_foreign_key_index_is_the_servers(self) -> None:
        sql = (
            "CREATE TABLE p (id int PRIMARY KEY);"
            "CREATE TABLE c (p_id int, CONSTRAINT fk FOREIGN KEY (p_id) REFERENCES p (id));"
            "ALTER TABLE c DROP FOREIGN KEY fk, DROP INDEX fk"
        )
        found = read(sql)
        self.assertEqual((found.gaps, found.references), ([], []))

    def test_lost_create_table_is_counted(self) -> None:
        found = read("SOURCE other.sql\nCREATE TABLE t (a int);")
        self.assertEqual({g.reason for g in found.gaps}, {"includes-file", "create-table-count"})


if __name__ == "__main__":
    unittest.main()
