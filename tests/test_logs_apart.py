"""`log.py apart`: what is done below a folder goes into a log of its own, no other log takes anything from there, and nothing of it is seen elsewhere."""

from __future__ import annotations

import contextlib
import os
import unittest
from pathlib import Path

from gungye_wiki.adapters.lesson_places import apart_places_file, lesson_places_file, read_lesson_places
from gungye_wiki.adapters.own_log import is_below, own_log_file, read_own_log
from gungye_wiki.domain.lesson_files import lesson_id
from gungye_wiki.domain.shell_words import quoted
from scripts import init, peers
from tests.links_here import LINKS, NO_LINKS
from tests.living_codec import plant_rows
from tests.test_log_files import FIRST, FilesCase

DRAWER = "- Close the wrongdrawer\n  because: it stood open. files: src/till.py · 2026-12-14 · used 0\n"
WORDS = ("wrongdrawer", "pearlist", lesson_id("Close the wrongdrawer"))


class ApartCase(FilesCase):
    """The main log reads a file of `shop`. `office` is a folder with a log of its own, and with a file of lessons that is not registered yet."""

    def setUp(self) -> None:
        super().setUp()
        self.put(FIRST)
        self.name(self.file)
        self.office = self.home / "office"
        self.till = self.office / "till"
        self.drawer = self.put(DRAWER, self.till / "lessons.md")
        self.log = self.office / "log"

    def set_apart(self, folder: Path | None = None, *more: str, expected: int = 0, typed: str | None = None) -> str:
        return self.run_as(expected, "apart", "add", str(folder or self.office), *(more or ("--kb", str(self.log), "--name", "office")), typed=typed)

    def at(self, place: Path, expected: int, *args: str, typed: str | None = None) -> str:
        with contextlib.chdir(place):
            return self.run_as(expected, *args, typed=typed)

    def learn(self, place: Path, then: str, *more: str, expected: int = 0) -> str:
        return self.at(place, expected, "learn", "the pearlist was empty", then, "--project", "till", "--when", "opening", *more)

    def of_main(self) -> dict[str, bytes]:
        return {file: data for file, data in self.everything().items() if not file.startswith(os.path.join("home", "office"))}


