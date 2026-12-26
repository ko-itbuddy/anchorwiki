"""Files of lessons as a source: read as they lie on this computer, by a private wiki, after a person said yes, and never kept in the SQL files."""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.evidence.lesson_adapter import LessonsAdapter  # noqa: E402
from kagkit.adapters.lesson_folder import LINK, NOBODY, NOT_ACCEPTED, OUTSIDE, LessonFolder, LessonsNotRead  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.vcs import git_env  # noqa: E402
from kagkit.adapters.vcs.trust import lesson_fact, outside_fact, remember  # noqa: E402
from kagkit.application.gateway import record_row  # noqa: E402
from kagkit.domain.lesson_files import MOST_BYTES, NOT_PRIVATE  # noqa: E402
from kagkit.domain.model import Anchor, DriftStatus, Locator, Source  # noqa: E402
from scripts import add_source, build, check, fetch, ingest, pack as pack_script, query, refresh, sync, update  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.hosted import use_host  # noqa: E402
from tests.invented_keys import github_token  # noqa: E402
from tests.links_here import LINKS, NO_LINKS  # noqa: E402
from tests.test_fresh_read import commit_push, git  # noqa: E402
from tests.test_log_index import FULL, LogCase  # noqa: E402

FIRST = "- Try a quokkaweek first\n  because: the refund day was wrongbat. files: src/refund.py · 2026-12-14 · used 1\n"
SECOND = "- Count the plumdays twice\n  because: a feast fell on a pearnight · 2026-12-15 · used 0\n"
WORDS = ("quokkaweek", "wrongbat", "plumdays", "pearnight")


class LessonCase(LogCase):
    """A private log, and one file of two lessons in a folder beside it. Nobody has said yes yet."""

    def setUp(self) -> None:
        super().setUp()
        self.folder = self.tmp / "shop" / "notes"
        self.folder.mkdir(parents=True)
        self.file = self.folder / "lessons.md"
        self.put(FIRST + SECOND)

    def put(self, text: str, file: Path | None = None) -> None:
        (file or self.file).write_bytes(("# Lessons\n\n" + text).encode("utf-8"))

    def register(self, place: Path, name: str = "shop-lessons", kind: str = "lessons"):
        ctx = load_kb_context(str(self.kb), sources="skip")
        row = {"name": name, "kind": kind, "location": str(place), "main_branch": None, "settings_json": "{}"}
        return record_row(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, "source", row)

    def accept(self, place: Path) -> None:
        remember(place.resolve(), lesson_fact(self.kb.resolve()))

    def read_in(self, place: Path, expected: int = 0) -> str:
        """Registered, accepted, and cut. A file that could not be read makes the command end with 1."""
        self.assertTrue(self.register(place).ok)
        self.accept(place)
        self.run_ok(fetch, "--kb", str(self.kb))
        code, out = self.call(ingest, "--kb", str(self.kb))
        self.assertEqual(code, expected, out)
        return out

    def pieces(self) -> list[str]:
        return sorted(json.loads(c["locator_json"])["section"] for c in self.rows().table("chunk") if c["source"] == "shop-lessons")

    def why_not(self, place: Path, name: str = "lessons.md") -> str:
        with self.assertRaises(LessonsNotRead) as refused:
            LessonFolder(self.kb).show(Source("shop-lessons", "lessons", str(place)), "", name)
        return str(refused.exception)


