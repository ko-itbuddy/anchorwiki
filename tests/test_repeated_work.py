"""Work that many rows share is done once, and says the same as doing it for each row."""

import unittest
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.chunking import Defined  # noqa: E402
from gungye_wiki.adapters.codec import sqldump
from gungye_wiki.application import view_uc


class RepeatedWork(unittest.TestCase):
    def test_a_line_is_parsed_once_and_nobody_changes_the_row_of_another(self) -> None:
        line = 'INSERT INTO "concept" ("id", "label") VALUES (\'c.once\', \'it\'\'s\');'
        with mock.patch.object(sqldump, "_parse_values_expr", wraps=sqldump._parse_values_expr) as parsed:
            first = sqldump.parse_line(line, "concept")
            first["label"] = "changed by its reader"
            self.assertEqual({"id": "c.once", "label": "it's"}, sqldump.parse_line(line, "concept"))
        self.assertEqual(1, parsed.call_count)
        for _ in range(2):
            with self.assertRaises(ValueError):
                sqldump.parse_line(line, "node")

    def test_a_text_is_written_so_that_it_is_read_back(self) -> None:
        for text in ("", "'", "it's", "a\nb", "\r\n", "'\n'", "주문\u2028x", "a || char(10)"):
            self.assertEqual([text], sqldump._parse_values_expr(sqldump._encode_value(text)))

    def test_of_two_symbols_with_one_name_the_first_is_shown(self) -> None:
        found = [Defined("f", 1, 2, True, 1), Defined("g", 4, 5, True, 4), Defined("f", 7, 8, True, 7)]
        texts = view_uc._symbol_texts(lambda path, text: found, "code", "a.py", "def f():\n    return 1\n\ndef g():\n    pass\n\ndef f():\n    return 2\n")
        self.assertEqual({"f", "g"}, set(texts))
        self.assertIn("return 1", texts["f"])


if __name__ == "__main__":
    unittest.main()
