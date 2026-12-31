"""`log.py files`: a person names a file of lessons once, it is read where it lies from then on, and the list for the hook says where."""

from __future__ import annotations

import json
import os
import shlex
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.lesson_places import files_for, lesson_places_file, read_lesson_places
from gungye_wiki.adapters.log_rows import SEEN
from gungye_wiki.adapters.vcs.trust import is_trusted, lesson_fact, outside_fact, remember, take_back_one
from gungye_wiki.application.review_uc import add_review_verdict
from gungye_wiki.domain.lesson_files import lesson_id
from gungye_wiki.domain.lesson_list import LessonList, ListedFiles, ListedLine, as_json, from_json
from gungye_wiki.domain.shell_words import quoted
from scripts import check, delete, fetch, ingest, init, update
from scripts._wiring import load_kb_context
from tests.hashes import sha_of
from tests.links_here import LINKS, NO_LINKS
from tests.test_log_repos import RepoCase

FIRST = "- Try a quokkaweek first\n  because: the refund day was wrongbat. files: src/refund.py · 2026-12-14 · used 1\n"
SECOND = "- Count the plumdays twice\n  because: a feast fell on a pearnight · 2026-12-15 · used 0\n"
OLD = f"- Cut the months in shop time\n  because: [overruled by {lesson_id('Count the plumdays twice')}] a day was missing · 2026-12-10 · used 2\n"
WORDS = ("quokkaweek", "wrongbat", "plumdays", "pearnight", "months")


class FilesCase(RepoCase):
    """The user's own log, and a clone `shop` with a file of three lessons, one of them overruled. Nobody has said yes yet."""

    def setUp(self) -> None:
        super().setUp()
        self.file = self.shop / ".agents" / "lessons.md"
        self.put(FIRST + SECOND + OLD)

    def put(self, text: str, file: Path | None = None) -> Path:
        file = file or self.file
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(("# Lessons\n\n" + text).encode("utf-8"))
        return file

    def name(self, place: Path, *more: str, project: str = "shop", expected: int = 0, typed: str | None = "y\n") -> str:
        return self.run_as(expected, "files", "add", str(place), "--project", project, *more, typed=typed)

    def accepted(self, place: Path) -> bool:
        return is_trusted(place, lesson_fact(self.kb.resolve()))

    def sources(self) -> dict[str, dict]:
        return {row["name"]: row for row in self.rows().table("source") if row["kind"] == "lessons"}

    def lessons(self) -> dict[str, dict]:
        return {n["id"]: n for n in self.rows().table("node") if n["id"].startswith("lesson.")}

    def listed(self) -> LessonList:
        found = read_lesson_places()
        assert found is not None
        return found


class TestAPersonSaysYes(FilesCase):
    def test_nothing_is_registered_without_a_yes(self) -> None:
        said = self.name(self.file, expected=4, typed=None)
        self.assertIn("log.py files add", said)
        self.assertIn(str(self.file), said)
        said = self.name(self.file, expected=4, typed="n\n")
        self.assertIn("nothing was registered", said)
        for word in WORDS:
            self.assertNotIn(word, said)
        self.assertEqual((self.sources(), self.accepted(self.file), lesson_places_file().exists()), ({}, False, False))

    def test_a_yes_to_the_folder_as_a_source_is_none_to_its_lessons(self) -> None:
        for place in (self.file, self.file.parent, self.shop):
            remember(place, outside_fact(self.kb.resolve()))
        self.name(self.file, expected=4, typed=None)

    def test_the_question_shows_the_place_what_it_holds_and_who_else_can_write_there(self) -> None:
        self.git(self.shop, "remote", "add", "team", "https://git.example.invalid/shop.git")
        self.put(FIRST, self.file.parent / "2026-11.md")
        (self.file.parent / "notes.md").write_text("no lesson", encoding="utf-8")
        said = self.name(self.file.parent, expected=4, typed="n\n")
        for shown in (str(self.file.parent), "2026-11.md, lessons.md", "team", "[y/N]"):
            self.assertIn(shown, said)
        self.assertNotIn("notes.md", said)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_link_is_registered_as_the_file_that_it_leads_to(self) -> None:
        link = self.home / "lessons.md"
        link.symlink_to(self.file)
        self.assertIn(f"\n{self.file}\n", "\n" + self.name(link))
        self.assertTrue(self.accepted(self.file))
        self.assertEqual([Path(row["location"]) for row in self.sources().values()], [self.file])

    def test_what_is_no_file_of_lessons_is_refused_before_anybody_is_asked(self) -> None:
        empty = self.shop / "empty"
        empty.mkdir()
        for place in (self.put(FIRST, self.shop / "README.md"), empty, self.shop / "away" / "lessons.md"):
            with self.subTest(place.name):
                self.assertNotIn("[y/N]", self.name(place, expected=1))
        for more in ({"project": "a, b"}, {"project": ""}):
            with self.subTest(**more):
                self.assertNotIn("[y/N]", self.name(self.file, expected=1, **more))
        for name in ("a.b", "", "a/b"):  # it becomes part of the id of each lesson
            with self.subTest(name=name):
                self.assertNotIn("[y/N]", self.name(self.file, "--name", name, expected=1))
        self.assertEqual(self.sources(), {})


