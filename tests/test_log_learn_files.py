"""`log.py learn` and `add` with a registered file of lessons: a lesson is written into the file of its project and nowhere else, and is found at once."""

from __future__ import annotations

import os
import shlex
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.application.review_uc import add_review_verdict
from gungye_wiki.domain.lesson_files import MOST_SAID, lesson_id, read_lessons
from scripts import check, delete, log
from scripts._wiring import load_kb_context
from tests.test_log_files import FIRST, OLD, SECOND, FilesCase
from tests.test_log_write import DAY

TODAY = date(2026, 12, 20)
QUOKKA, PLUM, MONTHS = (lesson_id(said) for said in ("Try a quokkaweek first", "Count the plumdays twice", "Cut the months in shop time"))
OWL = lesson_id("Count the owls")
OWLS = "- Count the owls\n  because: two were lost. files: src/owl.py. when: before the count · 2026-12-20 · used 0\n"


class LearnCase(FilesCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(log, "_today", lambda _: TODAY))
        self.name(self.file)

    def learn(self, happened: str = "two were lost", then: str = "Count the owls", *more: str, project: str = "shop", expected: int = 0) -> str:
        return self.run_as(expected, "learn", happened, then, "--project", project, "--when", "before the count", *more)

    def asked(self, *args: str, expected: int = 0) -> str:
        return self.run_as(expected, "lessons", *args)

    def text(self, file: Path | None = None) -> str:
        return (file or self.file).read_bytes().decode("utf-8")

    def days(self) -> str:
        return "".join(day.read_text(encoding="utf-8") for day in sorted((self.kb / "log").glob("*.md")))


class TestLearn(LearnCase):
    def test_two_lines_in_the_file_and_not_one_in_a_day(self) -> None:
        before = self.text()
        out = self.learn("two were lost", "Count the owls", "--files", "src/owl.py")
        self.assertEqual((self.text(), self.days()), (before + OWLS, ""))
        self.assertRegex(out, rf"^ok log learn: {OWL} written to \S+lessons\.md:9, found from now on, 미확인\. To take it out, delete these two lines\.\n$")
        self.assertIn(OWLS, self.asked("--files", "src/owl.py"))
        self.assertNotIn("WARN", self.asked("owls"))
        row = self.lessons()[f"lesson.shop-lessons.{OWL}"]
        self.assertEqual((row["confidence"], row["label"]), ("heuristic", f"lesson {OWL}"))
        for file, data in self.everything().items():
            if file.endswith(".sql"):
                self.assertNotIn(b"owls", data, file)
        self.assertIn("0 new", self.run_as(0, "index"))
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_who_names_no_file_is_told_what_that_means(self) -> None:
        self.assertIn("`lessons --files` will not find it", self.learn())

    def test_nearly_the_same_is_counted_up_and_no_other_byte_changes(self) -> None:
        self.learn()
        before = self.text()
        out = self.learn("two were lost", "Count the owls.")
        self.assertIn(f"nothing stored, {OWL} says nearly the same", out)
        self.assertIn("lessons.md:9); used 1 now", out)
        self.assertEqual(self.text(), before.replace("2026-12-20 · used 0", "2026-12-20 · used 1"))
        self.assertIn("used 2 now", self.learn())
        self.assertIn("0 new", self.run_as(0, "index"))

    def test_a_lesson_for_every_project_that_says_it_counts_too(self) -> None:
        everywhere = self.put(OWLS, self.shop / "shared" / "lessons.md")
        self.name(everywhere, project="all")
        before = self.text()
        for project in ("shop", "library", "all"):
            self.assertIn("nothing stored", self.learn(project=project))
        self.assertIn("used 3\n", self.text(everywhere))
        self.assertEqual((self.text(), self.days()), (before, ""))
        self.learn("the shelf fell", "Tie the shelfbats", project="all")
        self.assertIn("Tie the shelfbats", self.text(everywhere))
        self.assertIn("stored in 2026-12-20.md", self.learn("the shelf bent", "Prop the shelfbats", project="library"))

    def test_what_a_day_says_already_is_named(self) -> None:
        self.add("lesson", "[shop] two were lost -> Count the owls ^l1")
        before = self.text()
        self.assertIn("nothing stored, ^l1 says nearly the same (2026-12-14.md:4)", self.learn())
        self.assertEqual(self.text(), before)

    def test_what_was_taken_out_or_refuted_does_not_come_back(self) -> None:
        self.run_as(0, f"node:lesson.shop-lessons.{QUOKKA}", "--reason", "not ours", "--apply", "--kb", str(self.kb), command=delete)
        ctx, key = load_kb_context(str(self.kb), sources="skip"), f"node:lesson.shop-lessons.{PLUM}"
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, row_key=key, verdict="refuted", reason="no longer so", by_person=True).ok)
        before = self.text()
        for happened, then in (("the refund day was wrongbat", "Try a quokkaweek first"), ("a feast fell on a pearnight", "Count the plumdays twice")):
            self.assertIn("it was taken out or refuted", self.learn(happened, then))
        self.assertEqual(self.text(), before)
        self.put(SECOND)  # whoever deleted the row may have taken the lesson out of the file too
        self.assertIn("it was taken out or refuted", self.learn("another day was wrongbat", "Try a quokkaweek first"))
        self.assertEqual((self.text(), self.days()), ("# Lessons\n\n" + SECOND, ""))

    def test_values_personal_data_and_what_would_be_read_as_something_else_are_refused(self) -> None:
        before = self.text()
        for bad in ("password = 'hunter22x'", "010-2345-6789", "someone@shop.co.kr", "x" * (MOST_SAID + 1)):
            for given in ((bad, "Count the owls"), ("two were lost", bad)):
                with self.subTest(given=given):
                    self.assertNotIn(bad[-9:], self.learn(*given, expected=1))
        for bad in ("[overruled by 0a1b2c] x", "done. files: a.py"):
            with self.subTest(bad):
                self.assertIn("would be read as something else", self.learn(bad, expected=1))
        self.assertEqual((self.text(), self.days()), (before, ""))


