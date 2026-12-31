"""The clones that a person named for the work log, and lessons whose files changed since they were learned."""

from __future__ import annotations

import os
import subprocess
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.own_log import own_log_file, read_own_log
from scripts import log
from tests.shell_lines import words_of
from tests.test_log_write import DAY, WriteCase

MAIL = "me@example.invalid"
SAME, AWAY = "  파일: 적은 뒤 바뀐 커밋 없음\n", "  파일: 비교 못 함 (등록된 shop 폴더를 읽을 수 없음)\n"


class RepoCase(WriteCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_as(0, "init", typed="y\n")
        self.shop = self.clone("shop")

    def git(self, at: Path, *args: str, day: str = DAY) -> str:
        env = {**os.environ, "GIT_AUTHOR_DATE": f"{day}T10:00:00+0000", "GIT_COMMITTER_DATE": f"{day}T10:00:00+0000"}
        return subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True, text=True, encoding="utf-8", env=env).stdout.strip()

    def clone(self, name: str, parent: str = "code") -> Path:
        at = self.tmp / parent / name
        at.mkdir(parents=True)
        self.git(at, "init", "-q", "-b", "main")
        self.git(at, "config", "user.email", MAIL)
        self.git(at, "config", "user.name", "me")
        self.commit(at, "src/refund.py", "one", "2026-12-10")
        return at

    def commit(self, at: Path, file: str, text: str, day: str) -> str:
        path = at / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.git(at, "add", "-A")
        self.git(at, "commit", "-qm", text, day=day)
        return self.git(at, "rev-parse", "HEAD")


class FileFallback(RepoCase):
    def test_read_only(self) -> None:
        self.day.write_text("## 교훈\n- [shop] 짧았다 -> 더한다 (files: src/refund.py, by: person) ^l1\n", encoding="utf-8")
        self.run_as(0, "index")
        before = own_log_file().read_bytes()
        self.assertIn(SAME, self.run_as(0, "lessons", "--files", str(self.shop / "src/refund.py")))
        self.assertEqual(own_log_file().read_bytes(), before)


class LogMessages(RepoCase):
    def test_warning_first(self) -> None:
        out = self.run_as(0, "lessons", "--files", "nowhere/new.py")
        self.assertLess(out.index("NOT compared"), out.index("0 of "))

    def test_allowed_keys(self) -> None:
        code, out = self.call("add", "done", "[shop] repaired (other: x)")
        self.assertNotEqual(code, 0)
        self.assertIn("allowed keys: result, ends, by, on", out)


class CheckoutBoundaries(unittest.TestCase):
    def test_permission_for_a_subfolder_does_not_cover_the_checkout(self) -> None:
        from gungye_wiki.adapters.own_log import OwnLog
        from gungye_wiki.domain.peers import Identity, ListedKB
        from scripts import _log_lessons as lessons

        ctx = mock.MagicMock()
        kb, root = Path("manual"), Path("shop")
        place, shared = root / "src", root / ".git"
        ctx.fs.place_here.return_value = str(place)
        with mock.patch.object(lessons, "read_list", return_value=(ListedKB("manual", str(kb), "abc"),)), \
                mock.patch.object(lessons, "read_identity", return_value=Identity("abc", "manual")), \
                mock.patch.object(lessons, "linked_folders", return_value=[]), \
                mock.patch.object(lessons, "make_codec") as codec, mock.patch.object(Path, "is_dir", return_value=True), \
                mock.patch.object(lessons, "checkout_of", return_value=(root, shared)), mock.patch.object(lessons, "may_read") as allowed:
            codec.return_value.look_at_some.return_value.__enter__.return_value.find.return_value = [
                dict(kind="code", name="shop", location="../shop/src")]
            for denied in (root, shared, None):
                with self.subTest(denied=denied):
                    allowed.side_effect = lambda folder, path: path != denied
                    self.assertEqual(lessons._peer_folders(ctx, OwnLog(), {"shop"}), {} if denied else {"shop": {str(root)}})

    def test_a_worktree_cannot_open_an_unreadable_common_clone(self) -> None:
        from gungye_wiki.adapters.own_log import OwnLog
        from scripts import _log_lessons as lessons

        with mock.patch.object(lessons, "settings_of", return_value=OwnLog()), mock.patch.object(lessons, "read_own_log", return_value=OwnLog()), \
                mock.patch.object(lessons, "_clone_at_hand", return_value="side"), mock.patch.object(lessons, "_clone_around", return_value="shop"), \
                mock.patch.object(lessons, "_can_be_read", side_effect=lambda folder: folder == "side"):
            own = lessons._for_files(mock.MagicMock(), lessons.Asked(files=("side/refund.py",)), {"shop"})
            self.assertIsNone(own.repo("shop"))


