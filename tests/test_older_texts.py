"""The first build of a new version keeps the texts of passages that an older database of this computer holds."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, _says_no_more  # noqa: E402
from gungye_wiki.application.texts_uc import take_older_texts  # noqa: E402
from gungye_wiki.domain.checks import LACKS_TEXTS, STORE_LACKS_TEXTS, store_fresh  # noqa: E402
from gungye_wiki.domain.derived import compute_fingerprint  # noqa: E402
from gungye_wiki.domain.model import TABLE_ORDER, every_column  # noqa: E402
from gungye_wiki.domain.personal_data import Settings  # noqa: E402

SAID = "A coupon can be used once per order."


def passage(key: str, text: str | None = None, of: str = SAID, file: str = "a.md") -> dict[str, Any]:
    return {"chunk_id": key, "source": "mydocs", "text": text, "locator_json": json.dumps({"doc_id": file}),
            "anchor_json": json.dumps({"sha256": hashlib.sha256(of.encode("utf-8")).hexdigest()})}


class Kept:
    def __init__(self) -> None:
        self.texts: dict[str, str] = {}

    def keep_texts(self, dump_dir: str, texts: Any, tried: Any = ()) -> int:
        self.texts.update(texts)
        return len(texts)


class Held:
    def __init__(self, held: dict[str, list[str]]) -> None:
        self.held = held

    def older_texts(self, ids: Any, is_right: Any) -> dict[str, str]:
        return {key: right[0] for key, texts in self.held.items() if key in ids and (right := [t for t in texts if is_right(key, t)])}


class TakeOlderTextsTest(unittest.TestCase):
    def take(self, rows: list[dict[str, Any]], held: dict[str, list[str]], personal: Settings = Settings()) -> dict[str, str]:
        kept = Kept()
        self.count = take_older_texts(cast(Any, kept), cast(Any, Held(held)), "dumps", rows, personal)
        return kept.texts

    def test_a_text_with_the_hash_of_the_row_is_kept(self) -> None:
        self.assertEqual(self.take([passage("p")], {"p": ["another one", SAID]}), {"p": SAID})
        self.assertEqual(self.count, 1)

    def test_a_text_with_another_hash_is_not(self) -> None:
        self.assertEqual(self.take([passage("p")], {"p": [SAID.replace("once", "twice")]}), {})
        self.assertEqual(self.count, 0)

    def test_a_text_without_a_row_is_not_asked_for(self) -> None:
        self.assertEqual(self.take([passage("p")], {"q": [SAID]}), {})

    def test_a_passage_that_has_its_text_is_left_alone(self) -> None:
        self.assertEqual(self.take([passage("p", text=SAID)], {"p": [SAID]}), {})

    def test_a_file_that_is_closed_by_its_name_stays_without(self) -> None:
        self.assertEqual(self.take([passage("p", file=".env")], {"p": [SAID]}), {})

    def test_personal_data_keeps_out_the_whole_document_unless_kb_toml_allows_it(self) -> None:
        number = "The clerk answers at EMP-4471."
        rows = [passage("p"), passage("q", of=number), passage("r", file="b.md")]
        held = {"p": [SAID], "q": [number], "r": [SAID]}
        own = (("staff_number", r"EMP-\d{4}"),)
        self.assertEqual(self.take(rows, held, Settings(patterns=own)), {"r": SAID})
        allowed = Settings(patterns=own, allowed=frozenset({("mydocs", "a.md")}))
        self.assertEqual(self.take(rows, held, allowed), {"p": SAID, "q": number, "r": SAID})


class DatabaseTest(unittest.TestCase):
    def made(self, folder: str, name: str, key: str, text: str) -> None:
        with closing(sqlite3.connect(Path(folder) / name)) as conn:
            conn.execute("CREATE TABLE chunk (chunk_id TEXT PRIMARY KEY, text TEXT)")
            conn.execute("INSERT INTO chunk VALUES (?, ?), ('other', 'not asked for'), ('empty', NULL)", (key, text))
            conn.commit()

    def test_the_database_and_the_copies_beside_it_are_read(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.made(folder, "kb.db", "a", SAID)
            self.made(folder, "kb.db-legacy-1", "b", SAID)
            (Path(folder) / "kb.db-legacy-2").write_bytes(b"no database")
            found = SqliteStore(str(Path(folder) / "kb.db")).older_texts({"a", "b", "empty"}, lambda key, text: True)
        self.assertEqual(found, {"a": SAID, "b": SAID})

    def test_a_further_database_is_asked_only_for_what_is_left(self) -> None:
        asked: list[str] = []
        with tempfile.TemporaryDirectory() as folder:
            self.made(folder, "kb.db", "a", "first")
            self.made(folder, "kb.db-legacy-1", "a", "second")
            found = SqliteStore(str(Path(folder) / "kb.db")).older_texts({"a"}, lambda key, text: not asked.append(text))
        self.assertEqual((found, asked), ({"a": "first"}, ["first"]))

    def test_a_folder_without_a_database_gives_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(SqliteStore(str(Path(folder) / "kb.db")).older_texts({"a"}, lambda key, text: True), {})


class NotYetTest(unittest.TestCase):
    def test_a_database_that_only_lacks_texts_says_what_to_run(self) -> None:
        pack = cast(Any, SimpleNamespace(raw_fingerprint="pack"))
        built = compute_fingerprint("pack", "files")
        said = store_fresh(pack, "files", built + LACKS_TEXTS, "")
        self.assertEqual((said.ok, said.empty, said.detail), (False, True, STORE_LACKS_TEXTS))
        stale = store_fresh(pack, "other files", built + LACKS_TEXTS, "")
        self.assertEqual((stale.ok, stale.empty), (False, False))
        self.assertIn("scripts/build.py", stale.detail)


class NoCopyTest(unittest.TestCase):
    """A database of 0.8.3 is set aside only where it says more than the files and the new database."""

    def made(self, path: Path, text: str | None) -> str:
        """A database with the tables and columns of the rows, one passage in it. Returns its hash as 0.8.3 counted it."""
        with closing(sqlite3.connect(path)) as conn:
            for table in TABLE_ORDER:
                conn.execute(f"CREATE TABLE {table} ({', '.join(every_column(table))})")
            conn.execute("INSERT INTO chunk (chunk_id, text) VALUES ('p', ?)", (text,))
            conn.commit()
            rows = {table: sorted(conn.execute(f"SELECT {', '.join(every_column(table))} FROM {table}"), key=repr) for table in TABLE_ORDER}
        return hashlib.sha256(repr(rows).encode("utf-8", "backslashreplace")).hexdigest()

    def test_unchanged_and_taken_over_needs_no_copy(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            old, built = Path(folder) / "old.db", Path(folder) / "built.db"
            stored = self.made(old, SAID)
            self.made(built, SAID)
            with closing(sqlite3.connect(old)) as conn:
                self.assertTrue(_says_no_more(conn, built, stored))
                self.assertFalse(_says_no_more(conn, built, "another hash"))  # something was written into it since its build

    def test_a_text_that_was_not_taken_over_needs_the_copy(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            old, built = Path(folder) / "old.db", Path(folder) / "built.db"
            stored = self.made(old, SAID)
            self.made(built, None)
            with closing(sqlite3.connect(old)) as conn:
                self.assertFalse(_says_no_more(conn, built, stored))


if __name__ == "__main__":
    unittest.main()