class TestWhatIsRead(FilesCase):
    def test_every_lesson_is_counted_and_a_second_run_asks_nobody_and_writes_nothing(self) -> None:
        self.add("lesson", "[shop] a day was short -> Try a quokkaweek first ^l1", "[library] other -> Another figmoon ^l2")
        said = "ok log files: shop-lessons: 3 lessons in 1 file (2 in force, 1 overruled), {} new; 0 left out\n"
        self.assertIn(said.format(3), self.name(self.file))
        before = self.everything()
        self.assertIn(said.format(0), self.name(self.file, typed=None))
        same = (".sql", "trusted-folders.txt", "lesson-places.json")
        self.assertEqual({name: data for name, data in self.everything().items() if name.endswith(same)},
                         {name: data for name, data in before.items() if name.endswith(same)})
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_a_log_may_begin_with_a_file_of_lessons(self) -> None:
        """No day is written yet. Once rows came from a day, an empty folder is a fault again."""
        self.name(self.file)
        self.assertIn("shop-lessons: 3 lessons", self.run_as(0, "index"))
        self.add("done", "[shop] sent the cake ^a1")
        self.run_as(0, "index")
        self.day.unlink()
        self.assertIn("there is no day", self.run_as(1, "index"))

    def test_one_program_writes_to_it_from_now_on(self) -> None:
        self.assertIn("only one program writes to a registered file", self.name(self.file))

    def test_the_index_reads_it_too_and_names_what_it_leaves_out(self) -> None:
        self.name(self.file)
        self.put(FIRST + SECOND + "- A newer figmoon\n  because: x · 2026-12-16 · used 0\n- Without its reason\n")
        said = self.run_as(5, "index")
        self.assertIn("PARTLY log files: shop-lessons: 3 lessons in 1 file (3 in force, 0 overruled), 1 new; 1 left out", said)
        self.assertIn("shop-lessons lessons.md:9: ", said)
        gone = f"lesson.shop-lessons.{lesson_id('Cut the months in shop time')}"
        self.assertIn(f"{gone}: its lesson is in no file any more", said)
        self.assertEqual(len(self.lessons()), 4)
        self.run_as(0, f"node:{gone}", "--reason", "it is in no file any more", "--apply", "--kb", str(self.kb), command=delete)  # as the note says
        self.assertNotIn(gone, self.run_as(5, "index"))
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_a_file_that_is_away_is_told_and_its_lessons_stay(self) -> None:
        self.name(self.file)
        rows = self.lessons()
        self.file.rename(self.tmp / "away.md")
        for args, code in ((("index",), 5), (("files",), 0)):
            with self.subTest(args):
                self.assertIn("NOT read", self.run_as(code, *args))
        self.assertEqual(self.lessons(), rows)
        self.assertEqual([(one.place, one.lessons) for one in self.listed().files], [(str(self.file), 3)])

    def test_a_question_opens_no_day_that_this_index_saw(self) -> None:
        self.add("done", "[shop] sent the cake ^a1")
        self.name(self.file)
        with mock.patch("scripts.log.not_indexed", side_effect=lambda fs, folder, days, there: self.assertEqual(days, []) or []) as looked:
            self.run_as(0, "ask", "--project", "shop")
        looked.assert_called()

    def test_a_row_that_somebody_deleted_does_not_come_back_and_is_no_news(self) -> None:
        self.name(self.file)
        gone = f"lesson.shop-lessons.{lesson_id('Try a quokkaweek first')}"
        self.run_as(0, f"node:{gone}", "--reason", "not ours", "--apply", "--kb", str(self.kb), command=delete)
        self.assertIn(", 0 new", self.run_as(0, "index"))
        self.assertNotIn(gone, self.lessons())
        self.assertEqual(self.listed().files[0].hidden, (gone.rpartition(".")[2],))


