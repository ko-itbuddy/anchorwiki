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
from kagkit.application.definition_files_uc import definition_files  # noqa: E402
from scripts import add_source, init  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402

SCHEMA = "CREATE TABLE orders (id INT PRIMARY KEY, state VARCHAR(20));\n"
MIGRATION = "<?php\nSchema::create('orders', function ($table) { $table->id(); });\n"
CODE = {"src/a.ts": "export const a = 1;\n"}
NOT_READ = "Their tables are NOT read until the schema is named"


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

    def test_the_command_keeps_the_settings_that_were_given(self) -> None:
        self.repo("api", {"db/schema.sql": SCHEMA})
        out = self.add("api", "--settings", '{"map": {"prefix": "/v1"}}')
        settings = shlex.split(out.strip().splitlines()[-1])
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
        with mock.patch("kagkit.domain.shell_words.on_windows", False):  # so that shlex reads it on every system
            out = self.add("shop api")
        line = out.strip().splitlines()[-1].strip()
        self.assertTrue(line.startswith("uv run scripts/add_source.py "), line)
        filled = line.replace("<schema>", "shop").replace("<mysql or postgres>", "mysql")
        self.assertNotIn("note:", self.ok(add_source.main, *shlex.split(filled)[3:]))
        stored = (self.kb / "dumps" / "source.sql").read_text(encoding="utf-8")
        self.assertIn('"dialect":"mysql"', stored)
        self.assertEqual(stored.count("VALUES ('shop api'"), 1, stored)  # the same row, not a second one


if __name__ == "__main__":
    unittest.main()