class TestSetApart(ApartCase):
    def test_an_ai_may_do_it_and_the_log_is_private_and_on_no_list(self) -> None:
        listed = (self.tmp / "settings" / "knowledge-bases.toml").read_bytes()
        self.assertIn("ok log apart", self.set_apart())
        one = read_own_log().apart[0]
        self.assertEqual((one.name, one.kb, one.folders, one.repos), ("office", str(self.log), (str(self.office),), ()))
        self.assertEqual(((self.tmp / "settings" / "knowledge-bases.toml").read_bytes(), read_own_log().kb), (listed, "work"))
        if os.name != "nt":
            self.assertEqual([place.stat().st_mode & 0o077 for place in (self.log, self.log / "log", own_log_file())], [0, 0, 0])
        self.assertIn("for what is done below", self.run_as(0, "apart"))

    def test_one_more_folder_and_a_folder_twice(self) -> None:
        self.set_apart()
        more = self.tmp / "client"
        more.mkdir()
        self.set_apart(more, "--name", "office")
        self.set_apart(self.till, "--name", "office")  # it lies in one of them already
        self.set_apart()
        self.assertEqual(read_own_log().apart[0].folders, (str(self.office), str(more)))

    def test_what_would_swallow_the_main_log_or_another_one_is_refused(self) -> None:
        self.set_apart()
        (self.tmp / "client" / "in").mkdir(parents=True)
        before = own_log_file().read_bytes()
        new = ("--kb", str(self.tmp / "client" / "log"), "--name", "client")
        for folder, given, why in (
            (self.home, new, "your home folder"), (self.tmp, new, "your home folder"), (self.shop, new, "files remove shop-lessons"), (self.till, new, "of the log office"),
            (self.tmp / "client", ("--kb", str(self.kb)), "is your own log work"), (self.tmp / "client", (*new[:2], "--name", "work"), "is called work"),
            (self.tmp / "client", (*new[:2], "--name", "office"), "is called office"), (self.tmp / "client", ("--kb", str(self.till / "log"), "--name", "client"), "of the log office"),
            (self.tmp / "client", ("--name", "client"), "--kb <folder>"), (self.tmp / "client", new[:2], "--name"), (self.tmp / "none", new, "is no folder"),
            (self.tmp / "client", ("--kb", str(self.shop), "--name", "client"), "is not empty"),
        ):
            with self.subTest(folder=folder, given=given):
                self.assertIn(why, self.set_apart(folder, *given, expected=1))
        self.assertEqual(own_log_file().read_bytes(), before)
        self.assertFalse((self.tmp / "client" / "log").exists())

    def test_a_clone_that_the_main_log_looks_into_is_named_first(self) -> None:
        other = self.clone("till-code", "home/office")
        self.run_as(0, "repos", "add", str(other), typed="y\n")
        self.assertIn("repos remove till-code", self.set_apart(expected=1))
        self.run_as(0, "repos", "remove", "till-code")
        self.set_apart()

    def test_a_remote_around_it_needs_a_person(self) -> None:
        self.git(self.office, "init", "-q")
        self.git(self.office, "remote", "add", "team", "https://git.example.invalid/office.git")
        self.assertIn("ask the user", self.set_apart(expected=4))
        self.assertFalse(self.log.exists())
        self.set_apart(expected=4, typed="n\n")
        self.set_apart(typed="y\n")
        self.learn(self.till, "Fill the drawer")
        self.git(self.office, "remote", "add", "other", "https://git.example.invalid/other.git")
        self.assertIn("log.py apart add", self.learn(self.till, "Fill it twice", expected=4))

    def test_only_a_person_takes_it_back(self) -> None:
        self.set_apart()
        self.assertIn("Ask the user", self.run_as(4, "apart", "remove", str(self.office)))
        self.run_as(4, "apart", "remove", str(self.office), typed="n\n")
        self.run_as(1, "apart", "remove", str(self.till), typed="y\n")
        self.at(self.till, 0, "files", "add", str(self.drawer), "--project", "till", typed="y\n")
        self.assertIsNotNone(read_lesson_places("office"))
        self.run_as(0, "apart", "remove", str(self.office), typed="y\n")
        self.assertEqual((read_own_log().apart, read_lesson_places("office"), self.log.is_dir()), ((), None, True))
        self.assertEqual(read_own_log().kb, "work")

    def test_what_is_wrong_in_the_settings_stops_every_verb(self) -> None:
        """Read as if nothing were apart, the main log would take what it must not."""
        self.set_apart()
        text = own_log_file().read_text(encoding="utf-8")
        for old, new in (('name = "office"', "name = 1"), ("folders = [", "folder = ["), (f"[{text.partition('folders = [')[2].partition(']')[0]}]", "[]")):
            own_log_file().write_text(text.replace(old, new), encoding="utf-8")
            with self.subTest(new=new):
                self.assertIn("each of apart needs", self.run_as(1, "lessons", "--all"))

    def test_without_a_main_log(self) -> None:
        own_log_file().unlink()
        self.run_as(0, "remove", "work", command=peers)
        self.set_apart()
        self.assertEqual(read_own_log().kb, "")
        self.assertIn(f"--apply --kb {quoted(str(self.log))}", self.learn(self.till, "Fill the drawer"))  # delete.py knows no folder of a log apart
        self.assertIn("there is no work log yet", self.run_as(4, "lessons", "--all"))