class TestWhereItIsFound(FilesCase):
    def test_two_files_of_one_project_and_one_for_all(self) -> None:
        more, shared = self.put(FIRST.replace("quokkaweek", "figmoon"), self.shop / "docs" / "lessons.md"), self.put(SECOND, self.tmp / "shared" / "2026-12.md")
        self.name(self.file)
        self.assertIn("shop-lessons-2: 1 lesson in 1 file", self.name(more))
        self.assertIn("all-lessons: 1 lesson in 1 file", self.name(shared, project="all"))
        self.assertEqual({name: json.loads(row["settings_json"]) for name, row in self.sources().items()},
                         {"shop-lessons": {"project": "shop"}, "shop-lessons-2": {"project": "shop"}, "all-lessons": {"project": ""}})
        self.assertCountEqual([one.place for one in files_for(self.listed(), self.shop / "src")], [str(self.file), str(more), str(shared)])
        self.assertEqual([one.place for one in files_for(self.listed(), self.home)], [str(shared)])
        said = self.run_as(0, "files", "list")
        for line in (f"shop-lessons: {self.file}; shop; 3 lessons\n", f"all-lessons: {shared}; all projects; 1 lesson\n", "ok log files: 3\n"):
            self.assertIn(line, said)

    def servable(self, expected: int) -> str:
        """What check says of the lessons and their rows."""
        said = self.run_as(expected, "--kb", str(self.kb), command=check)
        self.assertIn(" C7_evidence_current ", said)
        self.assertNotIn("FAIL C7", said)
        [line] = [line for line in said.splitlines() if " C8_evidence_servable " in line]
        return line

    def test_a_file_that_somebody_changes_is_no_error_and_check_names_the_command_that_reads_it(self) -> None:
        self.name(self.file)
        self.assertTrue(self.servable(0).startswith("ok"))
        again, new = f"uv run scripts/log.py index --kb {quoted(str(self.kb))}", "- Feed the owlbox\n  because: it was empty · 2026-12-16 · used 0\n"
        for title, text, others in (("a new one", FIRST + SECOND + OLD + new, ""), ("another reason", FIRST.replace("because: ", "because: truly ") + SECOND + OLD + new, "1 row(s) are"),
                                    ("a mark", FIRST.replace("because: ", "because: truly, ") + SECOND + OLD + new, "1 row(s) are")):
            with self.subTest(title):
                self.put(text)
                line = self.servable(0)
                self.assertTrue(line.startswith("WARN"), line)
                self.assertIn("the files of 'shop-lessons' have changed since they were read here", line)
                self.assertIn(others, line)
                self.assertTrue(line.endswith(again), line)
                self.assertIn("note shop-lessons: changed since it was read here", self.run_as(0, "files", "list"))
                self.run_as(0, "index")
                self.assertTrue(self.servable(0).startswith("ok"))
                self.assertNotIn("note shop-lessons", self.run_as(0, "files", "list"))

    def test_a_row_whose_lesson_went_is_an_error_only_after_the_file_was_read(self) -> None:
        self.name(self.file)
        for title, text, count in (("said in other words", FIRST.replace("- ", "- Always ", 1) + SECOND + OLD, 3), ("gone", SECOND + OLD, 2)):
            with self.subTest(title):
                self.put(text)
                self.assertTrue(self.servable(0).startswith("WARN"))
                self.assertIn(f"; shop; {count} lessons\n", self.run_as(0, "files", "list"))
                said = self.run_as(0, "index")
                line = self.servable(1)
                self.assertTrue(line.startswith("FAIL"), line)
                self.assertIn("1 row(s) of 'shop-lessons' have lessons that its files, read as they are now, do not say: node:lesson.shop-lessons.", line)
                self.assertIn(f"; shop; {count} lessons\n", self.run_as(0, "files", "list"))
                [command] = [line for line in said.splitlines() if "delete.py" in line]
                self.run_as(0, *[word if word != "TEXT" else "the file does not say it" for word in shlex.split(command[command.index("node:"):])], command=delete)
                self.assertTrue(self.servable(0).startswith("ok"))

    def test_on_a_computer_that_never_read_the_file_nothing_is_an_error(self) -> None:
        self.name(self.file)
        (self.kb / SEEN).unlink()
        self.put(SECOND + OLD)
        self.assertTrue(self.servable(0).startswith("WARN"))

    def test_a_worktree_finds_the_file_of_its_clone_and_gives_none_of_its_own(self) -> None:
        self.name(self.file)
        tree = self.tmp / "code" / "shop-refund"
        self.git(self.shop, "worktree", "add", "-q", "-b", "refund", str(tree))
        self.assertEqual([one.place for one in files_for(self.listed(), tree / "src")], [str(self.file)])
        self.assertEqual(files_for(self.listed(), self.clone("library")), [])
        said = self.name(self.put(FIRST, tree / ".agents" / "lessons.md"), expected=1)
        self.assertIn(str(self.file), said)
        self.assertNotIn("[y/N]", said)

    def test_a_file_elsewhere_belongs_to_the_clone_that_is_named_for_its_project(self) -> None:
        apart = self.put(FIRST, self.home / "notes" / "lessons.md")
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.name(apart)
        self.assertEqual([one.place for one in files_for(self.listed(), self.shop)], [str(apart)])

    def test_a_place_below_the_home_folder_is_kept_without_the_name_of_the_user(self) -> None:
        apart = self.put(FIRST, self.home / "notes" / "lessons.md")
        self.name(apart)
        self.assertEqual([row["location"] for row in self.sources().values()], ["../../notes/lessons.md"])
        self.assertIn(f": {apart}; shop; 1 lesson\n", self.run_as(0, "files"))

    def test_no_lesson_is_read_by_two_ways(self) -> None:
        self.name(self.file)
        self.assertIn("files remove shop-lessons", self.name(self.file.parent, expected=1))
        self.run_as(0, "files", "remove", "shop-lessons")
        self.name(self.file.parent, "--name", "both")
        self.assertIn("files remove both", self.name(self.file, expected=1))
        self.assertIn("leave --name out", self.name(self.file.parent, "--name", "other", expected=1))
        self.assertIn("both is the name", self.name(self.put(FIRST, self.shop / "docs" / "lessons.md"), "--name", "Both", expected=1).replace("Both", "both"))