class TestWhereItGoes(LearnCase):
    def test_a_folder_of_months_gets_the_file_of_this_month(self) -> None:
        self.run_as(0, "files", "remove", "shop-lessons")
        folder = self.shop / "months"
        old = self.put(FIRST, folder / "2026-11.md")
        self.name(folder, "--name", "months")
        out = self.learn("it was wrong", "Count the owls", "--corrects", QUOKKA)
        self.assertIn("2026-12.md:3", out)
        self.assertEqual(self.text(folder / "2026-12.md"), "# Lessons\n\n" + OWLS.replace("two were lost. files: src/owl.py", "it was wrong"))
        self.assertIn(f"because: [overruled by {OWL}] the refund day", self.text(old))
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["2026-11.md", "2026-12.md"])
        self.assertIn("1 more was overruled", self.asked("--all"))

    def test_line_ends_the_mode_and_a_last_line_without_an_end_stay(self) -> None:
        self.file.write_bytes(FIRST.rstrip("\n").replace("\n", "\r\n").encode("utf-8"))
        if os.name != "nt":
            self.file.chmod(0o640)
        self.learn("two were lost", "Count the owls", "--files", "src/owl.py")
        self.assertEqual(self.file.read_bytes(), (FIRST + OWLS.rstrip("\n")).replace("\n", "\r\n").encode("utf-8"))
        if os.name != "nt":
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o640)

    def test_a_file_that_is_away_loses_no_lesson(self) -> None:
        self.file.rename(self.file.with_suffix(".away"))
        out = self.learn()
        self.assertIn("NOT read: ", out)
        self.assertIn("the lesson goes into the day instead", out)
        self.assertIn("[shop] two were lost -> Count the owls (when: before the count, by: agent", self.days())
        self.assertFalse(self.file.exists())

    def test_what_somebody_writes_meanwhile_stays(self) -> None:
        real, times = LocalFS.exchange_bytes, []

        def slow(fs: LocalFS, path: str, before: bytes, after: bytes) -> bool:
            if path.endswith("lessons.md"):
                if not times:
                    self.put(FIRST + "- Weigh the figmoon\n  because: x · 2026-12-19 · used 0\n")
                times.append(path)
            return real(fs, path, before, after)

        with mock.patch.object(LocalFS, "exchange_bytes", slow):
            self.learn("two were lost", "Count the owls", "--files", "src/owl.py")
        self.assertEqual((len(times), self.text()), (2, "# Lessons\n\n" + FIRST + "- Weigh the figmoon\n  because: x · 2026-12-19 · used 0\n" + OWLS))
        with mock.patch.object(LocalFS, "exchange_bytes", lambda fs, path, before, after: not path.endswith("lessons.md") and real(fs, path, before, after)):
            self.assertIn("nothing was added", self.learn("the shelf fell", "Tie the shelfbats", expected=1))
        self.assertNotIn("shelfbats", self.text())

    def test_an_old_lesson_that_cannot_be_marked_is_told(self) -> None:
        """The new one is in the file of this month, and the old one in that of another one is changed again and again."""
        self.run_as(0, "files", "remove", "shop-lessons")
        folder = self.shop / "months"
        self.put(FIRST, folder / "2026-11.md")
        self.name(folder, "--name", "months")
        real = LocalFS.exchange_bytes
        with mock.patch.object(LocalFS, "exchange_bytes", lambda fs, path, before, after: not path.endswith("2026-11.md") and real(fs, path, before, after)):
            self.assertIn(f"{OWL} was written, but", self.learn("it was wrong", "Count the owls", "--corrects", QUOKKA, expected=1))
        out = self.learn("it was wrong", "Count the owls", "--corrects", QUOKKA)
        self.assertIn(f"holds in place of {QUOKKA}, found from now on", out)
        self.assertIn(f"[overruled by {OWL}]", self.text(folder / "2026-11.md"))
        self.assertEqual(self.text(folder / "2026-12.md").count("owls"), 1)

    @unittest.skipIf(os.name == "nt", "needs a right that Windows gives to few")
    def test_a_link_that_took_the_place_of_the_file_is_not_followed(self) -> None:
        other = self.put(FIRST, self.tmp / "other" / "lessons.md")
        self.file.unlink()
        self.file.symlink_to(other)
        self.assertIn("it is a link", self.learn())
        self.assertNotIn("owls", self.text(other))


