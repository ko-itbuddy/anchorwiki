"""From `add_source.py` to the tables of a repository: the note on definition files and the binding of the connection."""

from __future__ import annotations

import json
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests import sourced  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.application.definition_files_uc import definition_files  # noqa: E402
from gungye_wiki.application.gap_uc import offered_places  # noqa: E402
from scripts import add_source, ddl, init, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402

SCHEMA = "CREATE TABLE orders (id INT PRIMARY KEY, state VARCHAR(20));\n"
MIGRATION = "<?php\nSchema::create('orders', function ($table) { $table->id(); });\n"
CODE = {"src/a.ts": "export const a = 1;\n"}
NOT_READ = "Their tables are NOT read until the schema is named"
ORDER_CODE = {"src/orders.ts": '''import mysql from "mysql2/promise";
const pool = mysql.createPool({ host: "localhost" });
export async function cancelOrder(id: number) {
  await pool.execute("UPDATE orders SET state = 'cancelled' WHERE id = ?", [id]);
}
'''}
TWO_SCHEMAS = (
    "CREATE TABLE shop.orders (id INT PRIMARY KEY, state VARCHAR(20));\n"
    "CREATE TABLE archive.orders (id INT PRIMARY KEY, state VARCHAR(20));\n"
)
CANCEL = "fn.api/src/orders.ts::cancelOrder"


def ddl_settings(schema: str = "shop", **more: str) -> str:
    return json.dumps({"ddl": {"schema": schema, "dialect": "mysql", **more}})


class TestDefinitionFiles(unittest.TestCase):
    def test_counts_sql_files_and_migrations_apart(self) -> None:
        found = definition_files([
            "db/schema.sql", "db/V2__more.SQL", "database/migrations/2026_01_01_orders.php",
            "src/Order.php", "src/migrations.php", "readme.md",
        ])
        self.assertEqual((found.sql.count, found.sql.folders, found.sql.more), (2, ("db",), 0))
        self.assertEqual((found.migrations.count, found.migrations.folders), (1, ("database/migrations",)))

    def test_a_folder_below_a_named_one_is_not_named_again(self) -> None:
        found = definition_files(["db/old/a.sql", "db/b.sql", "db-old/c.sql"])
        self.assertEqual(found.sql.folders, ("db", "db-old"))

    def test_a_file_at_the_top_holds_every_folder(self) -> None:
        self.assertEqual(definition_files(["a.sql", "db/b.sql"]).sql.folders, (".",))

    def test_five_folders_are_named_and_the_rest_counted(self) -> None:
        found = definition_files([f"m{n}/a.sql" for n in (7, 3, 1, 5, 2, 6, 4)])
        self.assertEqual((found.sql.folders, found.sql.more, found.sql.count), (("m1", "m2", "m3", "m4", "m5"), 2, 7))

    def test_the_sql_files_of_a_wiki_define_no_tables(self) -> None:
        found = definition_files(["kb/kb.toml", "kb/dumps/node.sql", "kb/dumps/edge.sql", "db/a.sql", "other/dumps/b.sql"])
        self.assertEqual((found.sql.count, found.sql.folders), (2, ("db", "other/dumps")))
        self.assertEqual(definition_files(["kb.toml", "dumps/node.sql"]).sql.count, 0)

    def test_nothing_to_count(self) -> None:
        found = definition_files(["src/a.ts"])
        self.assertEqual((found.sql.count, found.migrations.count), (0, 0))


class KbCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb = self.root / "kb"
        self.ok(init.main, "--kb", str(self.kb), "--pack", str(ROOT / "packs" / "code-repo"))
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\napi = "test"\ndb = "test"\n')

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        done = run(command, *args)
        self.assertEqual(done[0], 0, done)
        return done[1]

    def repo(self, name: str, files: dict[str, str]) -> None:
        folder = self.root / name
        folder.mkdir()
        git(folder, "init", "-b", "main")
        if files:
            commit(folder, files)

    def add(self, name: str, *more: str, folder: str = "", kind: str = "code", branch: str = "main") -> str:
        return self.ok(add_source.main, name, f"../{folder or name}", "--kind", kind, "--branch", branch,
                       "--kb", str(self.kb), *more)

    def printed(self, out: str) -> str:
        """The command that the note gives."""
        [line] = [line for line in map(str.strip, out.splitlines()) if line.startswith("uv run scripts/add_source.py ")]
        return line


