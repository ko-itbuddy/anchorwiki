"""The pictures of the tables in the documentation are those of the program."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.domain.model import SIDE_SPECS, TABLE_SPECS
from tests import draw_tables

ROOT = Path(__file__).resolve().parents[1]


class TestDrawTables(unittest.TestCase):
    def test_every_page_shows_the_tables_of_today(self) -> None:
        for name, drawn in draw_tables.pages().items():
            with self.subTest(name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertEqual(draw_tables.written_anew(text, drawn), text, "run: uv run python tests/draw_tables.py")

    def test_each_table_and_column_is_drawn(self) -> None:
        full = draw_tables.draw_full()
        for table, (columns, key) in {**TABLE_SPECS, **SIDE_SPECS}.items():
            boxes = re.findall(rf"^  {table} \{{\n(.*?)^  \}}", full, re.MULTILINE | re.DOTALL)
            drawn = [line.split()[1:3] for line in max(boxes, key=len).splitlines()]
            self.assertEqual([name for name, _ in drawn], list(columns), table)
            self.assertEqual({name for name, mark in drawn if mark.startswith("PK")}, set(key), table)

    def test_a_reference_by_row_key_is_no_foreign_key(self) -> None:
        lines = [line for line in draw_tables.draw_full().splitlines() if "o{" in line]
        self.assertIn("  source ||--o{ evidence : source", lines)
        self.assertIn("  node ||--o{ edge : dst", lines)
        self.assertEqual({line.split()[2] for line in lines if draw_tables.ANY_ROW in line}, set(draw_tables.POINTS_AT))
        self.assertTrue(all("||..o{" in line for line in lines if draw_tables.ANY_ROW in line))

    def test_a_new_column_needs_words_and_a_new_picture(self) -> None:
        columns, key = SIDE_SPECS["note"]
        with mock.patch.dict(draw_tables.SPECS, {"note": ((*columns, "colour"), key)}):
            with self.assertRaisesRegex(ValueError, r"note\.colour"):
                draw_tables.draw_full()
        with mock.patch.dict(draw_tables.SPECS, {"tomorrow": (("id",), ("id",))}):
            with self.assertRaisesRegex(ValueError, "tomorrow"):
                draw_tables.draw_full()

    def test_words_end_no_quotes(self) -> None:
        said = [word for words in (*draw_tables.WORDS.values(), *draw_tables.SMALL_WORDS.values()) for word in words.values()]
        self.assertFalse([word for word in said if '"' in word or "\n" in word or not word])


if __name__ == "__main__":
    unittest.main()
