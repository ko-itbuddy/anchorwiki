"""`migrate.py --format`: the texts of passages leave the SQL files only when each came back equal from its original, or when the user named
its source. All values are invented."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.codec import journal  # noqa: E402
from gungye_wiki.application import move_format_uc, move_texts_uc  # noqa: E402
from gungye_wiki.application.move_texts_uc import HISTORY, TextsLeft, settle_texts  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER  # noqa: E402
from gungye_wiki.domain.not_seen import FILE_GONE, OTHER_TEXT  # noqa: E402
from gungye_wiki.domain.pack_schema import EvidenceKindSpec  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from scripts import _move_texts, _wiring, migrate  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.living_codec import WikiCodec, said_by_files  # noqa: E402
from tests.test_closed_files import NOTE  # noqa: E402
from tests.test_texts_come_back import RULES, TextsComeBackCase  # noqa: E402

SETTINGS = 'pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "{}"\ncache = "sqlite-cache"\n'
OTHER = "# Fees\n\nA fee is due on Monday.\n"
WORDS = ("Twenty five days", "Ask your lead", "due on Monday")
SIDE = ("row_time.sql", "note.sql", "deleted_row.sql")


class _Wiki(TextsComeBackCase):
    """A wiki with the documents of two sources, `s` (guide/) and `t`, in one repository with them."""

    form = "sqldump-4"

    def setUp(self) -> None:
        super().setUp()
        self.known = self.read_first("doc", beside=OTHER)
        self.known.set_table(
            "schema_migration",
            [{"version": m.version, "pack": self.pack.name, "applied_at": "2026-01-01T00:00:00+00:00", "sha256": m.sha256}
             for m in self.pack.migrations],
        )
        self.wiki = self.repo / "wiki"
        self.dumps = self.wiki / "dumps"
        WikiCodec(dump_format="sqldump-4").write(str(self.dumps), self.known)
        self.as_format(self.form)
        self.write({".gitignore": ".state/\n"})
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.home / "cache")}))

    def as_format(self, form: str) -> None:
        """The files as this format has them: the older ones have no numbers, the oldest no word of times, notes and deletions."""
        (self.wiki / "kb.toml").write_text(SETTINGS.format(form), encoding="utf-8")
        for path in self.dumps.glob("*.sql") if form != "sqldump-4" else ():
            if form == "sqldump-2" and path.name in SIDE:
                path.unlink()
            elif path.name == "former_name.sql":
                path.unlink()
            elif path.name != "row_time.sql":
                text = path.read_text(encoding="utf-8").replace(', "uid") VALUES (', ") VALUES (")
                path.write_text(re.sub(r", '[0-9A-HJKMNP-TV-Z]{13}'\);$", ");", text, flags=re.M), encoding="utf-8", newline="\n")

    def move(self, *more: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = migrate.main(["--format", *more, "--kb", str(self.wiki)])
        return code, out.getvalue(), err.getvalue()

    def files(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted([*self.dumps.glob("*.sql"), self.wiki / "kb.toml"])}

    def held(self) -> dict[str, str | None]:
        """Passage -> its text, as the commands of this computer have it now."""
        ctx = load_kb_context(str(self.wiki), sources="skip")
        self.assertEqual(ctx.cfg.codec, DEFAULT_FORMAT)
        with ctx.codec.look(str(self.dumps)) as look:
            return {row["chunk_id"]: row["text"] for row in look.find("chunk")}

    def texts_of(self, *sources: str) -> dict[str, str]:
        return {c["chunk_id"]: c["text"] for c in self.known.table("chunk") if c["source"] in (sources or ("s", "t"))}

    def is_moved(self) -> None:
        """Every row says what it said, value by value, and no file says a word of a text."""
        rows = WikiCodec(dump_format=DEFAULT_FORMAT).read(str(self.dumps))
        for table in TABLE_ORDER:
            said = [{**row, "text": None} for row in self.known.table("chunk")] if table == "chunk" else self.known.table(table)
            self.assertEqual(sorted(map(str, rows.table(table))), sorted(map(str, said)), table)
        whole = b"".join(self.files().values()).decode()
        for word in (*WORDS, '"text"'):
            self.assertNotIn(word, whole)
        self.assertFalse((self.wiki / ".state" / "dumps-journal").exists())
        self.assertLessEqual({p.name for p in (self.wiki / ".state" / "move").iterdir()}, {"moved.json"})


class MoveTest(_Wiki):
    def test_a_wiki_of_sqldump_4_keeps_all_but_the_texts_byte_for_byte(self) -> None:
        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()
        ids, had = (said_by_files(folder, form).uids for form, folder in ((DEFAULT_FORMAT, str(self.dumps)), ("sqldump-4", str(self.backup() / "dumps"))))
        self.assertEqual(ids, had)
        self.assertIn(f"\ntexts: {len(self.texts_of())} passage(s) read again from their originals, each equal to the old one\n", out)
        self.assertEqual(self.held(), self.texts_of())
        self.assertEqual(self.move()[:2], (0, "ok migrate --format nothing to do\n"))

    def backup(self) -> Path:
        (found,) = (self.wiki / ".state" / "backup").iterdir()
        return found

    def test_the_move_says_that_history_keeps_text(self) -> None:
        self.assertIn(f"\n{HISTORY}\n", self.move()[1])

    def test_files_that_an_earlier_program_moved_before_kb_toml(self) -> None:
        (self.wiki / "kb.toml").write_text(SETTINGS.format("sqldump-3"), encoding="utf-8")
        code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()


class SavedCopiesMoveTest(_Wiki):
    """Passages of a paper and of a saved web page are read again, so nobody has to name their sources."""

    def move_of(self, kind: str) -> None:
        self.known = self.read_first(kind)
        WikiCodec(dump_format="sqldump-4").write(str(self.dumps), self.known)
        if kind == "web":  # the saved pages lie in the wiki
            shutil.rmtree(self.wiki / "snapshots", ignore_errors=True)
            shutil.copytree(self.repo / "web", self.wiki / "snapshots")
        opened = _wiring.open_packs

        def with_rules(*args: Any) -> Any:
            pack = opened(*args)
            return replace(pack, chunkers=RULES, evidence_kinds={**pack.evidence_kinds, kind: EvidenceKindSpec(kind, kind)})

        with mock.patch.object(_wiring, "open_packs", with_rules):
            code, out, err = self.move()
            self.assertEqual((code, err), (0, ""), out)
            self.assertEqual(self.held(), self.texts_of())
        self.assertIn(f"\ntexts: {len(self.texts_of())} passage(s) read again from their originals, each equal to the old one\n", out)
        self.assertNotIn(b'"text"', self.files()["chunk.sql"])

    def test_the_move_of_a_paper_does_not_stop(self) -> None:
        self.move_of("paper")

    def test_the_move_of_a_saved_web_page_does_not_stop(self) -> None:
        self.move_of("web")


class MoveOf3Test(_Wiki):
    form = "sqldump-3"

    def test_a_wiki_of_sqldump_3_goes_straight_to_the_newest(self) -> None:
        times = self.files()["row_time.sql"]
        self.assertTrue(times)
        code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()
        self.assertEqual((self.held(), self.files()["row_time.sql"]), (self.texts_of(), times))


class MoveOf2Test(_Wiki):
    form = "sqldump-2"

    def test_a_wiki_of_sqldump_2_goes_straight_to_the_newest(self) -> None:
        code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()
        self.assertEqual(self.held(), self.texts_of())


class TextsThatDoNotComeBackTest(_Wiki):
    def setUp(self) -> None:
        super().setUp()
        (self.repo / "beside").rename(self.home / "elsewhere")
        self.write({})
        self.before = self.files()

    def test_the_move_stops_when_a_text_does_not_come_back(self) -> None:
        code, out, err = self.move()

        self.assertEqual((code, out), (1, ""))
        self.assertEqual(self.files(), self.before)
        self.assertRegex(err, r"nothing was changed")
        self.assertRegex(err, r"\nsource 't': 1 of 1 did not come back: .+\n  guide/leave\.md: 1\n")
        self.assertNotIn("source 's'", err)
        self.assertIn(f"uv run scripts/migrate.py --format --without-text-of t --kb {quoted(str(self.wiki))}", err)
        for word in WORDS:
            self.assertNotIn(word, err)

    def test_the_text_of_a_named_source_stays_on_this_computer(self) -> None:
        code, out, err = self.move("--without-text-of", "t")

        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()
        self.assertIn(f"\ntexts: {len(self.texts_of('s'))} passage(s) read again", out)
        self.assertRegex(out, r"\ntexts of source 't': 1 of 1 did not come back \(.+\).*other computers will not have them")
        self.assertEqual(self.held(), self.texts_of())
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.home / "another computer")}):
            self.assertEqual(set(self.held().values()), {None})

    def test_without_a_database_that_lasts_no_text_leaves_the_files(self) -> None:
        settings = self.wiki / "kb.toml"
        settings.write_text(settings.read_text(encoding="utf-8").replace("sqlite-cache", "null"), encoding="utf-8")
        before = self.files()
        code, _, err = self.move("--without-text-of", "t")
        self.assertEqual((code, self.files()), (1, before))
        self.assertIn("they would be lost", err)

    def test_a_source_that_has_no_passage_cannot_be_named(self) -> None:
        code, _, err = self.move("--without-text-of", "x")
        self.assertEqual((code, self.files()), (1, self.before))
        self.assertIn("no passage is of a source named 'x'; sources with passages: 's', 't'", err)



class NamesThatStayClosedTest(_Wiki):
    """`t` holds an ordinary document whose name looks like a key; the program never opens it."""

    def setUp(self) -> None:
        super().setUp()
        codec = WikiCodec(dump_format="sqldump-4")
        rows = codec.read(str(self.dumps))
        places = ("locator_json", "anchor_json")
        rows.set_table("chunk", [
            {**row, **{key: str(row[key]).replace("guide/leave.md", NOTE) for key in places}} if row["source"] == "t" else row for row in rows.table("chunk")])
        codec.write(str(self.dumps), rows)
        there = self.repo / "beside" / NOTE
        there.parent.mkdir(parents=True, exist_ok=True)
        (self.repo / "beside" / "guide" / "leave.md").rename(there)
        self.write({})
        self.before = self.files()

    def test_the_move_says_that_the_name_is_the_reason(self) -> None:
        code, out, err = self.move()
        self.assertEqual((code, out, self.files()), (1, "", self.before))
        self.assertRegex(
            err, rf"never opens a file whose name looks like keys[^\n]*:\nsource 't': 1 of 1 did not come back: [^\n]*names[^\n]*\n  {re.escape(NOTE)}: 1\n")
        self.assertNotIn("Put the originals back", err)
        self.assertIn("another name", err)
        self.assertIn("\nLet these texts leave", err)
        self.assertIn(f"--without-text-of t --kb {quoted(str(self.wiki))}", err)

    def test_what_is_not_there_is_listed_apart_from_it(self) -> None:
        (self.repo / "doc").rename(self.home / "elsewhere")
        self.write({})
        _, _, err = self.move()
        away, closed = err.split("Gungye Wiki never opens")
        self.assertIn("source 's'", away)
        self.assertNotIn("source 't'", away)
        self.assertIn("Put the originals back", away)
        self.assertIn("source 't'", closed)
        self.assertNotIn("source 's'", closed)

    def test_each_list_counts_only_the_reasons_of_its_own(self) -> None:
        here = [{"chunk_id": name, "source": "t", "text": name, "locator_json": json.dumps({"path": path}), "anchor_json": "{}"}
                for name, path in (("a", NOTE), ("b", "guide/gone.md"), ("c", "conf/" + Path(NOTE).stem + "/notes.md"), ("d", "guide/there.md"))]
        originals = mock.Mock()
        originals.read_again.return_value = ({"d": "d"}, {"a": "its name", "b": FILE_GONE, "c": "its name"})
        with self.assertRaises(TextsLeft) as left:
            settle_texts(originals, here, {}, {}, ())
        self.assertEqual(left.exception.said, [f"source 't': 1 of 4 did not come back: {FILE_GONE}", "  guide/gone.md: 1"])
        self.assertIn("source 't': 2 of 4 did not come back", left.exception.closed[0])
        self.assertIn(f"(because of '{Path(NOTE).stem}')", "\n".join(left.exception.closed))

    def test_without_its_text_the_wiki_moves(self) -> None:
        code, out, err = self.move("--without-text-of", "t")
        self.assertEqual((code, err), (0, ""), out)
        self.assertRegex(out, r"texts of source 't': 1 of 1 did not come back \(files of these names are not opened\)")


class AnotherTextTest(_Wiki):
    def test_a_text_that_only_looks_proved_does_not_pass(self) -> None:
        before, real = self.files(), _move_texts.OriginalsHere.read_again

        def another(here: Any, files: Any, named: Any) -> Any:
            texts, why = real(here, files, named)
            return {key: f"{text} " if key == min(texts) else text for key, text in texts.items()}, why

        with mock.patch.object(_move_texts.OriginalsHere, "read_again", another):
            code, _, err = self.move()
        self.assertEqual((code, self.files()), (1, before))
        self.assertIn(f"1 of {len(self.texts_of('s'))} did not come back: {OTHER_TEXT}\n", err)

    def test_broken_files_are_put_right_first(self) -> None:
        path = self.dumps / "node.sql"
        path.write_bytes(path.read_bytes() + b"half a row of Ask your lead\n")
        before = self.files()
        code, _, err = self.move()
        self.assertEqual((code, self.files()), (1, before))
        self.assertIn("node.sql line 1: ", err)
        self.assertIn(f"uv run scripts/check.py --kb {quoted(str(self.wiki))}", err)
        self.assertNotIn(WORDS[1], err)


class StoppedTest(_Wiki):
    def stopped(self, patch: Any, whole: bool = True) -> None:
        """Stopped there, the wiki is the old one (`whole`) or on its way with the journal, and the same command finishes."""
        before = self.files()
        with patch:
            code, out, err = self.move()
        self.assertEqual(code, 1, out)
        self.assertIn("broken off", err)
        if whole:
            self.assertEqual(self.files(), before)
            self.assertFalse((self.wiki / ".state" / "dumps-journal" / "COMMIT").exists())
        else:  # another command finishes the exchange, reads nothing and says how to go on; the texts are not lost by it
            with self.assertRaisesRegex(ValueError, "If a move was stopped, this finishes it: uv run scripts/migrate.py --format"):
                with load_kb_context(str(self.wiki), sources="skip").codec.look(str(self.dumps)) as look:
                    look.find("chunk")
        code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        self.is_moved()
        self.assertEqual(self.held(), self.texts_of())
        self.assertIn(f"\ntexts: {len(self.texts_of())} passage(s) read again", out)

    @staticmethod
    def broken(where: Any, name: str) -> Any:
        return mock.patch.object(where, name, side_effect=OSError("broken off"))

    @staticmethod
    def on_replace(when: Any) -> Any:
        real = os.replace

        def replace(source: Any, target: Any) -> None:
            if when(Path(source)):
                raise OSError("broken off")
            real(source, target)

        return mock.patch.object(journal.os, "replace", replace)

    def test_a_stopped_move_changes_nothing(self) -> None:
        self.stopped(self.broken(move_format_uc, "settle_texts"))

    def test_while_the_texts_go_into_the_database(self) -> None:
        self.stopped(self.broken(_move_texts.OriginalsHere, "keep_here"))

    def test_while_the_originals_are_read(self) -> None:
        self.stopped(self.broken(_move_texts, "bring_texts"))

    def test_while_the_new_file_is_staged(self) -> None:
        self.stopped(self.broken(journal, "_fsync_write"))

    def test_before_the_mark_that_counts(self) -> None:
        self.stopped(self.on_replace(lambda source: source.name == "COMMIT.tmp"))

    def test_after_the_mark_that_counts(self) -> None:
        self.stopped(self.on_replace(lambda source: source.name == "chunk.sql"), whole=False)

    def test_before_kb_toml(self) -> None:
        self.stopped(self.broken(move_format_uc, "set_codec"), whole=False)

    def test_what_a_pull_brings_meanwhile_is_not_written_over(self) -> None:
        theirs, real = (self.dumps / "chunk.sql").read_bytes().splitlines(keepends=True)[1:], move_texts_uc.settle_texts

        def pulled(*args: Any) -> Any:
            (self.dumps / "chunk.sql").write_bytes(b"".join(theirs))
            return real(*args)

        with mock.patch.object(move_format_uc, "settle_texts", pulled):
            code, _, err = self.move()
        self.assertEqual((code, (self.dumps / "chunk.sql").read_bytes()), (1, b"".join(theirs)))
        self.assertIn("changed while they were moved", err)
        self.assertIn('"sqldump-4"', (self.wiki / "kb.toml").read_text(encoding="utf-8"))

    def test_git_that_writes_just_then_is_not_disturbed(self) -> None:
        before, real = self.files(), move_texts_uc.settle_texts
        lock = self.repo / ".git" / "index.lock"

        def writes(*args: Any) -> Any:
            texts = real(*args)
            lock.write_bytes(b"")
            return texts

        with mock.patch.object(move_format_uc, "settle_texts", writes):
            code, _, err = self.move()
        lock.unlink()
        self.assertEqual((code, self.files()), (1, before))
        self.assertIn("git is writing in this repository", err)


if __name__ == "__main__":
    unittest.main()