class TestWhichLog(ApartCase):
    def setUp(self) -> None:
        super().setUp()
        self.set_apart()

    def test_below_the_folder_every_verb_uses_its_log(self) -> None:
        before = self.of_main()
        self.at(self.till, 0, "files", "add", str(self.drawer), "--project", "till", typed="y\n")
        self.learn(self.till, "Fill the quokkadrawer", "--files", "src/till.py")
        self.at(self.till, 0, "add", "todo", "[till] order pearlists ^t1")
        self.assertIn("quokkadrawer", self.drawer.read_text(encoding="utf-8"))
        self.assertIn("2 of 2 lessons", self.at(self.till, 0, "lessons", "--files", "src/till.py"))
        self.assertIn("order pearlists", self.at(self.office, 0, "ask", "--type", "todo", "--open"))
        self.assertIn("till-lessons", self.at(self.log, 0, "files"))
        self.at(self.till, 0, "index")
        self.at(self.till, 0, "report", "--week", "this")
        after = self.of_main()
        changed = {file for file in before.keys() | after.keys() if before.get(file) != after.get(file)}
        self.assertEqual(changed, {os.path.join("settings", "trusted-folders.txt"), os.path.join("settings", apart_places_file().name)})

    def test_a_lesson_of_the_user_is_given_up_there_with_their_words(self) -> None:
        self.put(DRAWER.replace("used 0", "used 0 · user"), self.drawer)
        self.at(self.till, 0, "files", "add", str(self.drawer), "--project", "till", typed="y\n")
        lock = ("Lock the drawer", "--corrects", WORDS[2])
        self.assertIn(f"--corrects {WORDS[2]} --said", self.learn(self.till, *lock))
        self.assertNotIn("overruled by", self.drawer.read_text(encoding="utf-8"))
        self.learn(self.till, *lock, "--said", "lock it")
        self.assertIn("overruled by", self.drawer.read_text(encoding="utf-8"))

    def test_elsewhere_nothing_of_it_is_seen_not_even_a_number(self) -> None:
        self.at(self.till, 0, "files", "add", str(self.drawer), "--project", "till", typed="y\n")
        self.learn(self.till, "Fill the quokkadrawer", "--files", "src/till.py")
        self.assertIn("0 of 1 lesson", self.run_as(0, "lessons", "wrongdrawer quokkadrawer"))
        self.assertIn("0 of 1 lesson", self.run_as(0, "lessons", "--files", "src/till.py"))
        self.assertIn("1 lesson in 1 file", self.run_as(0, "lessons", "--all"))
        self.run_as(0, "index")
        for word in (*WORDS, "quokkadrawer", str(self.till)):
            for file in (*filter(Path.is_file, self.kb.rglob("*")), lesson_places_file()):
                self.assertNotIn(word.encode(), file.read_bytes(), (word, file))
        self.assertIn("read and written only from there", self.run_as(4, "lessons", "--all", "--kb", str(self.log)))
        self.assertIn("read and written only from there", self.run_as(4, "add", "done", "[till] x", "--kb", str(self.log)))

    def test_from_there_no_other_log_takes_anything(self) -> None:
        before = self.of_main()
        for args in (
            ("add", "done", "[till] closed it"), ("learn", "a", "b", "--project", "till", "--when", "x"), ("collect", "--write"), ("index",),
            ("files", "add", str(self.drawer), "--project", "till"),
        ):
            with self.subTest(args[0]):
                self.assertIn("belongs to the log office", self.at(self.till, 4, *args, "--kb", "@work", typed="y\n"))
        self.assertEqual(self.of_main(), before)

    def test_the_main_log_takes_nothing_about_that_folder(self) -> None:
        before, elsewhere = self.of_main(), self.tmp / "code"
        for args in (
            ("add", "done", f"[till] changed {self.till / 'a.py'}"), ("add", "done", f"[till] changed {str(self.office).upper()}"),
            ("add", "done", "[till] fine", "[till] x (files: src/a.py, ../home/office/till/a.py)"), ("add", "done", "[till] look into ~/office."),
            ("learn", "a", "b", "--project", "till", "--when", "x", "--files", str(self.till / "a.py")),
            ("learn", "a", f"look into {self.till}", "--project", "till", "--when", "x"),
            ("learn", "a", "b", "--project", "till", "--when", "x", "--corrects", "0a1b2c", "--said", f"as in {self.till}"),
            ("files", "add", str(self.drawer), "--project", "till"), ("repos", "add", str(self.clone("code", "home/office"))),
        ):
            with self.subTest(args=args):
                self.assertIn("folder of the log office", self.at(elsewhere, 4, *args, typed="y\n"))
        self.assertEqual(self.of_main(), before)
        self.at(elsewhere, 0, "add", "done", f"[till] changed {self.office}-old/a.py and ~/office2")  # other folders with a longer name

    def test_lessons_for_every_project_are_read_there_and_nothing_goes_back(self) -> None:
        everywhere = self.put("- Tie the shelfbats\n  because: it fell. files: src/till.py · 2026-12-14 · used 0\n", self.tmp / "shared" / "lessons.md")
        self.assertNotIn("note lessons that hold", self.at(self.till, 0, "lessons", "--files", "src/till.py"))
        self.name(everywhere, project="all")
        before = self.of_main()
        out = self.at(self.till, 0, "lessons", "--files", "src/till.py")
        self.assertIn(f"--files src/till.py --kb {quoted('@work')}", out)
        self.assertIn("shelfbats", self.at(self.till, 0, "lessons", "--files", "src/till.py", "--kb", "@work"))
        self.assertIn("only files of lessons below", self.at(self.till, 4, "files", "add", str(everywhere), "--project", "all", typed="y\n"))
        self.assertEqual(self.of_main(), before)

    def test_a_main_log_of_a_later_version_is_not_read_from_there(self) -> None:
        rows = self.rows()
        rows.upsert("source", {"name": "kb.shop", "kind": "ext.group", "location": "", "main_branch": None, "settings_json": "{}"})
        plant_rows(str(self.kb / "dumps"), rows)
        before = self.of_main()
        self.assertIn("needs a newer version of Gungye Wiki", self.at(self.till, 1, "lessons", "--files", "src/till.py"))
        self.assertEqual(self.of_main(), before)

    def test_its_clones_are_its_own(self) -> None:
        clone = self.clone("code", "home/office")
        self.at(clone, 0, "repos", "add", str(clone), typed="y\n")
        self.assertEqual((read_own_log().repos, [repo.name for repo in read_own_log().apart[0].repos]), ((), ["code"]))
        self.assertIn("code: ", self.at(self.till, 0, "repos"))
        self.assertIn("ok log repos: 0", self.run_as(0, "repos"))
        self.assertIn("belongs to the log office; ask again in that folder", self.run_as(0, "lessons", "--files", str(clone / "src" / "new.py")))
        self.assertIn("1 new commit(s) written", self.at(clone, 0, "collect", "--since", "2026-12-01", "--write"))
        self.assertIn("no folder is named yet", self.run_as(4, "collect"))
        self.at(clone, 0, "repos", "remove", "code")
        self.assertEqual(read_own_log().apart[0].repos, ())

    def test_sharing_out_of_it_always_asks(self) -> None:
        mine = self.tmp / "mine"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(mine), "--name", "mine", "--visibility", "private", command=init)
        self.run_as(0, "add", str(mine), "--trust", command=peers)
        lines = ("add", "lesson", "[shop] it was short -> Count it twice ^l1")
        self.run_as(0, *lines)
        self.at(self.till, 0, *(word.replace("twice", "three times") for word in lines))
        self.assertIn("nobody was asked", self.run_as(0, "share", "l1", "--to", str(mine)))
        said = self.at(self.till, 4, "share", "l1", "--to", str(mine))
        self.assertIn("only a person can say yes", said)
        self.assertIn(f"has to be in this folder, {self.till}: ", said)
        self.at(self.till, 0, "share", "l1", "--to", str(mine), typed="y\n")

    def test_the_main_log_is_not_made_in_there(self) -> None:
        self.assertIn("belongs to the log office", self.run_as(1, "init", "--kb", str(self.office / "mine"), "--name", "mine", typed="y\n"))


class TestIsBelow(FilesCase):
    def test_a_worktree_belongs_to_its_clone(self) -> None:
        beside = self.tmp / "beside"
        self.git(self.shop, "worktree", "add", "-q", str(beside))
        self.assertTrue(is_below(beside / "src" / "new.py", [str(self.shop)]))
        self.assertFalse(is_below(self.shop, [str(beside)]))

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_link_counts_where_it_lies_and_where_it_leads(self) -> None:
        inside, outside = self.shop / "link", self.tmp / "out"
        inside.symlink_to(self.home, target_is_directory=True)
        outside.symlink_to(self.shop / "src", target_is_directory=True)
        for place, below in ((inside, True), (outside, True), (outside / "a.py", True), (self.home, False), (self.shop.parent, False), (Path(f"{self.shop}-2"), False)):
            with self.subTest(place):
                self.assertEqual(is_below(place, [str(self.shop)]), below)


del ApartCase, FilesCase

if __name__ == "__main__":
    unittest.main()
