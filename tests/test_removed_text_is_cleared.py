"""A text that was taken out of an original leaves the copies on this computer with the next ingest or build."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.cache.sqlite_cache import SqliteSourceCache
from gungye_wiki.adapters.vcs.git_env import git_env
from scripts import add_source, answer, build, delete, fetch, ingest, init, sync, update
from tests.living_codec import passages_here
from tests.test_peers import run

WORD = "zirkonquark"
WITH, WITHOUT = f"The door word is {WORD}.", "The door word was taken out."
META = {"source": "elsewhere", "kind": "doc", "anchor_json": "{}"}


class TestRemovedTextIsCleared(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.cache = self.tmp / "cache"
        patch = mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.cache)})
        patch.start()
        self.addCleanup(patch.stop)
        self.kb, self.notes = self.tmp / "kb", self.tmp / "notes"
        self.notes.mkdir()
        (self.notes / "b.md").write_text("# Refund\n\nA refund takes three days.\n", encoding="utf-8")
        self.write(WITH)
        self.ok(init, "--pack", "packs/policy-docs", "--name", "try", "--visibility", "private")
        self.ok(add_source, "notes", "../notes", "--kind", "doc")
        self.fill()

    def fill(self) -> None:
        self.ok(ingest)
        self.ok(build)
        self.ok(answer, "door word")
        self.excerpt()

    def write(self, text: str) -> None:
        (self.notes / "a.md").write_text(f"# Access\n\n{text}\n", encoding="utf-8")

    def ok(self, script: object, *args: str) -> str:
        code, said = run(script, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        return said

    def excerpt(self) -> None:
        kept, why = SqliteSourceCache(self.cache).put("k", "a.md", f"{WITH}\n" * 50, META)
        self.assertTrue(kept, why)

    def holding(self, *roots: Path) -> list[str]:
        """Every file below `roots` with the word in it, whatever kind of file it is."""
        return sorted(
            f.relative_to(self.tmp).as_posix() for root in roots or (self.cache, self.kb)
            for f in root.rglob("*") if f.is_file() and WORD.encode() in f.read_bytes())

    def views(self) -> list[str]:
        return sorted(str(f) for f in (self.cache / "views").rglob("*") if f.is_file())

    def as_an_older_version_left_it(self) -> None:
        shutil.rmtree(self.cache / "cleared", ignore_errors=True)

    def test_a_part_that_was_read_before_does_not_bring_the_word_back(self) -> None:
        begun = json.loads(self.ok(answer, "door word", "--in-parts", "--format", "json"))["reading"]["id"]
        self.assertIn(WORD, self.ok(answer, "door word", "--in-parts", "--of", begun, "--part", "1"))
        self.write(WITHOUT)
        self.ok(ingest)
        self.ok(build)
        for more in (("--part", "1"), ("--read", "1: abc+")):
            code, said = run(answer, "door word", "--in-parts", "--of", begun, *more, "--kb", str(self.kb))
            self.assertEqual(code, 1, said)
            self.assertIn("begin again with --in-parts", said)
            self.assertNotIn(WORD, said)
        self.assertEqual(self.holding(self.cache), [])

    def test_the_word_is_there_before(self) -> None:
        where = " ".join(self.holding())
        for place in ("cache/views/", "cache/cache-2.db", "kb/kb.db", "/rows-2.db"):
            self.assertIn(place, where)

    def test_ingest_and_build_leave_it_nowhere(self) -> None:
        self.write(WITHOUT)
        said = self.ok(ingest)
        self.assertEqual(self.holding(self.cache), [])
        self.assertIn("must be changed", said)
        self.assertIn("git", said)
        self.assertIn("run build.py", said)
        self.ok(build)
        self.assertEqual(self.holding(), [])

    def test_ingest_speaks_of_git_when_nothing_was_kept_on_this_computer(self) -> None:
        shutil.rmtree(self.cache)
        self.write(WITHOUT)
        self.assertIn("must be changed", self.ok(ingest))

    def test_build_alone_clears_after_rows_that_came_another_way(self) -> None:
        self.write(WITHOUT)
        self.ok(ingest)
        self.excerpt()
        self.as_an_older_version_left_it()
        self.ok(build)
        self.assertEqual(self.holding(), [])

    def test_a_line_that_was_only_added_brings_no_word_on_passwords(self) -> None:
        with (self.notes / "b.md").open("a", encoding="utf-8") as page:
            page.write("\n# Visit\n\nA visit takes an hour.\n")
        self.assertNotIn("password", self.ok(update))

    def test_an_answer_shows_the_old_line_of_a_commit_and_keeps_it_nowhere(self) -> None:
        """A row still cites the commit with the word. The second answer comes from the kept one and says the same."""
        web, kb = self.tmp / "web", self.tmp / "code-kb"
        web.mkdir()

        def commit(word: str) -> None:
            (web / "gate.py").write_text(f"def open_gate():\n    word = '{word}'\n    return word\n", encoding="utf-8")
            for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "x"]):
                subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=web, check=True, env=git_env())

        self.kb = kb
        commit(WORD)
        self.ok(init, "--pack", "packs/code-repo", "--name", "code", "--visibility", "private")
        self.ok(add_source, "web", "../web", "--kind", "code", "--branch", "main")
        self.ok(update, "--no-map")
        self.ok(answer, "open_gate")
        self.assertTrue(self.holding(self.cache))
        commit("taken out")
        for script in (fetch, ingest, build):
            self.ok(script)
        shutil.rmtree(self.cache)
        for turn in ("first", "from the kept one"):
            with self.subTest(turn=turn):
                self.assertIn(WORD, self.ok(answer, "open_gate"))
                self.assertEqual(self.holding(self.cache), [])
                self.assertTrue(self.views())

    def test_update_clears_it(self) -> None:
        self.write(WITHOUT)
        self.assertIn("must be changed", self.ok(update))
        self.assertEqual(self.holding(), [])

    def test_an_update_whose_build_fails_keeps_nothing_that_waits_for_the_build(self) -> None:
        self.write(WITHOUT)
        with mock.patch.object(update, "build_kb", return_value=mock.Mock(ok=False, warning=None, errors=["broken"])):
            code, said = run(update, "--kb", str(self.kb))
        self.assertNotEqual(code, 0, said)
        self.assertEqual(self.holding(self.cache), [])

    def test_sync_clears_it(self) -> None:
        self.write(WITHOUT)
        self.ok(ingest)
        self.excerpt()
        self.as_an_older_version_left_it()
        self.ok(sync, "once")
        self.assertEqual(self.holding(), [])

    def test_what_an_older_version_dropped_without_overwriting_goes_with_the_first_build(self) -> None:
        self.as_an_older_version_left_it()
        raw = sqlite3.connect(self.cache / "cache-2.db")
        raw.execute("PRAGMA secure_delete=OFF")
        raw.execute("DELETE FROM cache_entry")
        raw.commit()
        raw.close()
        self.assertIn("cache/cache-2.db", self.holding(self.cache))
        self.ok(build)
        # The word is still in the rows, so it is in the living database, as it is in the database of the KB: and nowhere else.
        self.assertEqual({Path(f).name for f in self.holding(self.cache)}, {"rows-2.db"})

    def test_nothing_changed_keeps_the_answers(self) -> None:
        self.ok(update)  # the first one reads every source as new
        self.fill()
        before = self.views()
        self.assertTrue(before)
        for script in (ingest, build, update):
            with self.subTest(script=script.__name__):
                self.assertNotIn("must be changed", self.ok(script))
                self.assertEqual(self.views(), before)
                self.assertIn("cache/cache-2.db", self.holding(self.cache))

    def test_a_folder_that_is_away_is_no_removal(self) -> None:
        before = self.views()
        self.notes.rename(self.tmp / "elsewhere")
        for script in (ingest, build, update):
            with self.subTest(script=script.__name__):
                _, said = run(script, "--kb", str(self.kb))
                self.assertNotIn("must be changed", said)
                self.assertEqual(self.views(), before)
                self.assertIn(WORD, passages_here(self.kb))

    def test_dropping_an_excerpt_overwrites_it(self) -> None:
        for way in ("purge", "prune", "replaced", "trimmed"):
            with self.subTest(way=way):
                self.excerpt()
                kept = SqliteSourceCache(self.cache)
                if way == "purge":
                    kept.purge()
                elif way == "prune":
                    kept.prune(lambda *_: False)
                elif way == "replaced":
                    kept.put("k", "a.md", "short", META)
                else:
                    SqliteSourceCache(self.cache, cap_bytes=1)
                self.assertNotIn("cache/cache-2.db", self.holding(self.cache))

    def test_a_cache_that_cannot_be_cleared_is_named_and_tried_again(self) -> None:
        self.write(WITHOUT)
        with mock.patch.object(SqliteSourceCache, "purge", side_effect=sqlite3.OperationalError("database is locked")):
            self.assertIn("may still be in", self.ok(ingest))
        self.assertEqual(self.holding(self.cache), ["cache/cache-2.db"])
        self.ok(build)
        self.assertEqual(self.holding(), [])

    def test_a_reviewed_passage_that_stays_is_named(self) -> None:
        self.write(WITHOUT)
        with mock.patch("gungye_wiki.application.ingest_uc._reviewed_chunk_ids", lambda rows: {c["chunk_id"] for c in rows.table("chunk")}):
            said = self.ok(ingest)
        self.assertIn("1 reviewed passage(s) are in no original any more and stay in this knowledge base", said)
        self.assertEqual({Path(f).name for f in self.holding(self.cache)}, {"rows-2.db"})  # the one place that has its text
        self.assertIn(WORD, passages_here(self.kb))

    def test_delete_uses_the_same_step(self) -> None:
        self.assertIs(delete.clear_copies, build.tell_cleared.__globals__["clear_copies"])


if __name__ == "__main__":
    unittest.main()
