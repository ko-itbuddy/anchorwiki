"""A stored text that is not UTF-8 is named by its table and the key of its row. The text is in no error."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import traceback
import unittest
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache  # noqa: E402
from gungye_wiki.adapters.log_rows import LogRows  # noqa: E402
from gungye_wiki.adapters.store.findings_store import FindingsStore  # noqa: E402
from gungye_wiki.adapters.store.opened import Opened  # noqa: E402

_BAD = "CAST(x'494e56454e544544ff' AS TEXT)"  # "INVENTED" and one byte that no UTF-8 text holds


def _run(path: Path, *statements: str) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        for statement in statements:
            conn.execute(statement)
        conn.commit()


class TestStoredText(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def told(self, read: Callable[[], object], where: str) -> None:
        with self.assertRaises(sqlite3.OperationalError) as caught:
            read()
        self.assertEqual(str(caught.exception), f"a stored text is not UTF-8: table {where}")
        self.assertNotIn("INVENTED", "".join(traceback.format_exception(caught.exception)))

    def test_the_cache_of_excerpts(self) -> None:
        cache = SqliteSourceCache(cache_dir=self.tmp)
        cache.put("k", "a.py", "x", {})
        _run(cache.db_path, f"UPDATE cache_entry SET text = {_BAD}")
        self.told(lambda: cache.get("k", "a.py"), "cache_entry, key='k'")
        _run(cache.db_path, f"UPDATE cache_entry SET text = 'x', source = {_BAD}")
        self.told(lambda: cache.prune(lambda *_: True), "cache_entry, key='k'")

    def test_the_rows_of_a_wiki(self) -> None:
        path = self.tmp / "rows-2.db"
        _run(path, "CREATE TABLE node (uid INTEGER PRIMARY KEY, id TEXT, type TEXT, confidence TEXT, attrs_json TEXT)",
             f"INSERT INTO node VALUES (7, 'n1', 'done', 'heuristic', {_BAD})")

        def by_the_store() -> None:
            with Opened(str(path))._read() as conn:
                conn.execute("SELECT attrs_json FROM node").fetchall()

        self.told(by_the_store, "node, uid=7, id='n1'")
        self.told(lambda: LogRows(path).nodes(["n1"]), "node, uid=7, id='n1'")

    def test_what_a_check_has_found(self) -> None:
        store = FindingsStore(str(self.tmp / "findings.db"))
        store.write_findings([("noticed", "row1", "2026-12-27T00:00:00Z")])
        _run(store.path, f"UPDATE finding_noticed SET noticed_at = {_BAD}")
        self.told(lambda: store.findings("noticed"), "finding_noticed, key='row1'")


if __name__ == "__main__":
    unittest.main()
