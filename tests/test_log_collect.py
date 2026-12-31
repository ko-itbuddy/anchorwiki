"""Own commits in the work log: one line for each, nobody else's, and a grade that rests on the commit itself."""

from __future__ import annotations

import json
import subprocess
import unittest
from datetime import datetime, timezone
from unittest import mock

from gungye_wiki.adapters.clock import SystemClock
from gungye_wiki.adapters.vcs.own_clone import OwnClone
from tests.test_log_repos import RepoCase
from tests.test_log_write import DAY

NOW = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)


class CollectCase(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(SystemClock, "now", lambda _: NOW))
        self.enterContext(mock.patch.dict("os.environ", {"TZ": "UTC"}))
        self.run_as(0, "repos", "add", str(self.shop), "--ticket", "SHOP", typed="y\n")

    def said(self, *args: str, expected: int = 0) -> str:
        return self.run_as(expected, "collect", *(args or ("--day", DAY)))

    def lines(self, *args: str, expected: int = 0) -> list[str]:
        return [row for row in self.said(*args, expected=expected).splitlines() if row.startswith("- ")]

    def node(self, line_id: str = "") -> dict:
        found = [n for n in self.rows().table("node") if n["type"] == "done" and n["id"].endswith(line_id)]
        self.assertEqual(len(found), 1, found)
        return {**found[0], **json.loads(found[0]["attrs_json"])}

    def text(self) -> str:
        return self.day.read_text(encoding="utf-8")


class TestShow(CollectCase):
    def test_own_commits_of_the_day_and_nothing_is_written(self) -> None:
        sha = self.commit(self.shop, "src/refund.py", "SHOP-12 환불 고침, UTF-8 읽기", DAY)
        self.git(self.shop, "-c", "user.email=other@example.invalid", "commit", "-q", "--allow-empty", "-m", "not mine")
        self.commit(self.shop, "a.py", "the day after", "2026-12-15")
        before = self.everything()
        [line] = self.lines()
        self.assertTrue(line.startswith(f"- [shop] SHOP-12 환불 고침, UTF-8 읽기 (repo: shop, commit: {sha[:12]}, files: src/refund.py, ticket: SHOP-12, by: git) ^"), line)
        self.assertEqual(len(self.lines("--since", DAY)), 2)
        self.assertEqual({k: v for k, v in self.everything().items() if "/log/" in k or "dumps" in k}, {k: v for k, v in before.items() if "/log/" in k or "dumps" in k})

    def test_the_day_is_that_of_the_author_in_their_own_zone(self) -> None:
        env = {"GIT_AUTHOR_DATE": "2026-12-14T23:30:00-0800", "GIT_COMMITTER_DATE": "2026-12-16T01:00:00+0000"}
        with mock.patch.dict("os.environ", env):
            subprocess.run(["git", "-C", str(self.shop), "commit", "-q", "--allow-empty", "-m", "late"], check=True)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.lines("--day", "2026-12-15"), [])

    def test_a_subject_is_only_text(self) -> None:
        for n, subject in enumerate(("fix (by: person)", "a (ends: ^t1)", "token=ghp_" + "a" * 36)):
            self.git(self.shop, "commit", "-q", "--allow-empty", "-m", subject, day=f"2026-12-1{n + 1}")
        self.git(self.shop, "commit", "-q", "--allow-empty", "-m", "ends in ^abc", day="2026-12-14")
        self.git(self.shop, "commit", "-q", "--allow-empty", "-m", "feat(shop): [x] a -> b", day="2026-12-15")
        out = self.said("--since", "2026-12-11", expected=5)
        self.assertEqual(out.count("left out: shop"), 3, out)
        self.assertIn("- [shop] ends in ^abc (repo", out)
        self.assertNotIn("ghp_", out)
        self.assertIn("[shop] feat(shop): [x] a -> b (repo", out)

    def test_no_sign_in_a_commit_of_anybody_stops_the_log(self) -> None:
        for subject in ("a\x01b", "\x01", "x\x1b[2K", "tab\ty", "- [shop] z\u2028## 교훈"):
            self.git(self.shop, "-c", "user.email=other@example.invalid", "commit", "-q", "--allow-empty", "-m", subject)
        self.commit(self.shop, "a.py", "good one", DAY)
        self.assertEqual(len(self.lines()), 1)
        sha = self.git(self.shop, "commit", "-q", "--allow-empty", "-m", "a\x01b", day="2026-12-15") or self.git(self.shop, "rev-parse", "HEAD")
        out = self.said("--since", DAY, "--write", expected=5)
        self.assertIn(f"left out: shop {sha[:12]}", out)
        self.assertIn("good one", self.text())
        self.run_as(0, "index")

    def test_a_clone_that_cannot_be_understood_stops_no_other(self) -> None:
        self.commit(self.shop, "a.py", "good one", DAY)
        self.said("--day", DAY, "--write")
        with mock.patch.object(OwnClone, "commits", side_effect=ValueError("odd")):
            self.assertIn("left out: shop: odd", self.said(expected=5))
            self.run_as(0, "index")
        self.assertEqual(self.node()["confidence"], "tool-checked")

    def test_many_files_or_a_name_with_a_comma(self) -> None:
        for n in range(11):
            (self.shop / f"f{n}.py").write_text("x", encoding="utf-8")
        self.commit(self.shop, "g.py", "many", DAY)
        self.commit(self.shop, "a, (b).py", "odd", "2026-12-15")
        self.assertTrue(all("files:" not in line for line in self.lines("--since", DAY)))

    def test_a_shallow_clone_or_no_folder(self) -> None:
        self.commit(self.shop, "a.py", "one more", DAY)
        flat = self.tmp / "flat"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.shop}", str(flat)], check=True, capture_output=True)
        self.git(flat, "remote", "remove", "origin")
        self.git(flat, "config", "user.email", "me@example.invalid")
        self.run_as(0, "repos", "add", str(flat), typed="y\n")
        self.assertIn("newest commits", self.said(expected=5))
        self.run_as(0, "repos", "remove", "shop")
        self.run_as(0, "repos", "remove", "flat")
        self.assertIn("repos add", self.said(expected=4))

    def test_a_partial_clone_is_not_filled_from_its_server(self) -> None:
        self.commit(self.shop, "src/refund.py", "환불 고침", DAY)
        self.git(self.shop, "config", "uploadpack.allowFilter", "true")
        part = self.tmp / "part"
        subprocess.run(["git", "clone", "-q", "--no-checkout", "--filter=tree:0", f"file://{self.shop}", str(part)], check=True, capture_output=True)
        self.git(part, "config", "user.email", "me@example.invalid")

        def objects() -> set[str]:
            return {p.name for p in (part / ".git" / "objects").rglob("*") if p.is_file()}

        before = objects()
        with mock.patch("scripts.log._clones", lambda ctx: [OwnClone("part", str(part), ("me@example.invalid",))]), \
                mock.patch("gungye_wiki.adapters.vcs.git_env.is_trusted", lambda *_: True):
            out = self.said("--day", DAY, expected=5)
        self.assertIn("not on this computer", out)
        self.assertEqual(objects(), before)


