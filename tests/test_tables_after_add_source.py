"""From `add_source.py` to the tables of a repository: the note on definition files and the binding of the connection."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.application.definition_files_uc import definition_files  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