class TestNote(KbCase):
    def test_sql_files(self) -> None:
        self.repo("api", {"db/schema.sql": SCHEMA, "db/more.sql": SCHEMA, **CODE})
        out = self.add("api")
        self.assertIn(f"note: 2 SQL file(s) in db. {NOT_READ}", out)
        self.assertNotIn("migration", out)
        self.assertLess(out.index("ok add_source api"), out.index("note:"))

    def test_migrations(self) -> None:
        self.repo("shop", {"database/migrations/2026_01_01_orders.php": MIGRATION})
        out = self.add("shop")
        self.assertIn(f"note: 1 Laravel migration(s) in database/migrations. {NOT_READ}", out)
        self.assertNotIn("SQL file", out)

    def test_both_and_more_folders_than_are_named(self) -> None:
        files = {f"m{n}/a.sql": SCHEMA for n in range(7)}
        self.repo("api", {**files, "database/migrations/a.php": MIGRATION})
        self.assertIn("note: 7 SQL file(s) in m0, m1, m2, m3, m4 and 2 more folder(s), "
                      f"1 Laravel migration(s) in database/migrations. {NOT_READ}", self.add("api"))

    def test_no_definition_files(self) -> None:
        self.repo("api", {"src/migrations.php": MIGRATION, "app/Order.php": MIGRATION, **CODE})
        self.assertNotIn("note:", self.add("api"))

    def test_the_schema_is_named_already(self) -> None:
        self.repo("api", {"db/schema.sql": SCHEMA})
        self.assertNotIn(NOT_READ, self.add("api", "--settings", '{"ddl": {"schema": "shop", "dialect": "mysql"}}'))

    def test_what_nothing_reads_and_what_the_map_alone_reads(self) -> None:
        """The files of tables have been named with the command that has them read; there they are not told as unread once more."""
        self.repo("api", {"db/schema.sql": SCHEMA, "src/a.test.ts": "it()\n", "guide.adoc": "= Guide\n", "tool.py": "A = 1\n", **CODE})
        said = ("note api: not read, no rule takes files of these types: .adoc 1, .ts 1; "
                "read for the map alone (calls, routes, tables), a question does not find other words in them: .ts 1")
        for more in ((), ("--settings", '{"ddl": {"schema": "shop", "dialect": "mysql"}}')):
            with self.subTest(settings=more):
                self.assertEqual([line for line in self.add("api", *more).splitlines() if line.startswith("note api:")], [said])

    def test_the_command_keeps_the_settings_that_were_given(self) -> None:
        self.repo("api", {"db/schema.sql": SCHEMA})
        out = self.add("api", "--settings", '{"map": {"prefix": "/v1"}}')
        settings = shlex.split(self.printed(out))
        self.assertEqual(json.loads(settings[settings.index("--settings") + 1]),
                         {"map": {"prefix": "/v1"}, "ddl": {"schema": "<schema>", "dialect": "<mysql or postgres>"}})

    def test_a_folder_that_is_no_repository(self) -> None:
        (self.root / "plain" / "db").mkdir(parents=True)
        (self.root / "plain" / "db" / "schema.sql").write_text(SCHEMA, encoding="utf-8")
        self.assertNotIn("note:", self.add("plain"))

    def test_no_commit_and_a_branch_that_is_not_there(self) -> None:
        self.repo("empty", {})
        self.assertNotIn("note:", self.add("empty"))
        self.repo("api", {"db/schema.sql": SCHEMA})
        self.assertNotIn("note:", self.add("api", branch="nowhere"))

    def test_the_printed_command_runs_once_the_two_marks_are_filled(self) -> None:
        self.repo("shop api", {"db/schema.sql": SCHEMA})
        with mock.patch("gungye_wiki.domain.shell_words.on_windows", False):  # so that shlex reads it on every system
            line = self.printed(self.add("shop api"))
        filled = line.replace("<schema>", "shop").replace("<mysql or postgres>", "mysql")
        self.assertNotIn("note:", self.ok(add_source.main, *shlex.split(filled)[3:]))
        [source] = [row for row in WikiCodec().read(str(self.kb / "dumps")).table("source") if row["name"] == "shop api"]  # the same row, not a second one
        self.assertEqual(json.loads(source["settings_json"])["ddl"], {"schema": "shop", "dialect": "mysql"})


