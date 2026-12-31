"""A name of a thousand parts ends in no error, and a long word that is nowhere reads the paths of the passages once."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import tests  # noqa: E402, F401 - settings of its own
import test_filtered_passages  # noqa: E402
import test_search_filters as filters_of  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.domain.filters import Where  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.names import exact_names  # noqa: E402


class LongNamesTest(unittest.TestCase):
    ask = test_filtered_passages.MixedTest.ask

    def setUp(self) -> None:
        test_filtered_passages.MixedTest.setUp(self)

    def test_a_name_of_thousands_of_parts(self) -> None:
        for sign in ("_", "-", "."):
            for parts in (21, 1200):
                with self.subTest(sign=sign, parts=parts):
                    done = self.ask(Where(), text=f"gizmo {sign.join(f'part{n}' for n in range(parts))}")
                    self.assertTrue(done.ok, done.errors)

    def test_the_whole_of_a_long_name_is_compared(self) -> None:
        there, other = ("_".join([*(f"p{n}" for n in range(30)), end]) for end in ("right", "wrong"))
        store = SqliteStore(str(Path(self.enterContext(tempfile.TemporaryDirectory())) / "i.sqlite"))
        rows = Rows({"source": [{"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"}], "chunk": [
            {"chunk_id": "text", "source": "docs", "locator_json": json.dumps({"doc_id": "a.md", "section": "a"}), "anchor_json": "{}", "parent_id": None, "text": f"see {there} there"},
            {"chunk_id": "path", "source": "docs", "locator_json": json.dumps({"doc_id": f"{there}.md", "section": "a"}), "anchor_json": "{}", "parent_id": None, "text": "see there"}]})
        store.rebuild(rows, filters_of.WORK, "x", discard=True)
        found = store.holding([([name.parts], name.in_text) for typed in (there, other) for name in exact_names(typed)])
        self.assertEqual([set(one) for one in found], [{"text", "path"}, set()])

    def test_no_list_of_all_paths_is_read_and_no_lookup_is_repeated(self) -> None:
        said: list[str] = []
        real = SqliteStore._read

        @contextmanager
        def told(store: SqliteStore):
            with real(store) as conn:
                conn.set_trace_callback(said.append)
                try:
                    yield conn
                finally:
                    conn.set_trace_callback(None)

        with mock.patch.object(SqliteStore, "_read", told):
            self.ask(Where(), text="gizmo AB-12 가나다라마바사아자차 카타파하거너더러머버 뭐야?")
        reads = [s for s in said if '"chunk_fts_key"' in s and " MATCH " not in s and " IN (" not in s]
        self.assertEqual(reads, [])
        self.assertEqual([s for s in said if '"chunk_fts_key"' in s and "json_each('[]')" in s], [])  # nothing is asked for an empty list
        letters = [s for s in said if 'FROM "document_letters"' in s]
        self.assertTrue(letters)
        self.assertEqual(len(letters), len(set(letters)))
        self.assertTrue(all('WHERE ("t1"."letters" IN (' in s for s in letters), letters[:3])  # through its key
        self.assertEqual([s for s in said if '"path" FROM "document"' in s], [])  # no document has all the letters of a name, so no path is read
        asked = len(said)
        with mock.patch.object(SqliteStore, "_read", told):
            self.ask(Where(), text="gizmo other.md")
        paths = [s for s in said[asked:] if '"path" FROM "document"' in s]
        self.assertTrue(paths)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertTrue(all('WHERE ("t1"."no" IN (' in s for s in paths), paths[:3])  # only those that the letters lead to
        del said[asked:]
        searched = [s for s in said if s.startswith('SELECT "t1"."docid"') and " MATCH " in s]
        self.assertTrue(searched)
        self.assertLessEqual(len(searched), 6)  # three names in two indexes


if __name__ == "__main__":
    unittest.main()
