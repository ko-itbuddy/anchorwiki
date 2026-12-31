"""A lesson stands in the registered file alone: with the yes of a person its copies go from the log, what stood only there moves, other doubles are counted."""

from __future__ import annotations

import shlex
import unittest
from itertools import count
from unittest import mock

from gungye_wiki.adapters.vcs.trust import lesson_fact, remember, take_back_one
from gungye_wiki.application.review_uc import add_review_verdict, promote_row
from gungye_wiki.domain import lesson_doubles
from gungye_wiki.domain.lesson_doubles import Double, Doubles, doubles, only_in_the_line, twins
from gungye_wiki.domain.lesson_files import Lesson, lesson_id, read_lessons
from scripts import _log_doubles, check, delete, log, restore
from scripts._wiring import load_kb_context
from tests.test_log_files import FIRST, SECOND, FilesCase

QUOKKA, PLUM = (lesson_id(says) for says in ("Try a quokkaweek first", "Count the plumdays twice"))
COPY = "[shop] the refund day was wrongbat -> Try a  quokkaweek first (files: src/refund.py) ^l1"  # says all that FIRST says
MORE = "[shop] nobody looked at the barnmoon -> Count the plumdays twice ^l2"
LINE = {"day": "2026-12-14", "learned_on": "2026-12-14", "line_id": "l1", "project": "shop", "happened": "the refund day was wrongbat",
        "next_time": "Try a quokkaweek first", "files": "src/refund.py", "by": "agent"}


def the_lesson(text: str = FIRST, project: str = "shop") -> Lesson:
    return read_lessons(text.encode("utf-8"), place="lessons.md", project=project).lessons[0]


class TestWhichAreDoubles(unittest.TestCase):
    def test_what_a_line_says_more_is_named(self) -> None:
        self.assertEqual(only_in_the_line(LINE, the_lesson()), ())
        for change, named in (
                ({"next_time": "Try a quokkaweek at once"}, "other words"), ({"happened": "the refund day was late"}, "its reason"),
                ({"files": "src/refund.py, src/days.py"}, "files"), ({"applies_when": "a feast"}, "when"), ({"applies_when": "Try a feast"}, "when"),
                ({"learned_on": "2026-12-01"}, "its day"), ({"by": "person"}, "by: person"), ({"check_on": "2027-01-01"}, "check_on"),
                ({"ticket": "SHOP-1"}, "ticket"), ({"corrected_by": "log.2026-12-15.l9"}, "corrected_by")):
            with self.subTest(change):
                self.assertEqual(only_in_the_line({**LINE, **change}, the_lesson()), (named,))
        self.assertEqual(only_in_the_line(LINE, the_lesson(), {"a review"}), ("a review",))
        for filled_in in ({"applies_when": "shop"}, {"applies_when": "Try a quokkaw"}, {"day": "2026-12-16", "learned_on": "2026-12-16"}):
            with self.subTest(filled_in):  # by the program that copied it
                self.assertEqual(only_in_the_line({**LINE, **filled_in}, the_lesson()), ())
        users = the_lesson(FIRST.replace("used 1", "used 1 · user"))
        self.assertEqual(only_in_the_line({**LINE, "by": "person"}, users), ())
        self.assertEqual(only_in_the_line({**LINE, "applies_when": "refund, wrongbat"}, users), ())
        self.assertEqual(only_in_the_line({**LINE, "happened": "the refund day was wrong"}, users), ("its reason",))  # no part of a word

    def test_one_of_another_project_is_its_double_only_when_it_tells_of_the_same_event(self) -> None:
        other = {**LINE, "happened": "nobody looked"}
        for project, found in (("shop", {"a": "x", "b": "x"}), ("", {"a": "x", "b": "x"}), ("library", {"a": "x"})):
            with self.subTest(project):
                self.assertEqual(twins({"a": LINE, "b": other}, {"x": the_lesson(project=project)}), found)
        self.assertEqual(twins({"a": LINE}, {"x": the_lesson(project="library"), "y": the_lesson()}), {"a": "y"})
        for says, found in ((" Try  a quokkaweek first ", {"a": "x"}), ("Try a quokkaweek", {}), ("", {})):
            with self.subTest(says):
                self.assertEqual(twins({"a": {**LINE, "next_time": says}}, {"x": the_lesson()}), found)
        wrong = the_lesson(FIRST.replace("because: ", "because: [overruled by 0a1b2c] "))
        self.assertEqual(twins({"a": LINE}, {"x": wrong, "y": the_lesson()}), {"a": "y"})  # the one in force counts

    def test_nearly_the_same_is_a_double_and_two_that_do_not_hold_are_none(self) -> None:
        near = {**LINE, "next_time": "Try a quokkaweek at first"}
        self.assertEqual(doubles({"a": LINE, "b": near, "c": {**LINE, "next_time": "Read the pearlist"}}, {"x": the_lesson()}).found,
                         (Double("a", "x", True), Double("b", "x", False)))
        wrong = {"x": the_lesson(FIRST.replace("because: ", "because: [overruled by 0a1b2c] "))}
        self.assertEqual(doubles({"a": LINE}, wrong).found, (Double("a", "x", True),))
        self.assertEqual(doubles({"a": {**LINE, "corrected_by": "z"}, "b": near}, wrong).found, ())
        self.assertEqual(doubles({"a": {**LINE, "next_time": ""}}, {"x": the_lesson()}), Doubles())

    def test_the_comparing_ends_and_says_so(self) -> None:
        near = {f"b{number}": {**LINE, "next_time": "Try a quokkaweek at first"} for number in range(5)}
        with mock.patch.object(lesson_doubles, "MOST_COMPARED", 3):
            found = doubles(near, {"x": the_lesson()})
        self.assertEqual((len(found.found), found.all_compared, found.count), (3, False, "at least 3"))
        self.assertEqual((doubles(near, {"x": the_lesson()}).count, Doubles().count), ("5", ""))


