"""A lesson goes into a private wiki of the user's own without a question; into every other one a person has to let it."""

from __future__ import annotations

import subprocess
import unittest
from unittest import mock

from gungye_wiki.domain.log_lessons import names_a_place
from gungye_wiki.domain.publicity import Seen
from scripts import init, peers
from scripts.push_check import keep_push_check
from tests.test_log_write import DAY, WriteCase


class TestALessonGoesOn(WriteCase):
    def setUp(self) -> None:
        super().setUp()
        self.mine = self.tmp / "mine"
        self.run_as(0, "--pack", "packs/work-log", "--kb", str(self.mine), "--name", "mine", "--visibility", "private", command=init)
        self.add("lesson", "[shop] 짧았다 -> 더한다 (files: src/refund.py) ^l1")
        self.enterContext(mock.patch("gungye_wiki.adapters.vcs.public_remote.AnonymousQuestion", side_effect=lambda: mock.Mock(ask=lambda _: self.seen)))
        self.seen = Seen(401)

    def listed(self, *trust: str) -> None:
        self.run_as(0, "add", str(self.mine), *trust, command=peers)

    def share(self, expected: int, line_id: str = "l1") -> str:
        return self.run_as(expected, "share", line_id, "--to", str(self.mine))

    def test_into_a_private_wiki_of_mine_without_a_question(self) -> None:
        self.listed("--trust")
        self.assertIn("[shop] 짧았다 -> 더한다 (files: src/refund.py)", self.share(0))
        self.assertIn("더한다", (self.mine / "log" / f"{DAY}.md").read_text(encoding="utf-8"))

    def nothing_came(self) -> None:
        self.assertEqual(list((self.mine / "log").glob("*.md")), [])

    def test_a_wiki_that_is_not_on_the_list_asks(self) -> None:
        self.assertIn("log.py share l1", self.share(4))
        self.nothing_came()

    def test_a_wiki_that_nobody_called_theirs_asks(self) -> None:
        self.listed()
        self.share(4)
        self.nothing_came()

    def says(self, visibility: str) -> None:
        self.listed("--trust")
        config = self.mine / "kb.toml"
        text = config.read_text(encoding="utf-8")
        self.assertIn('visibility = "private"', text)
        config.write_text(text.replace('visibility = "private"', visibility), encoding="utf-8")
        self.share(4)
        self.nothing_came()

    def test_a_public_wiki_asks(self) -> None:
        self.says('visibility = "public"')

    def test_a_wiki_that_does_not_say_who_reads_it_asks(self) -> None:
        self.says("")

    def with_a_remote(self, check: bool = True) -> None:
        self.listed("--trust")
        for args in (("init", "-q"), ("remote", "add", "origin", "https://git.example.invalid/mine.git")):
            subprocess.run(["git", "-C", str(self.mine), *args], check=True, capture_output=True)
        if check:
            keep_push_check(self.mine)

    def test_a_remote_that_only_i_can_read_is_no_question(self) -> None:
        self.with_a_remote()
        self.share(0)

    def test_a_remote_that_anyone_can_read_asks(self) -> None:
        self.with_a_remote()
        self.seen = Seen(200, "application/x-git-upload-pack-advertisement")
        self.share(4)

    def test_a_remote_that_does_not_answer_asks(self) -> None:
        self.with_a_remote()
        self.seen = Seen(trouble="no answer in time")
        self.share(4)

    def test_without_the_check_before_a_push_it_asks(self) -> None:
        self.with_a_remote(check=False)
        self.share(4)

    def test_a_lesson_that_names_a_place_still_asks(self) -> None:
        self.listed("--trust")
        self.add("lesson", "[shop] /home/me/key.txt 를 읽었다 -> 읽지 않는다 ^l2")
        self.share(4, "l2")


class TestAPlace(unittest.TestCase):
    def test_what_names_one(self) -> None:
        for text in ("/Users/me/x", "~/x 를 연다", "(C:\\work\\a)", "\\\\server\\x", "https://wiki.example/x", "git@host:a/b", "db.shop.internal 에서",
                     "10.0.0.7:5432", "file=/etc/x", "`/srv/a`", "../other/a.py"):
            self.assertTrue(names_a_place(text), text)
        for text in ("짧았다 -> 더한다 (files: src/refund.py)", "A / B", "9/10", "Order.java:12", "3.5 버전", "~ 정도", "`refund.py`를 고친다"):
            self.assertFalse(names_a_place(text), text)


del WriteCase

if __name__ == "__main__":
    unittest.main()