class TestCorrects(LearnCase):
    def test_the_old_one_is_marked_and_not_shown_any_more(self) -> None:
        out = self.learn("a week was not enough", "Count the owls", "--corrects", QUOKKA)
        self.assertIn(f"{QUOKKA} is marked there as [overruled by {OWL}]", out)
        found = {one.id: one.overruled_by for one in read_lessons(self.file.read_bytes()).lessons}
        self.assertEqual(found, {QUOKKA: (OWL,), PLUM: (), MONTHS: (PLUM,), OWL: ()})
        self.assertNotIn("quokkaweek", self.asked("--all"))
        self.assertIn(f"NOT in force: overruled by {OWL}", self.asked("--id", QUOKKA))
        self.assertIn(f"it was overruled by {OWL}", self.learn("the refund day was wrongbat", "Try a quokkaweek first"))
        self.assertIn(f"it was overruled by {OWL}", self.learn("the refund day was wrongbat", "Try a quokkaweek first", "--corrects", OWL))  # no circle
        self.assertIn(OWL, self.asked("owls"))

    def test_one_that_stands_there_takes_the_place_of_another(self) -> None:
        self.learn()
        out = self.learn("two were lost", "Count the owls", "--corrects", QUOKKA)
        self.assertIn(f"{OWL} stands in ", out)
        self.assertEqual(self.text().count("Count the owls"), 1)
        self.assertNotIn("quokkaweek", self.asked("--all"))

    def test_the_id_of_its_double_in_a_day_means_the_lesson_of_the_file(self) -> None:
        self.add("lesson", "[shop] the refund day was wrongbat -> Try a quokkaweek first ^l1")
        day = self.days()
        self.assertIn("written to", self.learn("the refund day was wrongbat", "Try a quokkaweek at first", "--corrects", "l1"))
        self.assertIn("[overruled by ", self.text().partition("wrongbat")[0])
        self.assertEqual(self.days(), day)
        self.assertNotIn("quokkaweek first", self.asked("quokkaweek"))

    def test_a_double_of_the_wrong_one_does_not_stand_in_the_way(self) -> None:
        self.add("lesson", "[shop] the refund day was wrongbat -> Try a quokkaweek first ^l1")
        self.assertIn("written to", self.learn("the refund day was wrongbat", "Try a quokkaweek at first", "--corrects", QUOKKA))

    def test_a_line_of_a_day_is_corrected_in_a_day_and_only_proposed(self) -> None:
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon ^l1")
        before = self.text()
        self.assertIn("stored in 2026-12-20.md", self.learn("still heavy", "Weigh the figmoon with its box", "--corrects", "l1"))
        self.assertEqual(self.text(), before)
        self.assertIn("고치자는 제안", self.asked("figmoon"))

    def test_only_what_is_there_and_of_the_same_project(self) -> None:
        before = self.text()
        self.assertIn("ffffff", self.learn("x", "Count the owls", "--corrects", "ffffff", expected=1))
        self.name(self.put("- Look at the figmoon\n  because: x · 2026-12-19 · used 0\n", self.shop / "shared" / "lessons.md"), project="all")
        out = self.learn("x", "Count the owls", "--corrects", lesson_id("Look at the figmoon"), expected=1)
        self.assertIn("is a lesson for every project; say --project all", out)
        self.assertEqual((self.text(), self.days()), (before, ""))


