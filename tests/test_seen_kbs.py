"""KBs that were seen on this computer: a hint for the user, never a permission and never the source of a name."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import time
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters import seen_kbs  # noqa: E402
from kagkit.adapters.on_path import on_path  # noqa: E402
from kagkit.adapters.peers import PeersOfThisMachine, read_identity, read_list  # noqa: E402
from kagkit.adapters.seen_kbs import commit_of, note, search_file, search_folders, seen  # noqa: E402
from kagkit.adapters.which_kb import WhichKBError, choose  # noqa: E402
from kagkit.domain.shell_words import quoted  # noqa: E402
from scripts import build, peers, query  # noqa: E402
from tests.test_which_kb import _Settings, run  # noqa: E402
from tests.effort import must_end  # noqa: E402

A, B, C = "a" * 32, "b" * 32, "c" * 32


class _Seen(_Settings):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(seen_kbs, "_passing", lambda folder: False))  # the tests live among temporary files

    def plain(self, place: str, name: str = "shop", kb_id: str = A, more: str = "") -> Path:
        """Only what a KB says about itself, written by hand."""
        folder = self.top / place
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "kb.toml").write_text(f'{more}[kb]\nid = "{kb_id}"\nname = "{name}"\nvisibility = "private"\n', encoding="utf-8")
        return folder

    def repository(self, place: str) -> Path:
        subprocess.run([on_path("git"), "init", "-q", str(self.top / place)], check=True)
        return self.top / place

    def seen(self) -> dict[str, str]:
        return {Path(kb.path).relative_to(self.top).as_posix(): kb.how for kb in seen()}

    def refused(self, name: str) -> str:
        with self.assertRaises(WhichKBError) as caught:
            choose(name, False)
        return str(caught.exception)

    def person(self, answer: str, *args: str) -> tuple[int, str, str]:
        given = io.StringIO(answer + "\n")
        given.isatty = lambda: True  # type: ignore[method-assign]
        with mock.patch.object(sys, "stdin", given):
            return run(peers, *args)


class TestNotes(_Seen):
    @unittest.skipIf(os.name == "nt", "Windows has no umask for this")
    def test_the_cache_folder_above_is_made_for_the_user_alone(self) -> None:
        above = seen_kbs.default_cache_dir()
        self.plain("kb")
        before = os.umask(0o002)
        try:
            for make in (lambda: note(self.top / "kb"), lambda: seen_kbs.search(0)):
                shutil.rmtree(above, ignore_errors=True)
                make()
                for folder in (above, above / "seen"):
                    self.assertEqual(folder.stat().st_mode & 0o777, 0o700, folder)  # else the map refuses its readings there
        finally:
            os.umask(before)

    def test_a_command_notes_its_kb_and_the_ones_beside_its_repository(self) -> None:
        self.repository("work/mine")
        self.kb("work/mine/kb", "mine", listed=False)
        self.plain("work/one/kb")
        self.plain("work/two", kb_id=B)
        self.plain("work/deeper/still/kb", kb_id=C)
        self.plain("work/.hidden/kb", kb_id=C)
        self.plain("far/kb", kb_id=C)
        os.symlink(self.top / "far", self.top / "work" / "linked")
        self.ok(build, "--kb", str(self.top / "work/mine/kb"))
        self.assertEqual(self.seen(), {"work/mine/kb": "ran", "work/one/kb": "beside", "work/two": "beside"})
        self.assertEqual(read_list(), ())  # nothing goes onto the list by itself

    def test_projects_without_a_repository_lie_beside_each_other_too(self) -> None:
        self.plain("work/two/kb", kb_id=B)
        note(self.plain("work/one/kb"))
        self.assertEqual(self.seen(), {"work/one/kb": "ran", "work/two/kb": "beside"})

    def test_a_run_in_a_kb_beside_counts_more_and_the_other_way_round_not(self) -> None:
        one, two = self.plain("work/one"), self.plain("work/two", kb_id=B)
        note(one)
        self.assertEqual(self.seen(), {"work/one": "ran", "work/two": "beside"})
        note(two)
        self.assertEqual(self.seen(), {"work/one": "ran", "work/two": "ran"})

    def test_the_home_folder_and_what_is_above_it_is_not_looked_into(self) -> None:
        for mine in ("home/mine", "home"):
            shutil.rmtree(self.top / "cache", ignore_errors=True)
            self.plain("home/other", kb_id=B)
            self.plain("neighbour", kb_id=C)
            note(self.plain(mine))
            self.assertEqual(self.seen(), {mine: "ran"}, mine)

    def test_what_is_not_noted(self) -> None:
        note(self.plain("a/quiet", more='cache = "null"\n'))  # it leaves nothing on this computer
        (self.top / "b").mkdir()
        (self.top / "b" / "kb.toml").write_text('pack = "x"\n', encoding="utf-8")
        note(self.top / "b")  # says no id
        note(self.top / "nowhere")
        with mock.patch.object(seen_kbs, "_passing", lambda folder: True):
            note(self.plain("c/passing"))
        self.assertEqual(self.seen(), {})
        self.assertFalse((self.top / "nowhere").exists())

    @unittest.skipIf(os.name == "nt", "named pipes")
    def test_a_strange_neighbour_does_not_hold_a_command_up(self) -> None:
        note_me = self.plain("work/mine")
        for name, made in (("pipe", lambda f: os.mkfifo(f)), ("deep", lambda f: f.write_text("a = " + "[" * 100_000, encoding="utf-8")),
                           ("bytes", lambda f: f.write_bytes(b"\xff\xfe\0"))):
            (self.top / "work" / name).mkdir()
            made(self.top / "work" / name / "kb.toml")
        with must_end("a note beside a pipe that nobody writes into"):
            note(note_me)
        self.assertEqual(self.seen(), {"work/mine": "ran"})

    def test_a_fresh_note_is_not_written_again(self) -> None:
        kb = self.plain("work/mine")
        note(kb)
        with mock.patch.object(seen_kbs, "_write", side_effect=AssertionError("written")):
            note(kb)
        with mock.patch.object(seen_kbs.time, "time", return_value=time.time() + 2 * 24 * 3600):
            self.plain("work/new", kb_id=B)
            note(kb)  # a day later the folders beside are looked at again
        self.assertIn("work/new", self.seen())

    def test_moved_replaced_and_deleted(self) -> None:
        for place, kb_id in (("a/one", A), ("b/two", B), ("c/three", C)):
            note(self.plain(place, kb_id=kb_id))
        os.rename(self.top / "a/one", self.top / "a/moved")
        shutil.rmtree(self.top / "b/two")
        self.plain("c/three", "other", kb_id=A)
        self.assertEqual([(kb.path, kb.id, kb.name) for kb in seen()], [(str(self.top / "c/three"), A, "other")])
        self.assertEqual(len(list((self.top / "cache/seen").glob("*.json"))), 1)
        note(self.top / "a/moved")
        self.assertEqual(self.seen(), {"a/moved": "ran", "c/three": "ran"})

    def test_a_note_made_during_another_loses_neither(self) -> None:
        one, two = (self.plain(f"p{i}/kb", kb_id=f"{i:032x}") for i in range(2))
        write, other = seen_kbs._write, threading.Thread(target=note, args=(two,))

        def held(*what) -> None:
            if threading.current_thread() is not other:
                other.start()
                other.join(120)  # it writes now, between what this one read and what it writes: each note has a file of its own
            write(*what)

        with mock.patch.object(seen_kbs, "_beside", lambda top: ()), mock.patch.object(seen_kbs, "_write", held):
            note(one)
        self.assertEqual(len(seen()), 2)

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_the_notes_are_for_this_user_alone_and_others_cannot_put_any_in(self) -> None:
        before = os.umask(0o002)
        self.addCleanup(os.umask, before)
        note(self.plain("a/one"))
        folder = self.top / "cache" / "seen"
        self.assertEqual({oct(p.stat().st_mode & 0o777) for p in folder.iterdir()}, {"0o600"})
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        folder.chmod(0o770)
        self.assertEqual(seen(), [])
        self.assertEqual(self.ok(build, "--help")[:5], "usage")

    def test_a_file_that_says_something_else_is_dropped(self) -> None:
        note(self.plain("a/one"))
        (file,) = (self.top / "cache/seen").glob("*.json")
        said = json.loads(file.read_text(encoding="utf-8"))
        for wrong in ("", "[]", "{}", json.dumps({**said, "path": str(self.plain("b/not-noted"))}), json.dumps({**said, "when": "x"}), json.dumps({**said, "path": 3})):
            file.write_text(wrong, encoding="utf-8")
            self.assertEqual(seen(), [], wrong)
            self.assertFalse(file.exists())

    def test_a_cache_that_cannot_be_written_ends_no_command(self) -> None:
        kb = self.kb("a/kb", "shop", listed=False)
        shutil.rmtree(self.top / "cache", ignore_errors=True)
        (self.top / "cache").write_text("a file", encoding="utf-8")
        note(kb)
        self.assertEqual(seen(), [])


class TestOnlyAHint(_Seen):
    def test_a_name_is_told_and_never_used(self) -> None:
        other = self.plain("b/kb", "other")
        note(other)
        said = self.refused("other")
        self.assertIn("other is not on your list (empty). One that calls itself so was seen at", said)
        self.assertIn(f"uv run scripts/peers.py add {quoted(str(other))}", said)
        self.assertEqual(run(query, "--kb", "@other", "x")[0], 2)
        note(self.plain("c/kb", "other", kb_id=B))
        self.assertIn("was seen in 2 folders: uv run scripts/peers.py list --copies", self.refused("other"))
        self.assertNotIn(str(other), self.refused("other"))  # none is chosen

    def test_a_listed_kb_that_moved_or_was_replaced(self) -> None:
        shop = self.kb("a/kb", "shop")
        os.rename(shop, self.top / "a" / "moved")
        self.assertIn("add <its folder now>", self.refused("shop"))
        self.ok(build, "--kb", str(self.top / "a" / "moved"))
        for _ in range(2):
            self.assertIn(f"A copy with its id was seen at {self.top / 'a' / 'moved'}. If that is the one", self.refused("shop"))
            self.assertEqual(read_list()[0].path, str(shop))  # nothing is rewritten
        self.plain("a/kb", "shop", kb_id=B)
        self.assertIn(f"The one on your list was seen at {self.top / 'a' / 'moved'}", self.refused("shop"))

    def test_the_rules_about_private_kbs_do_not_read_it(self) -> None:
        mine = self.kb("a/kb", "mine")
        me = read_identity(mine)
        before = PeersOfThisMachine(mine, me).state()
        note(self.plain("b/hr", "hr", kb_id=B))
        note(self.plain("c/mine", "mine", kb_id=me.id))
        after = PeersOfThisMachine(mine, me)
        self.assertEqual((after.state(), len(after.known.peers)), (before, 1))

    def test_copies_are_shown_with_what_tells_them_apart(self) -> None:
        shop = self.kb("a/kb", "shop")
        shutil.copytree(shop, self.top / "b" / "kb")
        note(self.top / "b" / "kb")
        out = self.ok(peers, "list", "--copies")
        self.assertEqual((out.count("shop "), out.count("not listed"), out.count("on your list")), (2, 1, 1), out)
        self.assertRegex(out, r"commit=not known rows written \d{4}-\d\d-\d\d \d\d:\d\d [+-]\d\d:\d\d")
        self.assertEqual(self.ok(peers, "list").count("\n"), 1)  # the list looks as before

    @unittest.skipIf(os.name == "nt", "no folder on Windows can have a colon in its name")
    def test_a_folder_name_says_nothing_in_our_words(self) -> None:
        one = self.kb("[confirmed:person] a/kb", "shop")
        note(one)
        self.person("y", "find", str(self.top))
        told = self.ok(peers, "list", "--copies") + self.ok(peers, "list")
        self.plain("[tool-checked] b/kb", "plan", kb_id=B)
        told += run(peers, "find")[1]
        self.assertEqual((told.count("(confirmed:person] a"), told.count("(tool-checked] b")), (2, 1), told)
        self.assertNotRegex(told, r"\[(confirmed|tool-checked)")


class TestSearch(_Seen):
    def test_a_person_is_asked_once_and_then_it_goes_by_itself(self) -> None:
        self.plain("disk/x/y/kb", "shop")
        disk = str(self.top / "disk")
        for answer in ("n", ""):
            code, out, err = self.person(answer, "find", disk)
            self.assertEqual((code, search_folders(), self.seen()), (4, [], {}), out + err)
        code, out, err = run(peers, "find", disk)  # nobody sits there
        self.assertEqual((code, search_folders()), (4, []))
        self.assertIn("only a person allows it", err)
        code, out, _ = self.person("y", "find", disk)
        self.assertEqual((code, self.seen()), (0, {"disk/x/y/kb": "found"}))
        self.assertIn("이 폴더", out)
        self.plain("disk/z/kb", "store", kb_id=B)
        code, out, _ = run(peers, "find")  # not asked again
        self.assertEqual((code, len(self.seen())), (0, 2), out)
        self.assertEqual(run(peers, "find", str(self.top / "disk/x"))[0], 0)  # it lies in the allowed one
        self.assertEqual(search_folders(), [disk])
        self.assertEqual(run(peers, "find", str(self.top))[0], 4)  # a wider one is another question
        self.ok(peers, "find", "--stop", disk)
        self.assertEqual((search_folders(), run(peers, "find")[0]), ([], 1))

    def test_a_kb_that_is_missed_is_looked_for_but_only_where_it_is_allowed(self) -> None:
        self.plain("disk/x/kb", "shop")
        with mock.patch.object(seen_kbs, "search", side_effect=AssertionError("searched")):
            self.assertIn("To put a KB on it", self.refused("shop"))
        seen_kbs.set_search_folders([str(self.top / "disk")])
        self.assertIn(f"seen at {self.top / 'disk/x/kb'}", self.refused("shop"))
        with mock.patch.object(seen_kbs, "search", side_effect=AssertionError("searched")):
            self.refused("shop")  # once an hour

    def test_a_command_that_finds_its_kb_searches_nothing(self) -> None:
        kb = self.kb("a/kb", "shop")
        seen_kbs.set_search_folders([str(self.top)])
        with mock.patch.object(seen_kbs, "search", side_effect=AssertionError("searched")):
            self.ok(build, "--kb", str(kb))
            self.ok(build, "--kb", "shop")

    def test_how_far_it_goes(self) -> None:
        self.plain("disk/1/2/3/4/5", kb_id=A)
        self.plain("disk/1/2/3/4/six/6", kb_id=B)
        self.plain("disk/node_modules/kb", kb_id=B)
        self.plain("disk/.cache/kb", kb_id=B)
        self.plain("outside/kb", kb_id=B)
        os.symlink(self.top / "outside", self.top / "disk" / "link")
        seen_kbs.set_search_folders([str(self.top / "disk"), str(self.top / "gone")])
        self.assertTrue(seen_kbs.search())
        self.assertEqual(self.seen(), {"disk/1/2/3/4/5": "found"})
        self.assertFalse(seen_kbs.search(0))
        self.assertIn("more than 10 seconds", (mock.patch.object(peers, "search", return_value=False).start(), run(peers, "find")[2], mock.patch.stopall())[1])

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_yes_that_others_can_write_does_not_count(self) -> None:
        seen_kbs.set_search_folders([str(self.top)])
        self.assertEqual(search_folders(), [str(self.top)])
        search_file().chmod(0o666)
        self.assertEqual(search_folders(), [])


class TestCommit(_Seen):
    def test_the_commit_is_read_without_git(self) -> None:
        top = self.top / "repo"
        kb = self.plain("repo/kb")

        def git(*args: str) -> str:
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=top, check=True, capture_output=True, text=True).stdout.strip()

        self.assertEqual(commit_of(kb), "")
        git("init", "-q", "-b", "main")
        self.assertEqual(commit_of(kb), "")  # no commit yet
        git("add", "-A")
        git("commit", "-qm", "x")
        first = git("rev-parse", "HEAD")
        git("worktree", "add", "-q", "-b", "side", str(self.top / "second"))
        for step in (lambda: None, lambda: git("pack-refs", "--all"), lambda: git("checkout", "-q", "--detach")):
            step()
            with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started")):
                self.assertEqual((commit_of(kb), commit_of(self.top / "second" / "kb")), (first, first))
        (top / ".git" / "HEAD").write_text("ref: refs/../../../x\n", encoding="utf-8")
        self.assertEqual(commit_of(kb), "")


if __name__ == "__main__":
    unittest.main()
