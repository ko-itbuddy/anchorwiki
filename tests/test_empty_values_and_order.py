"""Tests for broader empty-value detection and definition file ordering."""

from __future__ import annotations

import unittest
from collections.abc import Collection

from gungye_wiki.adapters.route_map.source_tree import skip_reason
from gungye_wiki.application.can_it_be_uc import SqlReading, look_beside
from gungye_wiki.application.db_kb_uc import DdlSetting
from gungye_wiki.domain.db_schema import is_undo_file, order_files
from gungye_wiki.domain.route_map import Unread
from gungye_wiki.domain.table_named import names, open_lines, runs
from gungye_wiki.ports.route_map import SourceFiles
from tests.test_table_access import needs_parsers


class _Files:
    def __init__(self, repos: dict[str, dict[str, str]]) -> None:
        self.repos = repos

    def load(self, repo: str, root: str, readers: tuple[object, ...]) -> SourceFiles:
        found = SourceFiles()
        for path, text in self.repos[repo].items():
            language, reason = skip_reason(path, readers)  # type: ignore[arg-type]
            if reason:
                found.unread.append(Unread(repo, path, reason))
            else:
                found.files[path], found.languages[path] = text, language
        return found

    def naming(self, repo: str, words: Collection[str]) -> dict[str, str]:
        return {
            path: text
            for path, text in self.repos[repo].items()
            if runs(path) and any(word.lower() in text.lower() for word in words)
        }


def _look(table: str, schema: str, more: dict[str, str]) -> object:
    from gungye_wiki.adapters.ddl.by_file import DefinitionReader
    from gungye_wiki.adapters.table_access.texts_in_code import texts_in

    repos: dict[str, dict[str, str]] = {"shop": {"db/V1.sql": schema, **more}}
    settings = {"shop": DdlSetting("shop", "main", ("db",), "postgres")}
    return look_beside(
        table,
        "name",
        "varchar(40)",
        _Files(repos),
        settings,
        SqlReading(lambda pinned: _Files(repos), DefinitionReader, texts_in),
        {},
    )


class DefinitionOrderTest(unittest.TestCase):
    def test_undo_folders_are_detected(self) -> None:
        for path in (
            "db/revert/001_score.sql",
            "db/rollback/002_score.sql",
            "undo/003_score.sql",
            "migrations/down/004_score.sql",
            "db\\revert\\005_score.sql",
        ):
            self.assertTrue(is_undo_file(path), path)
        for path in ("down.sql", "db/up/001_score.sql", "db/V2__score.sql", "db/undo_note.sql"):
            self.assertFalse(is_undo_file(path), path)

    def test_versioned_files_order_by_version_across_folders(self) -> None:
        paths = ["a/V1__init.sql", "a/V3__alter.sql", "b/V2__middle.sql", "c/R__view.sql"]
        ordered, _ = order_files(paths)
        self.assertEqual(
            ordered,
            ["a/V1__init.sql", "b/V2__middle.sql", "a/V3__alter.sql", "c/R__view.sql"],
        )


class TableNamedTest(unittest.TestCase):
    def test_prefixed_and_hole_assembled_names_match(self) -> None:
        self.assertTrue(names("score", "UPDATE wp_score SET name = NULL"))
        self.assertTrue(names("score", "UPDATE anc_hole_0score SET name = NULL"))
        self.assertTrue(names("score", "UPDATE anc_hole_0_score SET name = NULL"))
        self.assertFalse(names("score", "SELECT * FROM score_log"))

    def test_urls_and_commands_are_not_skipped(self) -> None:
        from gungye_wiki.domain.table_named import CodeText

        self.assertEqual(
            open_lines("", [CodeText("https://db.example/rest/v1/score", (1, 1))], {"score"}, ()),
            [1],
        )
        self.assertEqual(
            open_lines("", [CodeText("/rest/v1/score", (2, 2))], {"score"}, ()),
            [2],
        )
        self.assertEqual(
            open_lines("", [CodeText("curl -X PATCH https://db.example/score", (3, 3))], {"score"}, ()),
            [3],
        )
        self.assertEqual(
            open_lines("", [CodeText("/api/score", (4, 4))], {"score"}, ()),
            [],
        )


@needs_parsers
class LookBesideGapsTest(unittest.TestCase):
    def test_implicit_orm_model_without_db_table(self) -> None:
        schema = "CREATE TABLE shop_score (id BIGINT NOT NULL, name VARCHAR(40));\n"
        found = _look(
            "shop_score",
            schema,
            {
                "shop/models.py": "class Score(models.Model):\n    name = models.CharField(max_length=40)\n",
                "shop/migrations/0002.py": 'ops = [\n    migrations.AlterField("score", "name", field)\n]\n',
            },
        )
        self.assertIn("shop:shop/migrations/0002.py:2", found.unread)  # type: ignore[attr-defined]

    def test_dbt_model_file_matching_table_is_flagged(self) -> None:
        schema = "CREATE TABLE score (id BIGINT NOT NULL, name VARCHAR(40));\n"
        found = _look("score", schema, {"models/score.sql": "SELECT id, name FROM raw_orders\n"})
        self.assertIn("shop:models/score.sql:1", found.others)  # type: ignore[attr-defined]

    def test_renamed_table_former_name_is_flagged(self) -> None:
        schema = (
            "CREATE TABLE old_score (id BIGINT NOT NULL, name VARCHAR(40));\n"
            "ALTER TABLE old_score RENAME TO score;\n"
        )
        found = _look("score", schema, {"legacy.py": 'db.execute("UPDATE old_score SET name = NULL")\n'})
        self.assertIn("shop:legacy.py:1", found.unread)  # type: ignore[attr-defined]

    def test_d1_and_libsql_mark_sqlite(self) -> None:
        schema = "CREATE TABLE score (id BIGINT NOT NULL, name VARCHAR(40));\n"
        for more in (
            {"wrangler.toml": '[[d1_databases]]\nbinding = "DB"\n'},
            {"db.ts": 'import { createClient } from "@libsql/client";\n'},
            {"db.ts": 'const url = "libsql://example.turso.io";\n'},
        ):
            with self.subTest(more):
                self.assertTrue(_look("score", schema, more).sqlite)  # type: ignore[attr-defined]


if __name__ == "__main__":
    unittest.main()