class DoublesCase(FilesCase):
    def setUp(self) -> None:
        super().setUp()
        self.put(FIRST + SECOND)

    def asked(self, *args: str) -> str:
        return self.run_as(0, "lessons", *args)

    def lines(self) -> set[str]:
        return {node["id"].rpartition(".")[2] for node in self.rows().table("node") if node["id"].startswith("log.")}

    def projects(self) -> set[str]:
        return {n["id"].removeprefix("project.") for n in self.rows().table("node") if n["type"] == "project"}

    def kept(self, number: int = 1) -> dict[str, bytes]:
        """The days as they were before lines went."""
        return {one.name: one.read_bytes() for one in (self.kb / ".state" / f"log-before-{number}").glob("*.md")}

    def command_in(self, said: str, script: str) -> list[str]:
        """The arguments of the first printed command of this script, as a shell takes them."""
        self.assertIn(f"uv run scripts/{script} ", said)
        return shlex.split(said.partition(f"uv run scripts/{script} ")[2].splitlines()[0].partition(" names them side by side")[0])


class TestExactCopies(DoublesCase):
    def test_one_goes_with_the_yes_to_the_place_text_and_row(self) -> None:
        self.add("done", "[shop] sent the cake ^a1")
        without = self.day.read_bytes()
        self.add("lesson", COPY)
        text, file = self.day.read_bytes(), self.file.read_bytes()
        question, _, after = self.name(self.file).partition("[y/N]")
        for told in ("일지에서 교훈 1줄(", "1 line with lessons (", " goes from the log; the days as they were are kept in .state of the wiki (2026-12-14: 1)",
                     "1 line only says what stands in the file already:\n  2026-12-14.md:", "(^l1) - [shop] the refund day was wrongbat -> Try a quokkaweek first (files: src/refund.py"):
            self.assertIn(told, question)
        self.assertIn("ok log files: 1 line (", after)
        self.assertIn("went from the log, their lessons stand in shop-lessons; the days as they were: ", after)
        self.assertNotIn("open doubles", after)
        self.assertEqual((self.lines(), self.file.read_bytes(), self.kept()), ({"a1"}, file, {self.day.name: text}))
        self.assertEqual([row for row in self.day.read_text(encoding="utf-8").splitlines() if row not in without.decode("utf-8").splitlines()], ["## 교훈"])
        self.assertEqual(self.asked("quokkaweek").count("quokkaweek"), 1)
        self.assertIn("node:log.2026-12-14.l1", self.run_as(0, "--list", "--kb", str(self.kb), command=delete))
        self.assertIn("nothing to change", self.run_as(0, "index"))
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_a_copy_under_another_name_of_the_project_goes_too_and_that_is_said(self) -> None:
        self.add("lesson", COPY.replace("[shop]", "[old-shop]"))
        question = self.name(self.file).partition("[y/N]")[0]
        self.assertIn("from now on they are lessons of shop: old-shop 1", question)
        self.assertEqual(self.lines(), set())

    def test_a_project_whose_last_line_went_goes_too_and_comes_back_with_its_next_line(self) -> None:
        """Its row cites a line of the log."""
        self.add("done", "[library] counted the shelves ^a1")
        self.add("lesson", COPY)
        self.name(self.file)
        self.assertEqual(self.projects(), {"library"})
        self.run_as(0, "--kb", str(self.kb), command=check)
        self.add("done", "[shop] sent the cake ^a2")
        self.assertEqual(self.projects(), {"library", "shop"})
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_many_copies_are_counted_by_day_and_not_listed(self) -> None:
        many = [f"figmoon {number} fell -> Tie figmoon {number}" for number in range(12)]
        self.put("".join(f"- {one.split(' -> ')[1]}\n  because: {one.split(' -> ')[0]} · 2026-12-14 · used 0\n" for one in many))
        self.add("lesson", *(f"[shop] {one}" for one in many))
        question = self.name(self.file).partition("[y/N]")[0]
        self.assertIn("12 lines only say what stands in the file already.", question)
        self.assertIn("(2026-12-14: 12)", question)
        self.assertNotIn("figmoon", question)
        self.assertEqual(self.lines(), set())

    def test_a_second_run_finds_nothing_and_writes_nothing(self) -> None:
        self.add("lesson", COPY)
        self.name(self.file)
        before = {name: data for name, data in self.everything().items() if name.endswith(".sql")}
        for args in (("index",), ("files", "add", str(self.file), "--project", "shop"), ("lessons", "quokkaweek")):
            with self.subTest(args[0]):
                said = self.run_as(0, *args)
                for word in ("open doubles", "delete.py", "not in this answer", "row(s) written"):
                    self.assertNotIn(word, said)
        self.assertEqual({name: data for name, data in self.everything().items() if name.endswith(".sql")}, before)

    def test_without_a_yes_nothing_goes(self) -> None:
        self.add("lesson", COPY)
        text = self.day.read_bytes()
        self.assertIn("(^l1)", self.name(self.file, expected=4, typed="n\n"))
        self.assertNotIn("(^l1)", self.name(self.file, expected=4, typed=None))  # nobody is there who could say it
        self.assertEqual((self.lines(), self.day.read_bytes()), ({"l1"}, text))

    def test_a_yes_from_before_did_not_name_the_lines(self) -> None:
        self.add("lesson", COPY)
        remember(self.file, lesson_fact(self.kb.resolve()))
        out = self.name(self.file, typed=None)
        self.assertEqual(self.lines(), {"l1"})
        self.assertIn("open doubles: 1.", out)
        self.assertIn("1 line of them says nothing more than shop-lessons. One yes of the user", out)
        again = self.command_in(out, "log.py")
        self.assertIn("(^l1)", self.run_as(0, *again, typed="n\n"))
        self.assertEqual(self.lines(), {"l1"})
        self.assertIn("went from the log", self.run_as(0, *again, typed="y\n"))
        self.assertEqual(self.lines(), set())
        self.assertNotIn("open doubles", self.run_as(0, "index"))

    def test_only_what_the_person_saw_goes(self) -> None:
        self.add("lesson", COPY)

        def meanwhile(question: str) -> bool:
            self.assertIn("(^l1)", question)
            self.put(FIRST.replace("wrongbat", "right after all") + SECOND)
            return True

        with mock.patch.object(log, "_agrees", meanwhile):
            out = self.name(self.file)
        self.assertEqual(self.lines(), {"l1"})
        self.assertIn("Only the line says: its reason.", out)

    def test_a_stop_in_the_middle_loses_neither(self) -> None:
        self.add("lesson", COPY)
        file = self.file.read_bytes()
        for place, name, call, left in (
                (log, "_keep_source", 1, {"l1"}), (log, "_index_lessons", 2, {"l1"}), (_log_doubles, "take_lines_out", 1, {"l1"}),
                (log, "_index_lessons", 3, set())):
            real, calls = getattr(place, name), count(1)

            def stops(*args, **given):
                if next(calls) == call:
                    raise KeyboardInterrupt
                return real(*args, **given)

            with self.subTest(name, call=call):
                take_back_one(self.file, lesson_fact(self.kb.resolve()))  # so that a person is asked each time
                with mock.patch.object(place, name, stops), self.assertRaises(KeyboardInterrupt):
                    self.name(self.file)
                self.assertEqual((self.lines(), self.file.read_bytes()), (left, file))
        self.assertIn(f"lesson.shop-lessons.{QUOKKA}", self.lessons())
        self.assertNotIn("open doubles", self.run_as(0, "index"))
        self.assertEqual(self.asked("quokkaweek").count("quokkaweek"), 1)

    def test_a_row_that_a_stop_left_behind_is_named_with_the_command(self) -> None:
        self.add("lesson", COPY)
        with mock.patch.object(_log_doubles, "delete_rows", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.name(self.file)
        out = self.run_as(0, "index")
        self.assertIn("note log.2026-12-14.l1: its line is not in the log any more.", out)
        self.run_as(0, *(word if word != "TEXT" else "it stands in the file" for word in self.command_in(out, "delete.py")), command=delete)
        self.assertEqual(self.lines(), set())

    def test_the_file_is_taken_out_and_the_lines_that_were_deleted_for_it_are_named(self) -> None:
        self.add("lesson", COPY)
        remember(self.file, lesson_fact(self.kb.resolve()))
        self.run_as(0, *self.command_in(self.name(self.file, typed=None), "delete.py"), command=delete)
        out = self.run_as(0, "files", "remove", "shop-lessons")
        self.assertIn("1 line of the log had been deleted, because the same lesson stands there.", out)
        self.run_as(0, *self.command_in(out, "restore.py"), command=restore)
        self.assertIn("quokkaweek", self.asked("quokkaweek"))

    def test_the_lines_that_the_registration_took_out_are_named_and_the_printed_way_back_works(self) -> None:
        self.add("lesson", COPY)
        self.assertIn("1 line (", self.name(self.file).partition("ok log files: ")[2])
        self.assertEqual(self.lines(), set())
        out = self.run_as(0, "files", "remove", "shop-lessons")
        self.assertIn("note 1 line went out of the days of the log when this file was registered", out)
        [kept] = (self.kb / ".state").glob("log-before-*/2026-12-14.md")
        self.assertIn("2026-12-14.md: ^l1\n", out)
        self.day.write_bytes(kept.read_bytes())
        self.run_as(0, *self.command_in(out, "restore.py"), command=restore)
        self.assertEqual(self.lines(), {"l1"})
        self.assertIn("quokkaweek", self.asked("quokkaweek"))
        self.assertIn("ok log index: 1 line(s) in, 0 left out", self.run_as(0, "index"))

    def test_where_the_days_as_they_were_are_not_on_this_computer_git_has_them(self) -> None:
        self.add("lesson", COPY)
        self.name(self.file)
        [kept] = (self.kb / ".state").glob("log-before-*/2026-12-14.md")
        kept.unlink()
        out = self.run_as(0, "files", "remove", "shop-lessons")
        self.assertIn("The git history of the log has the days as they were.", out)
        self.assertIn("restore.py node:log.2026-12-14.l1 ", out)


class TestWhatStoodOnlyInTheLog(DoublesCase):
    """It moves into the file with the same yes; nothing of it is dropped."""

    def test_it_stands_in_the_file_with_its_day_and_its_keys(self) -> None:
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon (when: opening, files: src/a.py) ^l3", "[library] it was far -> Look at the shelfmap ^l4")
        self.add("lesson", "[shop] it was mine -> Ask me about the owlbox (by: person) ^l5", typed="y\n")
        question, _, after = self.name(self.file).partition("[y/N]")
        moved = "- Weigh the figmoon\n  because: it was heavy. files: src/a.py. when: opening · 2026-12-14 · used 0\n"
        mine = "- Ask me about the owlbox\n  because: it was mine · 2026-12-14 · used 0 · user\n"
        self.assertIn("2 lessons that stood only in the log move into this file:", question)
        for row in (*moved.splitlines(), *mine.splitlines()):
            self.assertIn(f"  {row}\n", question)
        self.assertNotIn("shelfmap", question)
        self.assertIn("2 lessons moved from the log into ", after)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "# Lessons\n\n" + FIRST + SECOND + moved + mine)
        self.assertEqual(self.lines(), {"l4"})
        self.assertIn("4 lessons in 1 file", self.run_as(0, "index"))
        self.assertIn("Weigh the figmoon", self.asked("--files", "src/a.py"))

    def test_a_push_brings_it_to_others_and_the_question_says_so(self) -> None:
        self.git(self.shop, "remote", "add", "team", "https://git.example.invalid/shop.git")
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon ^l3")
        self.assertIn("1 lesson that stood only in the log moves into this file, and will go to that repository with a push:", self.name(self.file, expected=4, typed="n\n"))
        self.assertEqual((self.lines(), "figmoon" in self.file.read_text(encoding="utf-8")), ({"l3"}, False))

    def test_what_a_file_has_no_place_for_stays_and_is_named_with_the_reason(self) -> None:
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon (ticket: SHOP-1) ^l3", f"[shop] it was long -> Weigh {'the figmoon ' * 30}^l4",
                 "[shop] it was near -> Weigh the owlbox ^l5", "[shop] it was not -> Weigh the owlbox twice (corrects: ^l5) ^l6")
        text = self.day.read_bytes()
        question = self.name(self.file).partition("[y/N]")[0]
        self.assertIn("(^l3): a file has no place for its ticket\n", question)
        self.assertIn("(^l4): the sentence and the reason have at most 300 letters each\n", question)
        self.assertIn("(^l5): a file has no place for what is tied to it: corrects\n", question)
        self.assertEqual((self.lines(), self.day.read_bytes()), ({"l3", "l4", "l5", "l6"}, text))

    def test_a_line_that_was_changed_meanwhile_stays(self) -> None:
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon ^l3")

        def meanwhile(_: str) -> bool:
            self.day.write_text(self.day.read_text(encoding="utf-8").replace("it was heavy", "it was very heavy"), encoding="utf-8")
            return True

        with mock.patch.object(log, "_agrees", meanwhile):
            self.name(self.file)
        self.assertIn("it was very heavy", self.day.read_text(encoding="utf-8"))
        self.assertIn("- Weigh the figmoon\n", self.file.read_text(encoding="utf-8"))
        self.assertIn("Only the line says: its reason.", self.run_as(0, "index"))