class TestTheUserDecides(LearnCase):
    """A lesson of the user holds until the user says something else, and nobody reads only one of the two."""

    WORDS = 'no "week" any more, count the owls'

    def setUp(self) -> None:
        super().setUp()
        self.put(FIRST.replace("used 1", "used 1 · user") + SECOND + OLD)  # without its line a row would wait to be deleted
        self.run_as(0, "index")

    def correct(self, *more: str, old: str = QUOKKA, expected: int = 0) -> str:
        return self.learn("a week was not enough", "Count the owls", "--files", "src/refund.py", "--corrects", old, *more, expected=expected)

    def named(self, out: str) -> list[str]:
        """The command that the answer names, as a shell takes it."""
        words = shlex.split(out.partition("with what they said: ")[2].splitlines()[0])
        return words[words.index("learn"):]

    def test_without_their_words_it_is_only_a_proposal_and_both_are_shown(self) -> None:
        out = self.correct()
        self.assertIn(f"note {QUOKKA} is the user's and stays in force; {OWL} stands beside it as a proposal. Missing: --said.", out)
        self.assertNotIn(f"overruled by {OWL}", self.text())
        self.assertIn(f"because: [proposed instead of {QUOKKA}] a week was not enough", self.text())
        self.assertEqual(self.lessons()[f"lesson.shop-lessons.{QUOKKA}"]["attrs_json"].count("corrected_by"), 0)
        for asked in (("--id", QUOKKA), ("--files", "src/refund.py")):
            self.assertIn(f"  the user's; an AI proposes instead: Count the owls ({OWL})\n", self.asked(*asked))
        self.assertIn(f"  only a proposal of an AI. In force is the user's: Try a quokkaweek first ({QUOKKA})\n", self.asked("--id", OWL))
        before = self.text()
        self.assertIn("Missing: --said", self.correct())
        self.assertEqual(self.text(), before)
        self.run_as(0, "--kb", str(self.kb), command=check)

    def test_the_named_command_with_their_words_overrules_it(self) -> None:
        words = self.named(self.correct())
        words[words.index("--said") + 1] = self.WORDS
        self.assertIn(f"{OWL} stands in ", self.run_as(0, *words))
        after = self.text()
        self.assertIn(f"because: [overruled by {OWL}] the refund day", after)
        self.assertIn(f'because: a week was not enough. the user said: "{self.WORDS}" (2026-12-20). files: src/refund.py.', after)
        self.assertNotIn("quokkaweek", self.asked("--all"))
        self.run_as(0, *words)
        self.assertEqual(self.text(), after)
        # Whoever overrules this one overrules what the user said, so it holds like their own.
        self.assertIn("Missing: --said", self.learn("it was dark", "Count the bats", "--corrects", OWL))
        self.assertIn("owls", self.asked("--all"))

    def test_their_words_at_once(self) -> None:
        self.assertNotIn("Missing", self.correct("--said", self.WORDS))
        self.assertIn(f"[overruled by {OWL}]", self.text())
        self.assertIn(self.WORDS, self.asked("owls"))  # the overruled one, with its word, is not shown any more

    def test_the_placeholder_and_what_the_user_never_said_are_refused(self) -> None:
        named, before = self.named(self.correct()), self.text()
        self.assertIn("--said is empty", self.run_as(1, *named))
        for words, why in (("", "empty"), (" ?! ", "empty"), ("count the OWLS!", "only repeats"), ("A week was not enough", "only repeats"),
                           ("call 010-2345-6789", "nothing was written"), ("no. files: a.py", "read as something else"), ("x" * (MOST_SAID + 1), "at most")):
            with self.subTest(words[:20]):
                self.assertIn(why, self.correct("--said", words, expected=1))
        self.assertIn("belongs to --corrects", self.learn("x", "Tie the shelfbats", "--said", self.WORDS, expected=1))
        self.assertEqual((self.text(), self.days()), (before, ""))

    def test_a_near_proposal_names_what_is_missing(self) -> None:
        self.correct()
        before = self.text()
        out = self.learn("a week was not enough", "Count the owls first", "--corrects", QUOKKA, "--said", self.WORDS)
        self.assertIn(f"nothing stored, {OWL} says nearly the same", out)
        self.assertEqual(self.named(out)[1:3], ["a week was not enough", "Count the owls"])
        self.assertEqual(self.text(), before)

    def test_one_that_a_person_confirmed_holds_as_well(self) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        self.assertTrue(add_review_verdict(
            ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack, ctx.check_rows, row_key=f"node:lesson.shop-lessons.{PLUM}", verdict="pass", reason="read it", by_person=True).ok)
        self.assertIn(f"{PLUM} is the user's and stays in force", self.correct(old=PLUM))
        self.assertIn("plumdays", self.asked("--all"))

    def test_add_proposes_too_and_a_line_of_the_user_overrules(self) -> None:
        line = f"[shop] a week was not enough -> Count the owls (corrects: ^{QUOKKA}"
        self.assertIn("Missing: --said", self.add("lesson", f"{line})"))
        self.assertIn(f"[proposed instead of {QUOKKA}]", self.text())
        self.add("lesson", f"{line}, by: person)".replace("owls", "bats"), typed="y\n")
        self.assertIn(f"because: [overruled by {lesson_id('Count the bats')}] the refund day", self.text())

    def test_a_line_of_a_day_needs_a_person_as_before(self) -> None:
        self.add("lesson", "[shop] it was heavy -> Weigh the figmoon ^l1")
        before = self.days()
        self.assertIn("`confirm`: leave --said out", self.correct("--said", self.WORDS, old="l1", expected=1))
        self.assertEqual(self.days(), before)

    def test_the_user_agrees_a_month_later(self) -> None:
        self.run_as(0, "files", "remove", "shop-lessons")
        folder = self.shop / "months"
        self.put(FIRST.replace("used 1", "used 1 · user"), folder / "2026-11.md")
        self.name(folder, "--name", "months")
        self.correct()
        with mock.patch.object(log, "_today", lambda _: date(2027, 1, 9)):
            self.correct("--said", self.WORDS)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["2026-11.md", "2026-12.md"])
        self.assertIn(f"[overruled by {OWL}]", self.text(folder / "2026-11.md"))
        self.assertIn(f'the user said: "{self.WORDS}" (2027-01-09)', self.text(folder / "2026-12.md"))