class AskedFirst(LessonCase):
    def test_nothing_is_read_before_a_person_said_yes_and_the_question_names_the_file(self) -> None:
        self.assertTrue(self.register(self.file).ok)
        code, out = self.call(ingest, "--kb", str(self.kb))
        self.assertEqual(code, 4, out)
        self.assertIn(f"reads lessons from {self.file}", out)
        self.assertEqual(self.pieces(), [])
        self.assertEqual(self.why_not(self.file), NOT_ACCEPTED)

    def test_a_yes_to_reading_the_folder_as_a_source_is_no_yes_to_following_its_lessons(self) -> None:
        self.assertTrue(self.register(self.folder).ok)
        remember(self.folder, outside_fact(self.kb))
        code, out = self.call(ingest, "--kb", str(self.kb))
        self.assertEqual(code, 4, out)
        self.assertEqual(self.why_not(self.folder), NOT_ACCEPTED)

    def test_a_file_inside_the_folder_of_the_wiki_is_asked_about_too(self) -> None:
        inside = self.kb / "lessons.md"
        self.put(FIRST, inside)
        self.assertTrue(self.register(inside).ok)
        self.assertEqual(self.call(ingest, "--kb", str(self.kb))[0], 4)

    def test_a_yes_for_one_wiki_is_none_for_another(self) -> None:
        self.accept(self.file)
        remember(self.file, lesson_fact(self.tmp / "other"))
        self.assertEqual(LessonFolder(self.kb).why_closed(self.file), "")
        with mock.patch("kagkit.adapters.lesson_folder.read_identity", return_value=mock.Mock(visibility="private")):
            self.assertEqual(LessonFolder(self.tmp / "third").why_closed(self.file), NOT_ACCEPTED)

    def test_the_command_that_names_sources_does_not_take_a_file_of_lessons(self) -> None:
        code, out = self.call(add_source, "shop-lessons", str(self.file), "--kind", "lessons", "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertEqual(self.rows().table("source"), [])


class PrivateOnly(LessonCase):
    def make_public(self) -> None:
        """As an edit of the file would do it, past every question of the command."""
        file = self.kb / "kb.toml"
        text = file.read_text(encoding="utf-8")
        self.assertIn('visibility = "private"', text)
        file.write_text(text.replace('visibility = "private"', 'visibility = "public"'), encoding="utf-8")

    def test_a_public_wiki_takes_no_such_source(self) -> None:
        self.make_public()
        found = self.register(self.file)
        self.assertFalse(found.ok)
        self.assertIn(NOT_PRIVATE, found.error)
        self.assertEqual(self.rows().table("source"), [])

    def test_a_wiki_that_does_not_say_what_it_is_takes_none_either(self) -> None:
        file = self.kb / "kb.toml"
        file.write_text("".join(line for line in file.read_text(encoding="utf-8").splitlines(True) if not line.startswith("visibility")), encoding="utf-8")
        self.assertFalse(self.register(self.file).ok)

    def test_a_wiki_that_becomes_public_later_reads_nothing_more(self) -> None:
        self.read_in(self.file)
        self.make_public()
        self.assertEqual(self.why_not(self.file), NOT_PRIVATE)
        self.put(FIRST + SECOND + "- A newer figmoon\n  because: x · 2026-12-16 · used 0\n")
        _, out = self.call(ingest, "--kb", str(self.kb))
        self.assertEqual(len(self.pieces()), 2, out)
        code, out = self.call(check, "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertIn(NOT_PRIVATE, out)
        _, out = self.call(query, "quokkaweek", "--kb", str(self.kb))
        for word in ("the refund day", "wrongbat"):
            self.assertNotIn(word, out)

    def test_whoever_does_not_say_for_which_wiki_reads_nothing(self) -> None:
        self.accept(self.file)
        self.assertEqual(LessonFolder().why_closed(self.file), NOBODY)


class WhatIsNoFileOfLessons(LessonCase):
    def test_a_name_that_leads_out_of_the_folder(self) -> None:
        self.accept(self.folder)
        other = self.tmp / "shop" / "lessons.md"
        self.put(FIRST, other)
        for name in ("../lessons.md", str(other), "sub/lessons.md", "notes.md", "..", "2026-13.md"):
            with self.subTest(name):
                self.assertEqual(self.why_not(self.folder, name), OUTSIDE)
        self.accept(self.file)
        self.assertEqual(self.why_not(self.file, "2026-12.md"), OUTSIDE)

    def test_a_file_above_the_limit(self) -> None:
        self.file.write_bytes(b"x" * (MOST_BYTES + 1))
        self.assertIn(str(MOST_BYTES), self.read_in(self.folder, 1))
        self.assertIn(str(MOST_BYTES), self.why_not(self.folder))

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_link_is_refused_and_told_and_the_files_beside_it_are_read(self) -> None:
        self.put(SECOND, self.folder / "2026-12.md")
        real = self.tmp / "elsewhere.md"
        self.file.replace(real)
        self.file.symlink_to(real)
        self.assertIn(LINK, self.read_in(self.folder, 1))
        self.assertEqual(len(self.pieces()), 1)
        self.accept(self.file)
        self.assertEqual(self.why_not(self.file), LINK)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_folder_that_is_a_link_is_refused_too(self) -> None:
        link = self.tmp / "linked"
        link.symlink_to(self.folder, target_is_directory=True)
        self.accept(link)
        self.assertEqual(self.why_not(link), LINK)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "this system has no named pipes")
    def test_a_named_pipe_is_not_waited_for(self) -> None:
        self.accept(self.folder)
        self.file.unlink()
        os.mkfifo(self.file)
        self.assertEqual(self.why_not(self.folder), "it is no file")

    def test_other_files_of_the_folder_are_not_opened(self) -> None:
        self.put(SECOND, self.folder / "2026-12.md")
        self.put("- A readme is no lesson\n  because: x · 2026-12-14 · used 0\n", self.folder / "README.md")
        self.read_in(self.folder)
        self.assertEqual(len(self.pieces()), 3)

    def test_a_pack_gives_the_name_to_no_other_reader(self) -> None:
        shutil.copytree(ROOT / "packs" / "work-log", self.tmp / "own")
        evidence = self.tmp / "own" / "evidence.toml"
        evidence.write_text(evidence.read_text(encoding="utf-8").replace('adapter = "lessons"', 'adapter = "doc"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "'lessons' and the adapter 'lessons' go together"):
            TomlPackLoader().load(str(self.tmp / "own"))


class GitIsNotAsked(LessonCase):
    def started(self) -> list[tuple[str, tuple[str, ...]]]:
        """Every start of git from here on: the folder and the arguments."""
        calls: list[tuple[str, tuple[str, ...]]] = []
        real = git_env._prepared

        def seen(where, args):
            calls.append((str(where), tuple(args)))
            return real(where, args)

        self.enterContext(mock.patch.object(git_env, "_prepared", seen))
        return calls

    def cloned(self) -> Path:
        """The folder of the lessons as a clone, with what was pushed and what is only here."""
        use_host(self, self.tmp)
        git(self.tmp, "init", "-q", "--bare", "-b", "main", "shop.git")
        git(self.folder, "init", "-q", "-b", "main")
        git(self.folder, "remote", "add", "origin", "https://git.example.invalid/shop.git")
        commit_push(self.folder, {"guide.md": "# Refund\n\nPushed marblerule.\n"}, "first")
        git(self.folder, "fetch", "-q", "origin")
        (self.folder / "guide.md").write_text("# Refund\n\nOnly here: draftrule.\n", encoding="utf-8")
        self.put(FIRST + SECOND + "- Only here so far: figmoon\n  because: x · 2026-12-16 · used 0\n")
        return self.folder

    def test_no_command_starts_git_for_a_file_of_lessons(self) -> None:
        folder = self.cloned()
        calls = self.started()
        self.read_in(folder)
        for command in (build, check, fetch, refresh, update):
            self.run_ok(command, "--kb", str(self.kb))
        for command, first in ((query, ("quokkaweek",)), (sync, ("once",))):
            self.call(command, *first, "--kb", str(self.kb))
        self.write(FULL)
        self.index()
        self.assertEqual([call for call in calls if str(self.tmp / "shop") in " ".join((call[0], *call[1]))], [])

    def test_a_document_of_the_same_folder_is_still_read_as_it_was_pushed(self) -> None:
        folder = self.cloned()
        self.run_ok(pack_script, "add", "packs/policy-docs", "--kb", str(self.kb))
        self.run_ok(add_source, "guide", str(folder), "--kind", "doc", "--kb", str(self.kb))
        self.read_in(folder)
        _, pushed = self.call(query, "marblerule", "--kb", str(self.kb))
        self.assertIn("Pushed marblerule", pushed)
        _, out = self.call(query, "draftrule", "--kb", str(self.kb))
        self.assertNotIn("Only here: draftrule", out)
        _, out = self.call(query, "figmoon", "--kb", str(self.kb))
        self.assertIn("Only here so far: figmoon", out)
        self.assertEqual(len(self.pieces()), 3)


class WhatIsKept(LessonCase):
    def dumps(self) -> dict[str, bytes]:
        return {name: data for name, data in self.files().items() if name.startswith("dumps")}

    def test_the_sql_files_hold_no_word_of_a_lesson(self) -> None:
        self.read_in(self.folder)
        self.assertEqual(len(self.pieces()), 2)
        self.assertIn("wrongbat", self.call(query, "quokkaweek", "--kb", str(self.kb))[1])
        written = b"\n".join(self.dumps().values()).decode("utf-8")
        for word in (*WORDS, "refund.py"):
            self.assertNotIn(word, written)

    def test_one_more_use_changes_nothing_and_a_second_run_writes_the_same_bytes(self) -> None:
        self.read_in(self.folder)
        before = self.dumps()
        self.put((FIRST + SECOND).replace("used 1", "used 7"))
        self.run_ok(ingest, "--kb", str(self.kb))
        self.assertEqual(self.dumps(), before)

    def test_what_is_away_took_no_lesson_back(self) -> None:
        self.put(SECOND, self.folder / "2026-12.md")
        self.put(FIRST)
        self.read_in(self.folder)
        before = self.pieces()
        self.assertEqual(len(before), 2)
        for gone in (self.file, self.folder, self.folder.parent):
            with self.subTest(gone.name):
                away = self.tmp / f"away-{gone.name}"
                gone.rename(away)
                _, out = self.call(ingest, "--kb", str(self.kb))
                code, said = self.call(query, "quokkaweek", "--sync", "always", "--kb", str(self.kb))
                away.rename(gone)
                self.assertEqual(code, 0, said)  # what is away stops no question
                self.assertEqual(self.pieces(), before, out)
                self.assertNotIn("the refund day was wrongbat", said)
                self.assertIn("could not be checked", said.lower())

    def test_a_lesson_that_is_taken_out_of_the_file_is_gone(self) -> None:
        self.read_in(self.folder)
        rows = {json.loads(c["locator_json"])["section"]: c for c in self.rows().table("chunk")}
        self.put(SECOND)
        adapter = LessonsAdapter(LessonFolder(self.kb))
        src = Source("shop-lessons", "lessons", str(self.folder))
        said = {
            one: adapter.is_current(src, Locator("lessons", json.loads(row["locator_json"])), Anchor("lessons", json.loads(row["anchor_json"]))).status
            for one, row in rows.items()}
        self.assertEqual(sorted(said.values()), sorted((DriftStatus.GONE, DriftStatus.MOVED)))
        self.run_ok(ingest, "--kb", str(self.kb))
        self.assertEqual(len(self.pieces()), 1)

    def test_a_password_or_personal_data_keeps_out_its_own_lesson_alone(self) -> None:
        token = github_token()
        self.put(FIRST + f"- Never write {token}\n  because: x · 2026-12-14 · used 0\n"
                 "- Call the shop\n  because: 010-0000-1234 answers · 2026-12-14 · used 0\n" + SECOND)
        out = self.read_in(self.folder, 1)
        self.assertEqual(len(self.pieces()), 2)
        self.assertIn("lessons.md:5", out)
        self.assertIn("lessons.md line 8", out)
        self.assertNotIn(token, out + b"\n".join(self.dumps().values()).decode("utf-8"))
        self.assertNotIn("010-0000-1234", out)

    def test_a_line_that_is_no_lesson_is_told_with_its_place(self) -> None:
        self.put(FIRST + "- A lesson without its reason\n\n" + SECOND)
        self.assertIn("lessons.md:5", self.read_in(self.folder))
        self.assertEqual(len(self.pieces()), 2)


if __name__ == "__main__":
    unittest.main()