class PeerFallback(RepoCase):
    def test_source_of_listed_wiki(self) -> None:
        from gungye_wiki.domain.peers import Identity, ListedKB

        self.day.write_text("## 교훈\n- [shop] 짧았다 -> 더한다 (files: src/refund.py, by: person) ^l1\n", encoding="utf-8")
        self.run_as(0, "index")
        before = own_log_file().read_bytes()
        peer = self.tmp / "code" / "manual"
        peer.mkdir()
        (peer / "kb.toml").write_bytes((self.kb / "kb.toml").read_bytes())
        with mock.patch("scripts._log_lessons.read_list", return_value=(ListedKB("manual", str(peer), "abc"),)), \
                mock.patch("scripts._log_lessons.read_identity", return_value=Identity("abc", "manual")), \
                mock.patch("scripts._log_lessons.make_codec") as codec:
            codec.return_value.look_at_some.return_value.__enter__.return_value.find.return_value = [
                dict(kind="code", name="shop", location="../shop")]
            self.assertIn(SAME, self.run_as(0, "lessons", "--files", "src/refund.py", "--project", "shop"))
        self.assertEqual(own_log_file().read_bytes(), before)


class TestRepos(RepoCase):
    def test_nothing_without_a_yes(self) -> None:
        before = own_log_file().read_bytes()
        self.assertIn("log.py repos add", self.run_as(4, "repos", "add", str(self.shop)))
        self.run_as(4, "repos", "add", str(self.shop), typed="n\n")
        self.assertEqual(own_log_file().read_bytes(), before)

    def test_add_list_remove(self) -> None:
        out = self.run_as(0, "repos", "add", str(self.shop / "src"), "--ticket", "SHOP", "--email", "me@web.invalid", typed="y\n")
        self.assertIn(MAIL, out)
        repo = read_own_log().repos[0]
        self.assertEqual((repo.name, repo.folder, repo.emails, repo.tickets), ("shop", str(self.shop), (MAIL, "me@web.invalid"), ("SHOP",)))
        self.assertIn(str(self.shop), self.run_as(0, "repos", "list"))
        self.assertIn(str(self.shop), self.run_as(0, "repos"))
        self.run_as(1, "repos", "remove", "library")
        self.run_as(0, "repos", "remove", "shop")
        self.assertEqual(read_own_log().repos, ())

    def test_a_name_belongs_to_one_folder(self) -> None:
        other = self.clone("shop", "other")
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.assertIn("--name", self.run_as(1, "repos", "add", str(other), typed="y\n"))
        self.run_as(0, "repos", "add", str(other), "--name", "shop-2", typed="y\n")
        self.run_as(0, "repos", "add", str(self.shop), "--ticket", "SHOP", typed="y\n")  # the same folder again: changed, not doubled
        self.assertEqual([(r.name, r.tickets) for r in read_own_log().repos], [("shop", ("SHOP",)), ("shop-2", ())])

    def test_what_is_no_clone_or_has_no_address(self) -> None:
        self.run_as(1, "repos", "add", str(self.home), typed="y\n")
        self.git(self.shop, "config", "--unset", "user.email")
        self.assertIn("--email", self.run_as(1, "repos", "add", str(self.shop), typed="y\n"))
        self.run_as(1, "repos", "add", str(self.shop), "--name", "a, b: c", typed="y\n")

    def test_what_it_does_not_know_stays(self) -> None:
        file = own_log_file()
        file.write_text(file.read_text(encoding="utf-8") + 'later = ["가", 1, true]\n[more]\nx = {y = "z"}\n', encoding="utf-8")
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.run_as(0, "init", typed="y\n")
        self.assertEqual(dict(read_own_log().rest), {"later": ["가", 1, True], "more": {"x": {"y": "z"}}})
        self.assertEqual([r.name for r in read_own_log().repos], ["shop"])