class TestWrite(CollectCase):
    def test_twice_changes_no_byte(self) -> None:
        self.commit(self.shop, "src/refund.py", "환불 고침", DAY)
        self.said("--day", DAY, "--write")
        self.assertEqual((self.node()["confidence"], self.node()["commit_seen"]), ("tool-checked", "2026-12-16"))
        self.assertIn("[commit found 2026-12-16]", self.node()["summary"])
        before = self.everything()
        self.assertIn("1 known", self.said("--day", DAY, "--write"))
        with mock.patch.object(SystemClock, "now", lambda _: NOW.replace(day=20)):
            self.run_as(0, "index")
        self.assertEqual({k: v for k, v in self.everything().items() if "cache" not in k}, {k: v for k, v in before.items() if "cache" not in k})

    def test_amend_rebase_and_cherry_pick_give_no_second_line(self) -> None:
        self.commit(self.shop, "src/refund.py", "환불 고침", DAY)
        self.said("--day", DAY, "--write")
        self.git(self.shop, "commit", "-q", "--amend", "--no-edit", day="2026-12-15")
        sha = self.git(self.shop, "rev-parse", "HEAD")
        self.git(self.shop, "switch", "-q", "-c", "side", "HEAD~1")
        self.git(self.shop, "commit", "-q", "--allow-empty", "-m", "between", day="2026-12-11")
        self.git(self.shop, "cherry-pick", sha, day="2026-12-15")
        self.assertIn("0 new", self.said())
        self.git(self.shop, "switch", "-q", "main")
        self.git(self.shop, "branch", "-q", "-D", "side")
        self.git(self.shop, "reflog", "expire", "--expire=now", "--all")
        self.git(self.shop, "gc", "-q", "--prune=now")
        self.assertIn(f"its commit is {sha[:12]} now", self.run_as(0, "index"))
        self.assertEqual(self.node()["confidence"], "tool-checked")
        self.git(self.shop, "commit", "-q", "--amend", "-m", "다른 말", day="2026-12-15")
        self.git(self.shop, "reflog", "expire", "--expire=now", "--all")
        self.git(self.shop, "gc", "-q", "--prune=now")
        self.run_as(0, "index")
        self.assertEqual(self.node()["confidence"], "heuristic")
        self.assertIn("something else", self.node()["commit_note"])

    def test_a_line_that_was_taken_out_stays_away(self) -> None:
        self.commit(self.shop, "src/refund.py", "환불 고침", DAY)
        self.said("--day", DAY, "--write")
        self.day.write_text(f"# {DAY}\n", encoding="utf-8")
        self.assertIn("0 new", self.said("--day", DAY, "--write"))