class TestRemove(FilesCase):
    def test_nothing_reads_it_any_more_and_nothing_is_lost(self) -> None:
        self.add("done", "[shop] sent the cake ^a1")
        self.name(self.file)
        rows = self.lessons()
        self.assertIn("files list", self.run_as(1, "files", "remove", "library"))
        self.run_as(0, "files", "remove", "shop-lessons")
        self.assertEqual((self.lessons(), self.accepted(self.file), lesson_places_file().exists(), self.file.exists()), (rows, False, False, True))
        self.put(FIRST + "- A newer figmoon\n  because: x · 2026-12-16 · used 0\n")
        for command in (fetch, ingest, update, check):  # none of them asks for a yes, or calls it a fault
            with self.subTest(command.__name__):
                self.run_as(0, "--kb", str(self.kb), command=command)
        self.assertNotIn("shop-lessons", self.run_as(0, "index"))
        self.assertEqual(self.lessons(), rows)
        self.assertIn("; taken out on ", self.run_as(0, "files"))
        self.run_as(1, "files", "remove", "shop-lessons")

    def test_to_read_it_again_a_person_is_asked_again(self) -> None:
        self.name(self.file)
        self.run_as(0, "files", "remove", "shop-lessons")
        self.name(self.file, expected=4, typed=None)
        self.assertIn("shop-lessons: 3 lessons in 1 file (2 in force, 1 overruled), 0 new", self.name(self.file))
        self.assertEqual(list(self.sources()), ["shop-lessons"])
        self.assertNotIn("taken out", self.run_as(0, "files"))

    def test_a_place_that_lost_its_yes_is_read_as_soon_as_there_is_a_new_one(self) -> None:
        self.name(self.file)
        take_back_one(self.file, lesson_fact(self.kb.resolve()))
        self.assertIn("NOT read: shop-lessons", self.run_as(5, "index"))
        self.assertIn("shop-lessons: 3 lessons in 1 file (2 in force, 1 overruled), 0 new", self.name(self.file))

    def test_the_yes_for_another_use_of_the_same_place_stays(self) -> None:
        self.name(self.file)
        remember(self.file, outside_fact(self.kb.resolve()))
        self.run_as(0, "files", "remove", "shop-lessons")
        self.assertTrue(is_trusted(self.file, outside_fact(self.kb.resolve())))