class TestAdd(LearnCase):
    def test_a_lesson_goes_into_the_file_and_other_lines_into_the_day(self) -> None:
        out = self.add("lesson", "[shop] two were lost -> Count the owls (files: src/owl.py, when: before the count)", "[shop] it fell -> Tie the shelfbats")
        self.assertTrue(self.text().endswith(OWLS.replace("2026-12-20", "2026-12-14") + "- Tie the shelfbats\n  because: it fell · 2026-12-14 · used 0\n"))
        self.assertIn(f"lessons.md:9, 11 ({OWL}, {lesson_id('Tie the shelfbats')}), found from now on\n", out)
        self.assertEqual((self.days(), out.count("Count the owls")), ("", 1))
        out = self.add("done", "[shop] counted them (files: src/owl.py) ^a1")
        self.assertIn("ok log add: 1 line in 2026-12-14.md:4 (a1), found from now on\n", out)
        self.assertIn("Count the owls", out)
        self.assertIn("counted them", self.run_as(0, "ask", "counted"))

    def test_a_line_that_says_more_than_the_file_can_hold_stays_a_line(self) -> None:
        before = self.text()
        self.add("lesson", "[shop] two were lost -> Count the owls (check_on: 2027-01-31)", "[shop] it fell -> Tie the shelfbats ^l2")
        self.assertEqual(self.text(), before)
        self.assertIn("check_on: 2027-01-31", self.days())
        for lines in (("[shop] a -> Weigh the figmoon", "[library] b -> Sort the books"), ("[shop] a -> Weigh the figmoon", "[shop] b -> Sort the books ^l3")):
            self.assertIn("different places", self.add("lesson", *lines, expected=1))
        self.assertNotIn("figmoon", self.text() + self.days())

    def test_only_a_person_in_a_terminal_writes_as_the_user(self) -> None:
        line = "[shop] two were lost -> Count the owls (by: person)"
        self.add("lesson", line, expected=4)
        self.add("lesson", line, expected=4, typed="n\n")
        self.assertNotIn("owls", self.text())
        self.add("lesson", line, typed="y\n")
        self.assertIn("used 0 · user\n", self.text())
        self.assertEqual(self.lessons()[f"lesson.shop-lessons.{OWL}"]["confidence"], "tool-checked")

    def test_personal_data_is_refused_before_it_is_written(self) -> None:
        config = self.kb / "kb.toml"
        plain = config.read_text(encoding="utf-8") + '\n[personal_data]\npatterns = { badge = "BADGE-[0-9]{4}" }\n'
        config.write_text(plain, encoding="utf-8")
        before = self.text()
        for value in ("010-2345-6789", "BADGE-1234"):
            for kind, line in (("done", f"[shop] sent it to {value}"), ("lesson", f"[shop] {value} was lost -> Count the owls")):
                with self.subTest(value=value, kind=kind):
                    self.assertNotIn(value, self.add(kind, "[shop] first -> fine", line, expected=1))
        self.assertIn("nothing was written", self.learn("BADGE-1234 was lost", expected=1))
        self.assertEqual((self.text(), self.days()), (before, ""))
        # What a person allows for a day holds for that day, and not for the file, which others may read.
        allowed = f'\n[[personal_data.allowed]]\nsource = "%s"\ndocument = "{DAY}.md"\nreason = "a badge of the show room"\n'
        config.write_text(plain + allowed % "notes", encoding="utf-8")
        self.add("done", "[shop] sent it to BADGE-1234", expected=1)
        config.write_text(plain + allowed % "log", encoding="utf-8")
        self.add("done", "[shop] sent it to BADGE-1234")
        self.assertIn("nothing was written", self.add("lesson", "[shop] BADGE-1234 was lost -> Count the owls", expected=1))
        self.assertEqual((self.text(), self.days().count("BADGE-1234")), (before, 1))

    def test_the_same_sentence_twice_is_refused_whole(self) -> None:
        before = self.text()
        self.assertIn(f"{QUOKKA} stands in lessons.md:3 already", self.add("lesson", "[shop] it fell -> Tie the shelfbats", "[shop] x -> Try a quokkaweek first", expected=1))
        self.assertEqual(self.text(), before)


class TestTheQuestion(FilesCase):
    def test_a_person_is_told_that_lessons_are_written_there_too(self) -> None:
        said = self.name(self.file, expected=4, typed="n\n")
        self.assertIn("What an AI learns is written there too", said)
        self.assertNotIn("goes there with a push", said)
        self.git(self.shop, "remote", "add", "team", "https://git.example.invalid/shop.git")
        self.assertIn("goes there with a push", self.name(self.file, expected=4, typed="n\n"))


del LearnCase, FilesCase

if __name__ == "__main__":
    unittest.main()