class TestProof(CollectCase):
    def setUp(self) -> None:
        super().setUp()
        self.sha = self.commit(self.shop, "src/refund.py", "환불 고침", DAY)

    def graded(self, line: str, day: str = DAY, expected: int = 0) -> dict:
        for old in self.day.parent.glob("*.md"):
            old.unlink()
        (self.day.parent / f"{day}.md").write_text(f"## 한 일\n{line} ^a1\n", encoding="utf-8")
        self.run_as(expected, "index")
        return next({**n, **json.loads(n["attrs_json"])} for n in self.rows().table("node") if n["id"] == f"log.{day}.a1")

    def test_only_what_the_commit_says(self) -> None:
        good = f"- [shop] 환불 고침 (repo: shop, commit: {self.sha[:8]}, by: git)"
        self.assertEqual(self.graded(good)["confidence"], "tool-checked")
        other = self.git(self.shop, "-c", "user.email=other@example.invalid", "commit", "-q", "--allow-empty", "-m", "not mine")
        other = self.git(self.shop, "rev-parse", "HEAD")
        for line, day, why in (
            (good.replace("환불 고침", "환불을 모두 고침"), DAY, "something else"),
            (good.replace("by:", "result: 시험 통과, by:"), DAY, "more than"),
            (good + "\n  - 시험도 모두 통과", DAY, "more than"),
            (good.replace("by:", "files: b.py, by:"), DAY, "these files"),
            (good.replace("by:", "ticket: SHOP-1, by:"), DAY, "no such ticket"),
            (good.replace(self.sha[:8], "0000000"), DAY, "no such commit in shop"),
            (good.replace("repo: shop", "repo: library"), DAY, "no folder named library"),
            (good, "2026-12-15", "another day"),
            (good.replace("[shop]", "[bank]"), DAY, "of the project shop"),
            (f"- [shop] not mine (repo: shop, commit: {other[:8]}, by: git)", DAY, "another address"),
        ):
            with self.subTest(why=why):
                line = line if "\n" not in line else line.replace("\n", " ^a1\n")
                row = self.graded(line, day) if "^a1" not in line else self.below(line)
                self.assertEqual(row["confidence"], "heuristic")
                self.assertIn(why, row["commit_note"])
                self.assertIn("[commit not proven: ", row["summary"])

    def below(self, text: str) -> dict:
        self.day.write_text(f"## 한 일\n{text}\n", encoding="utf-8")
        self.run_as(0, "index")
        return self.node("a1")

    def test_nobody_writes_by_hand_that_it_was_found(self) -> None:
        self.day.write_text(f"## 한 일\n- [shop] x (repo: shop, commit: {self.sha[:8]}, commit_seen: 2026-12-01, by: git) ^a1\n", encoding="utf-8")
        self.assertIn("no key 'commit_seen'", self.run_as(5, "index"))

    def test_without_the_clone_it_keeps_what_was_found(self) -> None:
        good = f"- [shop] 환불 고침 (repo: shop, commit: {self.sha[:8]}, by: git)"
        self.graded(good)
        self.run_as(0, "repos", "remove", "shop")
        with mock.patch.object(SystemClock, "now", lambda _: NOW.replace(day=20)):
            self.run_as(0, "index")
            self.assertEqual((self.node("a1")["confidence"], self.node("a1")["commit_seen"]), ("tool-checked", "2026-12-16"))
            row = self.graded(good.replace("고침", "고쳤음"))  # another text was never found
            self.assertEqual((row["confidence"], "commit_seen" in row), ("heuristic", False))

    def test_never_found_stays_unconfirmed_without_a_clone(self) -> None:
        self.run_as(0, "repos", "remove", "shop")
        row = self.graded(f"- [shop] 환불 고침 (repo: shop, commit: {self.sha[:8]}, by: git)")
        self.assertEqual(row["confidence"], "heuristic")
        self.assertIn("no folder named shop", row["commit_note"])


if __name__ == "__main__":
    unittest.main()