class TestALongLine(DoublesCase):
    def test_what_was_done_in_many_words_is_stored_with_one_note(self) -> None:
        long = "word " * 80
        for kind, text, told in (("done", long, True), ("decision", f"{long}(why: x)", True), ("done", "sent the cake", False), ("todo", long, False)):
            with self.subTest(kind, told=told):
                out = self.add(kind, f"[shop] {text}")
                self.assertEqual("has 399 letters, more than 300. The log says in a sentence" in out, told)
                self.assertIn("ok log add: 1 line in ", out)


class TestOpenWork(DoublesCase):
    def test_one_with_a_further_reason_stays_and_both_are_shown_and_counted(self) -> None:
        self.add("lesson", MORE)
        out = self.name(self.file)
        self.assertNotIn("(^l2)", out.partition("[y/N]")[0])
        self.assertIn("open doubles: 1.", out)
        self.assertIn("(^l2) [shop] nobody looked at the barnmoon -> Count the plumdays twice\n   "
                      f"shop-lessons lessons.md:5 ({PLUM})\n", out)
        self.assertIn("Only the line says: its reason.", out)
        self.assertEqual(self.lines(), {"l2"})
        said = self.asked("plumdays")
        self.assertIn("2 of 3 lessons in 2 files fit this work", said)
        self.assertIn("open doubles: 1.", said)
        checked = self.run_as(0, "--kb", str(self.kb), command=check)
        self.assertIn("NOTE open doubles: 1.", checked)
        self.run_as(0, *self.command_in(checked, "log.py"))
        self.run_as(0, *self.command_in(out, "delete.py"), command=delete)
        for told in (self.asked("plumdays"), self.run_as(0, "index"), self.run_as(0, "--kb", str(self.kb), command=check)):
            self.assertNotIn("open doubles", told)

    def test_nearly_the_same_is_merged_by_the_command_that_is_named(self) -> None:
        self.name(self.file)
        self.day.parent.mkdir(parents=True, exist_ok=True)
        self.day.write_text(f"# {self.day.stem}\n\n## 교훈\n- [shop] the refund day was wrongbat -> Try a quokkaweek at first (by: agent) ^l3\n", encoding="utf-8")
        out = self.run_as(0, "index")
        self.assertIn("Nearly the same words.", out)
        merge, take_out = self.command_in(out, "log.py"), self.command_in(out, "delete.py")
        self.assertEqual(merge[merge.index("--corrects") + 1], QUOKKA)
        merge[1:3] = ["the refund day was wrongbat, twice", "Try a quokkaweek at the very first"]
        self.assertIn("written to", self.run_as(0, *merge))  # the line that is made one with it does not stand in the way
        self.assertIn("[overruled by ", self.file.read_text(encoding="utf-8"))
        self.run_as(0, *take_out, command=delete)
        self.assertNotIn("open doubles", self.run_as(0, "index"))
        self.assertEqual(self.asked("quokkaweek").count("quokkaweek"), 1)

    def test_a_new_copy_in_a_day_is_named_with_its_place_in_the_file(self) -> None:
        self.name(self.file)
        self.day.parent.mkdir(parents=True, exist_ok=True)
        self.day.write_text(f"# {self.day.stem}\n\n## 교훈\n- {COPY}\n", encoding="utf-8")
        out = self.run_as(0, "index")
        self.assertIn("open doubles: 1.", out)
        self.assertIn(f"1. 2026-12-14.md:4 (^l1) [shop] the refund day was wrongbat -> Try a  quokkaweek first\n   shop-lessons lessons.md:3 ({QUOKKA})\n", out)
        self.assertEqual(self.lines(), {"l1"})

    def test_what_a_person_wrote_or_reviewed_is_never_only_a_copy(self) -> None:
        self.add("lesson", COPY.replace(") ^l1", ", by: person) ^l1"), typed="y\n")
        out = self.name(self.file)
        self.assertNotIn("(^l1)", out.partition("[y/N]")[0])
        self.assertIn("Only the line says: by: person.", out)
        self.assertEqual(self.lines(), {"l1"})

    def test_neither_of_two_holds_when_one_of_them_is_overruled(self) -> None:
        self.add("lesson", MORE)
        self.put(FIRST + SECOND.replace("because: ", f"because: [overruled by {QUOKKA}] "))
        self.name(self.file)
        out = self.asked("--all")
        self.assertNotIn("plumdays", out)
        self.assertIn(f"NOT in force: overruled by {QUOKKA}", self.asked("--id", "l2"))

    def test_the_line_stays_as_it_is_when_the_file_says_something_else(self) -> None:
        self.add("lesson", MORE)
        self.name(self.file)
        text, before = self.day.read_bytes(), [n for n in self.rows().table("node") if n["id"].startswith("log.")]
        self.put(FIRST + SECOND.replace("Count the plumdays twice", "Look at the calendar"))
        self.assertNotIn("open doubles", self.run_as(0, "index"))
        self.assertEqual((self.day.read_bytes(), [n for n in self.rows().table("node") if n["id"].startswith("log.")]), (text, before))