class TestStillHolds(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")

    def lesson(self, keys: str) -> str:
        self.day.write_text(f"## 교훈\n- [shop] 짧았다 -> 더한다 ({keys}, by: person) ^l1\n", encoding="utf-8")
        self.run_as(0, "index")
        return self.run_as(0, "lessons", "--project", "shop")

    def test_a_file_that_changed_since(self) -> None:
        self.assertIn(SAME, self.lesson("files: refund.py"))
        self.commit(self.shop, "src/other.py", "two", "2026-12-20")
        self.assertIn(SAME, self.run_as(0, "lessons", "--project", "shop"))
        self.commit(self.shop, "src/refund.py", "three", "2026-12-20")
        out = self.run_as(0, "lessons", "--project", "shop")
        self.assertIn("  파일: 적은 뒤 바뀜 (refund.py). 아직 맞는지 확인하세요\n", out)

    def test_the_commit_of_the_line_counts_more_than_the_day(self) -> None:
        first = self.commit(self.shop, "src/refund.py", "two", DAY)
        self.assertIn(SAME, self.lesson(f"files: src/refund.py, commit: {first[:8]}"))
        self.commit(self.shop, "src/refund.py", "three", DAY)
        self.assertIn("적은 뒤 바뀜", self.run_as(0, "lessons", "--project", "shop"))
        self.assertIn(SAME, self.lesson("files: src/refund.py, commit: 0000000"))  # unknown: the day says it

    def test_a_file_that_is_gone(self) -> None:
        self.assertIn("shop에 없음 (nowhere.py)", self.lesson("files: nowhere.py"))

    def test_what_was_not_compared_says_so(self) -> None:
        """Named, not named, and named but away: silence would read as "still holds"."""
        self.assertIn(SAME, self.lesson("files: refund.py"))
        self.run_as(0, "repos", "remove", "shop")
        missing_repo_out = self.run_as(0, "lessons", "--project", "shop")
        self.assertIn("  파일: 비교 안 함 (이 컴퓨터에 shop 폴더가 등록되지 않음)\n", missing_repo_out)
        self.assertIn("repos add", missing_repo_out)
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.shop.rename(self.tmp / "away")
        self.assertIn(AWAY, self.run_as(0, "lessons", "--project", "shop"))
        self.assertIn("  파일: 비교 안 함 (적힌 파일 없음)\n", self.lesson("when: 늘"))

    def test_a_clone_that_is_not_accepted_does_not_stop_the_answer(self) -> None:
        self.git(self.shop, "config", "core.sshCommand", "touch started")
        out = self.lesson("files: refund.py")
        self.assertIn("더한다", out)
        self.assertIn(AWAY, out)

    def test_the_day_to_look_again(self) -> None:
        with mock.patch.object(log, "_today", lambda ctx: date(2026, 12, 23)):
            self.assertIn("주의: 2026-12-20", self.lesson("check_on: 2026-12-20"))
            self.assertNotIn("주의", self.lesson("check_on: 2026-12-24"))


class TestNoneFits(RepoCase):
    """An answer without a lesson says too what was not compared, and the command it prints ends that."""

    def setUp(self) -> None:
        super().setUp()
        self.day.write_text("## 교훈\n- [shop] 짧았다 -> 더한다 (files: src/refund.py, by: person) ^l1\n", encoding="utf-8")
        self.run_as(0, "index")

    def asked(self, at: Path, *more: str) -> str:
        out = self.run_as(0, "lessons", "--files", str(at / "src" / "new.py"), *more)
        self.assertIn("0 of 1 lesson in 1 file fit this. ", out)
        return out

    def printed(self, out: str) -> list[list[str]]:
        """The commands below the line, as somebody pastes them."""
        lines = out.partition("NOT compared: ")[2].splitlines()[1:]
        return [words_of(line)[3:] for line in lines if line.startswith("uv run scripts/log.py ")]

    def test_local_clone_needs_no_registration(self) -> None:
        out = self.asked(self.shop)
        self.assertNotIn("NOT compared", out)
        self.assertNotIn("NOT compared", self.asked(self.shop, "--project", "shop"))
        self.assertEqual(read_own_log().repos, ())
        self.assertNotIn("NOT compared", self.run_as(0, "lessons", "아무것도"))  # no file is named

    def test_where_the_files_lie_is_not_known(self) -> None:
        nowhere = ("lessons", "--files", "nowhere/new.py")
        self.assertEqual(self.printed(self.run_as(0, *nowhere)), [["repos", "add", "<folder>"]])
        self.assertEqual(self.printed(self.run_as(0, *nowhere, "--project", "shop")), [["repos", "add", "<folder>", "--name", "shop"]])
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.assertNotIn("NOT compared", self.run_as(0, *nowhere))

    def test_another_clone_is_registered(self) -> None:
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        till = self.clone("till")
        out = self.asked(till)
        self.assertNotIn("NOT compared", out)
        self.assertIsNone(read_own_log().repo("till"))

    def test_a_worktree_counts_as_its_clone(self) -> None:
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        self.git(self.shop, "worktree", "add", "-q", str(self.tmp / "side"), "-b", "side")
        self.assertNotIn("NOT compared", self.asked(self.tmp / "side"))

    def test_the_registered_folder_is_gone(self) -> None:
        self.run_as(0, "repos", "add", str(self.shop), typed="y\n")
        away = self.shop.rename(self.tmp / "away")
        out = self.asked(away, "--project", "shop")
        self.assertIn("because the registered folder of shop cannot be read", out)
        self.assertEqual(self.printed(out), [["repos", "remove", "shop"], ["repos", "add", str(away), "--name", "shop"]])
        for words in self.printed(out):
            self.run_as(0, *words, typed="y\n")
        self.assertNotIn("NOT compared", self.asked(away, "--project", "shop"))
        self.assertIn(SAME, self.run_as(0, "lessons", "--files", "src/refund.py"))

    def test_the_printed_command_keeps_the_log(self) -> None:
        self.assertEqual(self.printed(self.asked(self.tmp, "--kb", str(self.kb))), [["repos", "add", "<folder>", "--kb", str(self.kb)]])
        self.run_as(0, "repos", "add", str(self.shop), "--kb", str(self.kb), typed="y\n")
        self.assertIn("shop: ", self.run_as(0, "repos", "list", "--kb", str(self.kb)))
        self.run_as(0, "repos", "remove", "shop", "--kb", str(self.kb))
        self.assertEqual(read_own_log().repos, ())

    def test_beside_a_lesson_the_clone_is_compared_where_it_is_known(self) -> None:
        out = self.run_as(0, "lessons", "--files", str(self.shop / "src" / "refund.py"))
        self.assertIn(SAME, out)
        self.assertNotIn("NOT compared", out)


if __name__ == "__main__":
    unittest.main()