class TestThePrintedCommand(FilesCase):
    def printed(self, *args: str) -> list[str]:
        said = self.run_as(0, *args)
        return shlex.split(said.partition("all of them: uv run scripts/log.py ")[2].splitlines()[0])

    def test_it_asks_the_log_that_was_asked(self) -> None:
        other = self.tmp / "other wiki"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(other), "--name", "other", "--visibility", "private", command=init)
        (other / "log").mkdir()
        self.name(self.file, "--kb", str(other))
        self.add("done", "[shop] sent the cake ^a1")
        named, plain = self.printed("lessons", "zebra", "--kb", str(other)), self.printed("lessons", "zebra")
        self.assertEqual((named, plain), (["lessons", "--all", "--kb", str(other)], ["lessons", "--all"]))
        self.assertIn("quokkaweek", self.run_as(0, *named))
        self.assertNotIn("quokkaweek", self.run_as(0, *plain))

    def test_what_is_to_be_taken_out_is_taken_out_of_that_log(self) -> None:
        self.name(self.file, "--kb", str(self.kb))
        self.put(SECOND)
        for args, kb in ((("index", "--kb", str(self.kb)), str(self.kb)), (("index",), "@work")):
            words = shlex.split(self.run_as(0, *args).partition("uv run scripts/delete.py ")[2].splitlines()[0])
            self.assertEqual(words[-2:], ["--kb", kb])
        self.assertIn("would delete", self.run_as(0, *(word for word in words if word != "--apply"), command=delete))