class TestCheckAfterRemove(DoublesCase):
    def confirm(self, sentence_id: str) -> None:
        ctx, key = load_kb_context(str(self.kb), sources="skip"), f"node:lesson.shop-lessons.{sentence_id}"
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, row_key=key, verdict="pass", reason="read it", by_person=True).ok)
        self.assertTrue(promote_row(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.check_rows, key).ok)
        self.run_as(0, "index")  # and the search database with it

    def test_lessons_of_a_file_that_was_taken_out_fail_nothing_and_are_counted(self) -> None:
        self.add("done", "[shop] sent the cake ^a1")
        self.name(self.file)
        self.confirm(QUOKKA)
        self.assertNotIn("no longer read", self.run_as(0, "--kb", str(self.kb), command=check))
        self.run_as(0, "files", "remove", "shop-lessons")
        for there in (True, False):
            with self.subTest(there=there):
                out = self.run_as(0, "--kb", str(self.kb), command=check)
                self.assertIn("NOTE 2 lessons of a file that is no longer read (shop-lessons)", out)
                self.assertNotIn("was not checked", out)
                self.file.unlink(missing_ok=True)

    def test_a_file_that_is_only_away_is_missed(self) -> None:
        self.add("done", "[shop] sent the cake ^a1")
        self.name(self.file)
        self.confirm(QUOKKA)
        self.file.unlink()
        out = self.run_as(1, "--kb", str(self.kb), command=check)
        self.assertIn("source 'shop-lessons' was not checked", out)
        self.assertNotIn("no longer read", out)


if __name__ == "__main__":
    unittest.main()
