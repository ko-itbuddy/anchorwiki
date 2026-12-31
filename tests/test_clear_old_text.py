"""clear_old_text.py takes out what a source does not hold any more, reads every place again, and says where something is left."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.cache._paths import remove_inside
from gungye_wiki.adapters.ai_session import NAMES
from gungye_wiki.adapters.cache.left_text import files_with, older_copies, remove_older_copies
from gungye_wiki.domain.old_text import IN_ALL, words_of
from scripts import add_source, answer, build, cache, clear_old_text, delete, ingest, init, record, update
from tests import sourced
from tests.test_confirmed_by import Typed
from tests.test_peers import run

_TAG = "".join(chr(ord("a") + int(d)) for d in str(os.getpid()))  # parallel split workers share the system temp folder
WORD, HANGUL = f"brindlewick{_TAG}", f"문의 비밀 낱말은 브린들윅{_TAG} 입니다"
WITH, WITHOUT = f"The door word is {WORD}. {HANGUL}.", "The door word was taken out."


class ClearOldText(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.cache = self.tmp / "cache"
        self.work_tmp = self.tmp / "tmp"
        self.work_tmp.mkdir()
        patch = mock.patch.dict(os.environ, {
            "GUNGYE_WIKI_CACHE_DIR": str(self.cache),
            "TMPDIR": str(self.work_tmp),
            "TEMP": str(self.work_tmp),
            "TMP": str(self.work_tmp),
        })
        patch.start()
        self.addCleanup(patch.stop)
        temp_patch = mock.patch.object(tempfile, "tempdir", str(self.work_tmp))
        temp_patch.start()
        self.addCleanup(temp_patch.stop)
        self.kb, self.notes = self.tmp / "kb", self.tmp / "notes"
        self.notes.mkdir()
        (self.notes / "b.md").write_text("# Refund\n\nA refund takes three days.\n", encoding="utf-8")
        self.write(WITH)
        self.make(self.kb, "one")

    def make(self, kb: Path, name: str) -> None:
        for script, *args in ((init, "--pack", "packs/policy-docs", "--name", name, "--visibility", "private"),
                              (add_source, "notes", "../notes", "--kind", "doc"), (ingest,), (build,), (answer, "door word")):
            code, said = run(script, *args, "--kb", str(kb))
            self.assertEqual(code, 0, said)

    def write(self, text: str) -> None:
        (self.notes / "a.md").write_text(f"# Access\n\n{text}\n", encoding="utf-8")

    def clear(self, wanted: int, *args: str, kb: Path | None = None) -> str:
        code, said = run(clear_old_text, "--source", "notes", *args, "--kb", str(kb or self.kb))
        self.assertEqual(code, wanted, said)
        self.assertNotIn(WORD, said, "the text itself is never shown")
        self.assertNotIn("브린들윅", said)
        return said

    def typed(self, line: str, wanted: int, *args: str) -> str:
        """The same with a person at the terminal who types `line`."""
        outside = {name: value for name, value in os.environ.items() if name not in NAMES}
        with mock.patch.object(sys, "stdin", Typed(line)), mock.patch.object(clear_old_text, "somebody_sees", return_value=True), \
                mock.patch.dict(os.environ, outside, clear=True):
            return self.clear(wanted, *args)

    def holding(self) -> list[str]:
        """Every file with the word in it, looked for without the program's own search."""
        return sorted(f.relative_to(self.tmp).as_posix() for root in (self.cache, self.kb) for f in root.rglob("*")
                      if f.is_file() and WORD.encode() in f.read_bytes())

    def test_a_preview_changes_nothing_and_apply_leaves_nothing(self) -> None:
        self.write(WITHOUT)
        before = self.holding()
        self.assertTrue(before)
        said = self.clear(0)
        self.assertIn("would take out: 1 passage(s)", said)
        self.assertIn("  a.md: 1", said)
        self.assertEqual(self.holding(), before)
        said = self.clear(0, "--apply")
        self.assertIn("ok clear_old_text nothing is left of the 1 passage(s) taken out now", said)
        self.assertIn("Not covered: the history of git and what", said)
        self.assertEqual(self.holding(), [])

    def test_after_an_update_it_says_that_no_file_was_searched(self) -> None:
        self.write(WITHOUT)
        run(update, "--kb", str(self.kb))
        self.assertTrue(self.clear(0).startswith("no old passage is known"))
        said = self.clear(0, "--apply")
        self.assertIn("files were NOT searched, because the old words are not known any more", said)
        self.assertNotIn("nothing is left", said)

    def test_words_that_are_too_short_are_no_proof(self) -> None:
        self.write("ab")
        self.assertEqual(run(ingest, "--kb", str(self.kb))[0], 0)
        self.write("cd")
        self.assertIn("files will NOT be searched for 1 of them", self.clear(0))
        said = self.clear(0, "--apply")
        self.assertIn("files were NOT searched, because all words of the old text may stay or cannot be searched for", said)
        self.assertNotIn("nothing is left", said)

    def test_the_words_come_from_the_search_database_where_the_rows_hold_none(self) -> None:
        self.write(WITHOUT)
        real = clear_old_text._rows

        def without_text(ctx: object) -> object:
            rows = real(ctx)  # type: ignore[arg-type]
            for passage in rows.table("chunk"):
                passage["text"] = ""
            return rows

        with mock.patch.object(clear_old_text, "_rows", without_text):
            said = self.clear(0)
        self.assertIn("would take out: 1 passage(s)", said)
        self.assertNotIn("NOT be searched", said)

    def of_0_8_3(self) -> tuple[Path, Path]:
        former = self.cache / "cache.db"
        with closing(sqlite3.connect(former)) as conn:
            conn.executescript("CREATE TABLE cache_entry (key TEXT PRIMARY KEY, text TEXT); CREATE TABLE cache_meta (key TEXT, value TEXT);")
            conn.execute("INSERT INTO cache_entry VALUES ('k', ?)", (WITH * 50,))
            conn.execute("INSERT INTO cache_meta VALUES ('read_seq', '7')")
            conn.commit()
        [rows] = (self.cache / "views").glob("*/.rows")
        (rows / "rows.db").write_text(WITH, encoding="utf-8")
        return former, rows / "rows.db"

    def are_empty(self, former: Path, rows: Path) -> None:
        self.assertFalse(rows.exists())
        self.assertNotIn(WORD.encode(), former.read_bytes())
        with closing(sqlite3.connect(former)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM cache_entry").fetchone(), (0,))
            self.assertEqual(conn.execute("SELECT value FROM cache_meta").fetchone(), ("7",))

    def test_the_files_of_0_8_3_are_emptied_and_stay_usable(self) -> None:
        files = self.of_0_8_3()
        self.write(WITHOUT)
        self.clear(0, "--apply")
        self.assertEqual(self.holding(), [])
        self.are_empty(*files)

    def test_a_purge_of_the_cache_empties_them_too(self) -> None:
        former, rows = self.of_0_8_3()
        code, said = run(cache, "purge", "--kb", str(self.tmp / "no-wiki"))
        self.assertEqual(code, 0, said)
        self.assertTrue(rows.exists(), "without a wiki only the excerpts, which all wikis share")
        self.assertNotIn(WORD.encode(), former.read_bytes())
        code, said = run(cache, "purge", "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.are_empty(former, rows)
        former.write_bytes(b"no database" * 100)
        code, said = run(cache, "purge", "--kb", str(self.kb))
        self.assertEqual(code, 1, said)
        self.assertIn(str(former), said)

    def test_a_purge_of_a_row_names_the_backups_and_deletes_none(self) -> None:
        self.assertEqual(run(update, "--kb", str(self.kb))[0], 0)  # it draws the row of the document
        backup = self.kb / ".state" / "backup" / "20261227T000000Z-old"
        shutil.copytree(self.kb / "dumps", backup)
        code, said = run(delete, "node:document.notes/a.md", "--reason", "text removed", "--apply", "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.assertNotIn("may still hold the text", said)
        for more in ((), ("--apply",)):
            code, said = run(delete, "--purge", "node:document.notes/a.md", *more, "--kb", str(self.kb))
            self.assertEqual(code, 0, said)
            self.assertIn("1 backup(s) and recovery copies of an earlier state may still hold the text", said)
            self.assertIn(f"  {backup} (", said)
            self.assertTrue(backup.exists())

    def test_a_file_of_0_8_3_that_cannot_be_emptied_is_named(self) -> None:
        former = self.cache / "cache.db"
        former.write_text("no database", encoding="utf-8")
        self.write(WITHOUT)
        self.assertIn(f"the file {former} of version 0.8.3", self.clear(1, "--apply"))

    def test_what_is_left_is_named_by_its_place(self) -> None:
        other = self.tmp / "two"
        self.make(other, "two")
        self.write(WITHOUT)
        planted = self.cache / "notes" / "x" / "planted.json"
        planted.parent.mkdir(parents=True)
        planted.write_text(json.dumps({"t": WITH}), encoding="utf-8")
        said = self.clear(1, "--apply")
        self.assertIn(f"LEFT {planted}", said)
        self.assertIn(f"kept for the wiki {other}", said)
        planted.unlink()
        self.clear(0, "--apply", kb=other)

    def test_a_folder_that_another_command_still_uses_is_searched_and_an_unpacked_commit_is_not(self) -> None:
        self.write(WITHOUT)
        view, snapshot = (Path(tempfile.mkdtemp(prefix=prefix)).resolve() for prefix in ("kag-view-", "kag-snapshot-"))
        for folder in (view, snapshot):
            self.addCleanup(shutil.rmtree, folder, True)
            (folder / "a.txt").write_text(WITH, encoding="utf-8")
        said = self.clear(1, "--apply")
        self.assertIn(f"LEFT {view / 'a.txt'}", said)
        self.assertNotIn(str(snapshot), said)

    def test_the_row_of_the_document_is_drawn_again(self) -> None:
        code, said = run(update, "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.assertIn("kb/dumps/node.sql", self.holding())
        self.write(WITHOUT)
        self.assertNotIn("node:document", self.clear(0), "it will not hold the words any more")
        self.clear(0, "--apply")
        self.assertEqual(self.holding(), [])

    def test_the_row_of_a_document_that_is_gone_has_to_be_purged_first(self) -> None:
        self.assertEqual(run(update, "--kb", str(self.kb))[0], 0)
        (self.notes / "a.md").unlink()
        self.assertIn("  node:document.notes/a.md (drawn by", self.clear(1, "--apply"))
        for args in (("--reason", "text removed"), ()):
            code, said = run(delete, *([] if args else ["--purge"]), "node:document.notes/a.md", *args, "--apply", "--kb", str(self.kb))
            self.assertEqual(code, 0, said)
            if args:
                self.assertIn("deleted_row_field.sql", self.clear(1, "--apply"))  # where a deletion keeps its words
        self.clear(0, "--apply")
        self.assertEqual(self.holding(), [])

    def test_a_fact_that_quotes_the_text_is_named(self) -> None:
        row = {"id": "obligation.door", "type": "obligation", "label": "door", "summary": WITH, "origin": "agent", "confidence": "heuristic",
               "attrs_json": "{}"}
        code, said = run(record, "node", "--json", json.dumps(row), *sourced.a_line(self.kb), "--kb", str(self.kb))
        self.assertEqual(code, 0, said)
        self.write(WITHOUT)
        before = self.holding()
        self.assertIn("  node:obligation.door", self.clear(0))
        for _ in range(2):  # a second try must not pass because the first one took the passage out
            self.assertIn("nothing was changed: correct those first", self.clear(1, "--apply"))
            self.assertEqual(self.holding(), before)
        self.assertIn("they stay, as you said", self.clear(0, "--apply", "--quotes-may-stay"))

    def test_a_reviewed_passage_stays_and_counts_as_left(self) -> None:
        self.write(WITHOUT)
        with mock.patch("gungye_wiki.application.ingest_uc._reviewed_chunk_ids", lambda rows: {c["chunk_id"] for c in rows.table("chunk")}):
            said = self.clear(1, "--apply")
        self.assertIn("LEFT a passage of a.md, which stays because a link to it was reviewed", said)

    def test_copies_of_an_earlier_state_go_only_when_it_is_said(self) -> None:
        backup, recovery = self.kb / ".state" / "backup" / "20261227T000000Z-old", self.kb / "kb.db-recovery-1"
        shutil.copytree(self.kb / "dumps", backup)
        shutil.copy(self.kb / "kb.db", recovery)
        self.write(WITHOUT)
        said = self.clear(0)
        self.assertIn("2 backup(s) and recovery copies of an earlier state", said)
        self.assertIn(f"stays without --backups-too: {recovery}", said)
        said = self.clear(1, "--apply")
        for copy in (backup, recovery):
            self.assertIn(f"LEFT {copy} is a copy of an earlier state", said)
            self.assertTrue(copy.exists())
        self.assertRegex(self.clear(0, "--backups-too"), r"would delete \(\d{4}-\d\d-\d\d \d\d:\d\d, \d+\.\d MB\): .*20261227T000000Z-old")
        self.assertTrue(backup.exists())

    def test_only_a_person_at_a_terminal_deletes_them(self) -> None:
        backup = self.kb / ".state" / "backup" / "20261227T000000Z-old"
        shutil.copytree(self.kb / "dumps", backup)
        self.write(WITHOUT)
        before = self.holding()
        said = self.clear(4, "--apply", "--backups-too", "--source-is-empty")
        self.assertIn("Ask the user to run this themselves in a terminal window", said)
        self.assertIn("--source-is-empty --backups-too --apply", said)
        with mock.patch.dict(os.environ, {NAMES[0]: "x"}), mock.patch.object(sys, "stdin", Typed("y\n")), \
                mock.patch.object(clear_old_text, "somebody_sees", return_value=True):
            self.assertIn("only a person at a terminal", self.clear(4, "--apply", "--backups-too"))
        for no in ("\n", "n\n", "", "ㅛ\n"):
            self.assertIn("nothing was changed, because you did not say yes", self.typed(no, 1, "--apply", "--backups-too"))
        self.assertEqual(self.holding(), before)
        self.assertIn(f"deleted: {backup}", self.typed("y\n", 0, "--apply", "--backups-too"))
        self.assertFalse(backup.exists())
        self.assertEqual(self.holding(), [])

    def test_a_copy_made_after_the_question_stays(self) -> None:
        shown, later = self.kb / "kb.db-recovery-1", self.kb / "kb.db-recovery-2"
        shown.write_bytes(b"old")
        self.assertEqual(older_copies(self.kb), [shown])
        later.write_bytes(b"old")
        self.assertEqual(remove_older_copies(self.kb, [shown]), [])
        self.assertEqual(older_copies(self.kb), [later])

    def test_a_source_that_is_gone_or_empty_keeps_its_passages_until_it_is_said(self) -> None:
        before = self.holding()
        self.notes.rename(self.tmp / "away")
        said = self.clear(4, "--apply")
        self.assertIn("Its 2 piece(s) stay and nothing was changed", said)
        self.assertIn("--source-is-empty", said)
        self.assertEqual(self.holding(), before)
        self.notes.mkdir()
        self.clear(4, "--apply")
        for name in ("a.md", "b.md"):
            (self.notes / name).touch()
        self.clear(5, "--apply")
        self.assertEqual(self.holding(), before)
        shutil.rmtree(self.notes)
        self.assertIn("would take out: 2 passage(s)", self.clear(0, "--source-is-empty"))
        self.clear(0, "--apply", "--source-is-empty")
        self.assertEqual(self.holding(), [])

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a folder that this user cannot open")
    def test_a_folder_that_cannot_be_opened_is_not_taken_as_empty(self) -> None:
        before = self.holding()
        self.notes.chmod(0)
        self.addCleanup(self.notes.chmod, 0o700)
        self.assertNotIn("--source-is-empty", self.clear(4, "--apply", "--source-is-empty"))
        self.assertEqual(self.holding(), before)

    def test_a_name_that_is_no_source_is_wrong_use(self) -> None:
        code, said = run(clear_old_text, "--source", "nots", "--kb", str(self.kb))
        self.assertEqual(code, 2, said)


class Parts(unittest.TestCase):
    def test_nothing_outside_the_folder_is_deleted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            base, outside = top / "base", top / "outside"
            base.mkdir()
            outside.mkdir()
            (outside / "file").touch()
            wrong = [outside, base / ".." / "outside", base]
            try:
                (base / "link").symlink_to(outside, target_is_directory=True)
                wrong += [base / "link", base / "link" / "file"]
            except OSError:  # Windows without the right to make links
                pass
            for path in wrong:
                with self.subTest(path.name), self.assertRaisesRegex(ValueError, "is not deleted"):
                    remove_inside(base, path)
            self.assertTrue((outside / "file").exists())
            (base / "own").mkdir()
            self.assertTrue(remove_inside(base, base / "own"))
            self.assertTrue(remove_inside(base, base / "own"), "what is not there is gone")

    def test_a_piece_that_two_blocks_share_is_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch("gungye_wiki.adapters.cache.left_text._BLOCK", 7):
            file = Path(tmp) / "f"
            file.write_bytes(b"x" * 5 + WORD.encode() + b"y" * 20)
            self.assertEqual(files_with([WORD], [Path(tmp)]), ([file], [], 1))
            self.assertEqual(files_with([], [Path(tmp)]), ([], [], 0))

    def test_words_that_stand_in_the_source_today_are_not_looked_for(self) -> None:
        words = words_of(["a line of today\nsaid 'only then' here", "short", "a line of today"], ["a line of today and more"])
        self.assertEqual(words.pieces, ("only then",))
        self.assertEqual((words.unsaid, words.beyond), (2, 0))
        many = words_of([f"passage number {n:06}" for n in range(IN_ALL + 3)], [])
        self.assertEqual((len(many.pieces), many.beyond), (IN_ALL, 3))


if __name__ == "__main__":
    unittest.main()