class TestTheListForTheHook(FilesCase):
    def test_it_says_where_lessons_stand_and_none_of_their_words(self) -> None:
        self.add("lesson", "[shop] a day was short -> Try a quokkaweek first ^l1", "[shop] other -> Another figmoon ^l2")
        self.add("lesson", "[shop] other -> A third one (corrects: ^l2, by: person) ^l3", typed="y\n")
        self.add("todo", "[shop] ask about the plumdays ^t1", "[library] count the shelves ^t2")
        self.add("waiting", "[shop] the wrongbat answer ^w1")
        self.name(self.file)
        text = lesson_places_file().read_text(encoding="utf-8")
        for word in (*WORDS, "figmoon", "third", "shelves"):
            self.assertNotIn(word, text)
        found = self.listed()
        self.assertEqual((found.kb, found.log), (str(self.kb), str(self.kb / "log")))
        self.assertEqual(found.open, {"shop": {"todo": 1, "waiting": 1}, "library": {"todo": 1}})
        self.assertEqual({one.line_id: one.project for one in found.lines}, {"l1": "shop", "l3": "shop"})
        self.put(FIRST.replace("because: ", "because: [overruled by 0a1b2c] ") + SECOND)
        self.run_as(0, "index")
        self.assertEqual([one.line_id for one in self.listed().lines], ["l3"])  # the file says of the same lesson that it does not hold any more
        if os.name != "nt":
            self.assertEqual(lesson_places_file().stat().st_mode & 0o777, 0o600)

    def test_what_must_not_be_shown_is_named_by_its_id(self) -> None:
        self.put(FIRST + SECOND + "- Call the shop\n  because: 010-0000-1234 answers · 2026-12-14 · used 0\n")
        self.name(self.file, expected=5)
        self.assertEqual(self.listed().files[0].hidden, (lesson_id("Call the shop"),))
        ctx, key = load_kb_context(str(self.kb), sources="skip"), f"node:lesson.shop-lessons.{lesson_id('Count the plumdays twice')}"
        given = add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, row_key=key, verdict="refuted", reason="no longer so", by_person=True,
            expected_sha256=sha_of(ctx.dump_dir, key))
        self.assertTrue(given.ok, given)
        self.run_as(5, "index")
        self.assertEqual(self.listed().files[0].hidden, tuple(sorted((lesson_id("Call the shop"), lesson_id("Count the plumdays twice")))))

    def test_a_place_that_lost_its_yes_is_in_no_list(self) -> None:
        self.name(self.file)
        with mock.patch("gungye_wiki.adapters.lesson_places.is_trusted", return_value=False):
            self.run_as(0, "index")
        self.assertFalse(lesson_places_file().exists())

    def test_another_wiki_writes_no_list(self) -> None:
        """The hook speaks for the log of the user. What another private wiki reads is seen in that one alone."""
        other = self.tmp / "other"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(other), "--name", "other", "--visibility", "private", command=init)
        (other / "log").mkdir()
        self.name(self.file, "--kb", str(other))
        self.assertFalse(lesson_places_file().exists())
        self.assertEqual(self.sources(), {})

    def test_with_no_folder_of_settings_named_it_lies_beside_the_others_in_the_home_folder(self) -> None:
        with mock.patch.dict(os.environ):
            del os.environ["GUNGYE_WIKI_CONFIG_DIR"]
            for made in ("knowledge-bases.toml", "work-log.toml"):
                kept = self.home / ".config" / "gungye-wiki" / made
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.parent.chmod(0o700)
                kept.write_bytes((self.tmp / "settings" / made).read_bytes())
                kept.chmod(0o600)
            self.name(self.file)
            self.assertEqual(lesson_places_file(), self.home / ".config" / "gungye-wiki" / "lesson-places.json")
            self.assertTrue(lesson_places_file().is_file())
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [".config", "gungye-wiki"])

    def test_a_list_that_cannot_be_trusted_or_understood_is_none(self) -> None:
        self.name(self.file)
        file = lesson_places_file()
        good = file.read_text(encoding="utf-8")
        for text in ("", "[]", "{}", good.replace('"form": 1', '"form": 2'), good.replace('"files": [', '"files": [1,')):
            with self.subTest(text[:20]):
                file.write_text(text, encoding="utf-8")
                self.assertIsNone(read_lesson_places())
        file.write_text(good, encoding="utf-8")
        self.assertIsNotNone(read_lesson_places())
        if os.name != "nt":
            file.chmod(0o622)
            self.assertIsNone(read_lesson_places())

    def test_it_is_read_as_it_was_written(self) -> None:
        listed = LessonList(
            "/kb", "/kb/log", (ListedFiles("shop-lessons", "/shop/lessons.md", "shop", 3, ("0a1b2c",), ("/shop/.git",)),),
            (ListedLine("2026-12-14", "l1", "shop"),), {"shop": {"todo": 1}})
        self.assertEqual(from_json(as_json(listed)), listed)


if __name__ == "__main__":
    unittest.main()