@needs_parsers
class TestBinding(KbCase):
    def read(self, *args: str) -> str:
        return self.ok(ddl.main, "--kb", str(self.kb), *args)

    def gaps(self, *args: str) -> list[dict]:
        return json.loads(self.ok(map_cli.main, "--kb", str(self.kb), "--gaps", "--fillable", *args))["gaps"]

    def rows(self):  # noqa: ANN201
        return WikiCodec().read(str(self.kb / "dumps"))

    def updated(self) -> list[str]:
        return [e["dst"] for e in self.rows().table("edge") if e["rel"] == "updates"]

    def fill(self, gap: dict, **values: str) -> None:
        row = gap["fill"]["row"]
        attrs = {**json.loads(row["attrs_json"]), **values}
        self.ok(record.main, "node", "--kb", str(self.kb), "--gap", gap["id"],
                "--json", json.dumps({**row, "attrs_json": json.dumps(attrs)}), *sourced.of_gap(self.kb, gap["id"]))

    def one_source(self, sql: str = SCHEMA, settings: str = "") -> None:
        self.repo("api", {"db/schema.sql": sql, **ORDER_CODE})
        self.add("api", "--settings", settings or ddl_settings())
        self.read()

    def test_from_the_note_to_the_table_that_a_function_changes(self) -> None:
        self.repo("api", {"db/schema.sql": SCHEMA, **ORDER_CODE})
        with mock.patch("gungye_wiki.domain.shell_words.on_windows", False):
            line = self.printed(self.add("api"))
        filled = line.replace("<schema>", "shop").replace("<mysql or postgres>", "mysql")
        self.ok(add_source.main, *shlex.split(filled)[3:])
        self.read()
        gap = self.gaps()[0]
        self.assertEqual(gap["places"], [{"server": "api", "schema": "shop"}])
        self.assertNotIn("prefixes", gap)
        self.fill(gap, **gap["places"][0])
        self.assertIn("updates=1 ", self.read())
        self.assertIn("table.api/shop/orders", self.read("--touched-by", "cancelOrder"))

    def test_each_schema_that_holds_the_tables_is_a_place(self) -> None:
        self.one_source(TWO_SCHEMAS)
        self.assertEqual(self.gaps()[0]["places"],
                         [{"server": "api", "schema": "archive"}, {"server": "api", "schema": "shop"}])

    def test_a_place_names_the_source_and_not_the_group(self) -> None:
        self.repo("tables", {"db/schema.sql": SCHEMA})
        self.repo("older", {"db/schema.sql": SCHEMA.replace("orders", "invoices")})
        # The default connection uses the shared group directly. An explicit driver still needs a binding.
        self.repo("writer", {**ORDER_CODE, "src/other.ts": 'import { Pool } from "pg"; export const other = new Pool();\n'})
        self.add("tables", "--settings", ddl_settings(group="main"))
        self.add("older", "--settings", ddl_settings(group="main"))
        self.add("writer", "--settings", ddl_settings(group="main"))
        self.read()
        gap = self.gaps()[0]
        # "older" and "tables" define the same database: the first by name stands for it.
        self.assertEqual(gap["places"], [{"server": "older", "schema": "shop"}], gap)
        self.fill(gap, **gap["places"][0])
        self.assertIn("updates=1 ", self.read())
        self.assertEqual(self.updated(), ["table.main/shop/orders"])
        # A schema whose group no source defines stays a candidate only.
        self.assertEqual(gap["candidates"], [{"id": "schema.main/shop"}])
        self.assertEqual(offered_places(self.rows(), {}, gap["candidates"]), [])

    def test_the_row_to_fill_asks_for_the_server_and_the_schema(self) -> None:
        self.one_source()
        row = self.gaps()[0]["fill"]["row"]
        self.assertEqual(json.loads(row["attrs_json"]), {"client": "api", "base": "db:default", "server": "", "schema": ""})

    def test_of_two_schemas_the_binding_names_one(self) -> None:
        self.one_source(TWO_SCHEMAS)
        self.fill(self.gaps()[0], server="api", schema="archive")
        self.assertIn("updates=1 ", self.read())
        self.assertEqual(self.updated(), ["table.api/archive/orders"])

    def test_a_schema_that_nothing_defines_links_nothing_and_is_a_gap(self) -> None:
        self.one_source(TWO_SCHEMAS)
        self.fill(self.gaps()[0], server="api", schema="nowhere")
        self.assertIn("updates=0 ", self.read())
        self.assertEqual(self.updated(), [])
        self.assertIn("[no-table] writes orders", self.read("--touched-by", "cancelOrder"))

    def test_the_row_for_an_address_keeps_the_prefix(self) -> None:
        self.repo("api", {"src/client.ts": "export function list() {\n  return fetch(`${API_URL}/orders`);\n}\n"})
        self.add("api")
        self.ok(map_cli.main, "--kb", str(self.kb))
        gap = self.gaps("--reason", "base-unbound")[0]
        self.assertEqual(json.loads(gap["fill"]["row"]["attrs_json"]),
                         {"client": "api", "base": "API_URL", "server": "", "prefix": ""})
        self.assertIn("prefixes", gap)
        self.assertNotIn("places", gap)


if __name__ == "__main__":
    unittest.main()
