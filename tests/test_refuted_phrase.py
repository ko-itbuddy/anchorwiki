"""Refuted words never widen search through concept phrases or keys."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import tests  # noqa: F401
from kagkit.adapters.pack_toml import TomlPackLoader
from kagkit.adapters.store.rows import Writing
from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.adapters.store.sync import apply, compare
from kagkit.domain.alignment import expand, names_of_concepts, squeeze
from kagkit.domain.model import Rows
from kagkit.domain.stored_tables import numbers_for


def reviewed(word: str, passed: bool = False) -> Rows:
    key = "red_fox"
    review = dict(row_key=f"term:{word}|{key}", row_sha256="0" * 64, reason="review",
                  reviewer_checklist_version="1", reviewed_at="2026-01-01T00:00:00Z")
    return Rows({
        "concept": [dict(key=key, phrase="Forest Animal", confidence="heuristic")],
        "term": [dict(term=name, concept=key, evidence="x", origin="agent", confidence="heuristic")
                 for name in (word, "vulpes")],
        "review": [dict(review, round=2, verdict="refuted")] + ([dict(review, round=10, verdict="pass")] if passed else []),
    })


class RefutedPhrase(unittest.TestCase):
    def test_incremental_review_updates_lookup_and_expansion(self) -> None:
        pack = TomlPackLoader().load(str(Path(__file__).resolve().parents[1] / "packs" / "code-repo"))
        word = "forest animal"
        initial = reviewed(word)
        initial.set_table("review", [])
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "index.db")
            SqliteStore(path).rebuild(initial, pack, "initial")
            self.assertTrue(SqliteStore(path).concepts_in(word).table("concept"))
            for passed in (False, True):
                rows = reviewed(word, passed)
                with closing(sqlite3.connect(path, isolation_level=None)) as conn:
                    db = Writing(conn)
                    with db.atomic():
                        change = compare(conn, rows, numbers_for(rows, {}), None)
                        self.assertEqual(len(change), 1)
                        apply(db, pack, change)
                store = SqliteStore(path)
                self.assertEqual(bool(store.concepts_in(word).table("concept")), passed)
                via_alias = store.concepts_in("vulpes")
                self.assertTrue(via_alias.table("concept"))
                self.assertEqual(bool(expand(word, via_alias).named), passed)

    def test_block_every_spelling(self) -> None:
        for word in ("forest animal", "red fox", "cub", "forest-animal"):
            with self.subTest(word=word):
                rows = reviewed(word)
                self.assertNotIn((squeeze(word), "red_fox"), names_of_concepts(rows))
                self.assertFalse(expand(word, rows).named)
                self.assertNotIn("vulpes", expand(word, rows).added)

    def test_later_pass_restores_name(self) -> None:
        rows = reviewed("forest animal", passed=True)
        self.assertIn(("forestanimal", "red_fox"), names_of_concepts(rows))
        self.assertIn("vulpes", expand("Forest Animal", rows).added)

    def test_literal_key_also_blocks_its_spaced_form(self) -> None:
        rows = reviewed("red_fox")
        self.assertNotIn(("redfox", "red_fox"), names_of_concepts(rows))
        self.assertFalse(expand("red fox", rows).named)
