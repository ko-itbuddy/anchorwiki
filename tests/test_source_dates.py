"""When the original of a citation last changed: read from git, worded, and shown with the answer."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.source_files import sha256_text  # noqa: E402
from gungye_wiki.domain.chunking import chunk_markdown_sections  # noqa: E402
from gungye_wiki.domain.model import Anchor, Locator, Source  # noqa: E402
from gungye_wiki.domain.source_date import (  # noqa: E402
    CHANGED_SINCE, EXACT, IGNORE_LIST, IN_FUTURE, IN_FORCE, NO_GIT, NO_PAGE_DATE, NO_PAPER_DATE, NOT_COMMITTED, NOT_ON_BRANCH, NOT_STORED, OR_EARLIER, SHALLOW, TICKET, UNREADABLE,
    SourceDate, describe, describe_korean, unknown,
)
from test_fresh_read import CODE_V1, CODE_V2, GitKBCase  # noqa: E402

NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
DOC = "# Guide\n\nFirst rule.\n\nSecond rule\ngoes on.\n\n## More\n\nFirst rule.\n"


def git(repo: Path, *args: str, at: str = "2020-01-01T12:00:00+09:00") -> str:
    """`at` is the date of the commit; the older date of its author must never be shown."""
    env = {**os.environ, "GIT_AUTHOR_DATE": "2001-01-01T00:00:00Z", "GIT_COMMITTER_DATE": at}
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(["git", *who, *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def rezone(repo: Path, zone: str) -> str:
    """Give the last commit a time zone, as old tools wrote it."""
    text = re.sub(r"(?m)^(committer .* \d+) [+-]\d+$", rf"\1 {zone}", git(repo, "cat-file", "commit", "HEAD")) + "\n"
    (repo.parent / "commit").write_bytes(text.encode())
    git(repo, "update-ref", "HEAD", git(repo, "hash-object", "-t", "commit", "-w", "--literally", str(repo.parent / "commit")))
    return git(repo, "rev-parse", "HEAD")


class WordingTest(unittest.TestCase):
    def test_every_case_is_worded(self) -> None:
        day = "2024-03-02T10:00:00+09:00"
        for when, english, korean in (
            (SourceDate(day, EXACT), "committed 2024-03-02 (2 y 9 m)", "2024-03-02 커밋 (2년 9개월 전)"),
            (SourceDate("2026-12-19", EXACT), "committed 2026-12-19 (3 d)", "2026-12-19 커밋 (3일 전)"),
            (SourceDate("2026-12-22T01:00:00Z", EXACT), "committed 2026-12-22 (today)", "2026-12-22 커밋 (오늘)"),
            (SourceDate("2027-01-01", EXACT, meaning=IN_FORCE), "in force from 2027-01-01", "2027-01-01 시행"),
            (unknown(IN_FUTURE), "source date unknown (the commit is dated in the future)", "원본 날짜 알 수 없음 (커밋 날짜가 미래임)"),
            (unknown(CHANGED_SINCE), "source date unknown (the original has changed since)", "원본 날짜 알 수 없음 (그 뒤로 원본이 바뀜)"),
            (SourceDate(day, OR_EARLIER), "in this repository since 2024-03-02 or earlier", "2024-03-02 또는 그 이전부터 이 저장소에 있음"),
            (SourceDate("2025-03-01", EXACT, meaning=IN_FORCE), "in force from 2025-03-01 (1 y 9 m)", "2025-03-01 시행 (1년 9개월 전)"),
            (SourceDate(day, OR_EARLIER, meaning=TICKET), "ticket updated 2024-03-02, this text then or earlier",
             "티켓 수정일 2024-03-02, 이 글은 그날 또는 그 이전"),
            (unknown(NO_GIT), "source date unknown (not in git)", "원본 날짜 알 수 없음 (git 에 없음)"),
            (unknown(NOT_ON_BRANCH), "source date unknown (its commit is not on the branch this source reads)", "원본 날짜 알 수 없음 (이 소스가 읽는 브랜치에 없는 커밋)"),
            (unknown(NOT_COMMITTED), "source date unknown (not committed yet)", "원본 날짜 알 수 없음 (아직 커밋 안 됨)"),
            (unknown(NOT_STORED), "source date unknown (the service's date is not stored)", "원본 날짜 알 수 없음 (서비스의 날짜가 저장되지 않음)"),
            (unknown(UNREADABLE), "source date unknown (git could not tell)", "원본 날짜 알 수 없음 (git 이 답하지 못함)"),
            (SourceDate("yesterday", EXACT), "source date unknown", "원본 날짜 알 수 없음"),
        ):
            with self.subTest(english):
                self.assertEqual((describe(when, NOW), describe_korean(when, NOW)), (english, korean))


class RepoCase(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.vcs = GitVersionControl()
        self.src = Source("s", "code", str(self.repo), "main")

    def commit(self, files: dict[str, str], at: str) -> str:
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_bytes(text.encode())
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", at, at=at)
        return git(self.repo, "rev-parse", "HEAD")


class LineDatesTest(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.first = self.commit({"a.py": "one\ntwo\r\nthree\n"}, "2020-01-01T12:00:00+09:00")
        self.second = self.commit({"a.py": "zero\none\ntwo\r\nTHREE\n"}, "2022-05-06T23:30:00-05:00")

    def dates(self, sha: str, *ranges: tuple[int, int], src: Source | None = None) -> list[tuple[str, str]]:
        found = self.vcs.line_dates(src or self.src, sha, "a.py", list(ranges))
        return [(found[r].at[:10], found[r].precision if found[r].at else found[r].reason) for r in ranges]

    def test_a_range_has_the_date_of_its_newest_line(self) -> None:
        self.assertEqual(self.dates(self.second, (2, 3), (4, 4), (2, 4), (1, 1)), [
            ("2020-01-01", OR_EARLIER), ("2022-05-06", EXACT), ("2022-05-06", EXACT), ("2022-05-06", EXACT)])
        self.assertEqual(self.dates(self.first, (3, 3)), [("2020-01-01", OR_EARLIER)])

    def test_settings_of_the_user_do_not_change_a_date(self) -> None:
        (self.repo / "skipped").write_text(self.second + "\n", encoding="utf-8")
        (self.repo.parent / "outside").write_text("a line of another file\n", encoding="utf-8")
        user = self.repo.parent / "settings"
        for named, last in (("skipped", ("2022-05-06", EXACT)), ("no-such-file", ("", IGNORE_LIST)), ("../outside", ("", IGNORE_LIST))):
            with self.subTest(named):
                user.write_text(f"[blame]\n showRoot = true\n ignoreRevsFile = {named}\n", encoding="utf-8")
                with mock.patch.dict(os.environ, GIT_CONFIG_GLOBAL=str(user)):
                    self.assertEqual(self.dates(self.second, (4, 4)), [last])
                    if named == "skipped":
                        self.assertEqual(self.dates(self.second, (2, 2)), [("2020-01-01", OR_EARLIER)])

    def test_a_time_zone_that_no_clock_has(self) -> None:
        self.commit({"a.py": "zero\none\ntwo\r\nFOUR\n"}, "2023-01-01T00:00:00Z")
        for zone in ("+5117", "-7530", "+0075"):
            with self.subTest(zone):
                odd = rezone(self.repo, zone)
                self.assertEqual(self.dates(odd, (4, 4), (2, 2)), [("2023-01-01", EXACT), ("2020-01-01", OR_EARLIER)])
                versions = list(self.vcs.dated_versions(self.src, odd, "a.py"))
                self.assertEqual(datetime.fromisoformat(versions[0][0]), datetime(2023, 1, 1, tzinfo=timezone.utc))

    def test_a_range_outside_the_file_does_not_hide_the_others(self) -> None:
        self.assertEqual(self.dates(self.second, (4, 4), (90, 91)), [("2022-05-06", EXACT), ("", UNREADABLE)])

    def test_a_shallow_clone_says_or_earlier(self) -> None:
        shallow = self.repo.parent / "shallow"
        git(self.repo, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(shallow))
        git(shallow, "remote", "set-url", "origin", "https://example.com/s.git")
        src = Source("s", "code", str(shallow), "main")
        self.assertEqual(self.dates(self.second, (2, 2), src=src), [("2022-05-06", OR_EARLIER)])
        old = CodeEvidenceAdapter(self.vcs).source_dates(src, [cited("a.py", 2, "one", self.first), cited("a.py", 3, "three", self.first)])
        self.assertEqual([(d.at[:10], d.precision, d.reason) for d in old], [("2022-05-06", OR_EARLIER, ""), ("", "unknown", SHALLOW)])

    def test_a_renamed_file_keeps_the_dates_of_its_lines(self) -> None:
        git(self.repo, "mv", "a.py", "b.py")
        moved = self.commit({}, "2023-01-01T00:00:00Z")
        self.assertEqual(self.vcs.line_dates(self.src, moved, "b.py", [(4, 4)])[4, 4].at[:10], "2022-05-06")

    def test_the_dated_file_is_the_one_the_path_names(self) -> None:
        self.commit({"app/a.py": "x\n"}, "2021-01-01T00:00:00Z")
        tip = self.commit({"app/app/a.py": "y\n"}, "2024-01-01T00:00:00Z")
        src = Source("s", "code", str(self.repo / "app"), "main")
        found = {p: self.vcs.line_dates(src, tip, p, [(1, 1)])[1, 1].at[:10] for p in ("a.py", "app/a.py")}
        self.assertEqual(found, {"a.py": "2021-01-01", "app/a.py": "2024-01-01"})

    def test_a_commit_that_is_not_on_the_branch_says_so(self) -> None:
        git(self.repo, "checkout", "-q", "-b", "feature")
        ahead = self.commit({"a.py": "zero\none\ntwo\r\nFOUR\n"}, "2023-01-01T00:00:00Z")
        self.assertEqual(self.dated(cited("a.py", 4, "FOUR", ahead), cited("a.py", 4, "THREE", self.second)),
                         [NOT_ON_BRANCH, "2022-05-06"])

    def test_the_date_is_that_of_the_text_as_it_stands_now(self) -> None:
        self.commit({"a.py": "zero\none\ntwo\r\nchanged\n"}, "2023-01-01T00:00:00Z")
        self.assertEqual(self.dated(cited("a.py", 4, "THREE", self.second)), [CHANGED_SINCE])
        self.commit({"a.py": "new\nzero\none\ntwo\r\nTHREE\n"}, "2024-01-01T00:00:00Z")  # put back, one line lower
        self.assertEqual(self.dated(cited("a.py", 4, "THREE", self.second), cited("a.py", 3, "two", self.second)), ["2024-01-01", "2020-01-01"])

    def dated(self, *places: tuple[Locator, Anchor]) -> list[str]:
        return [d.at[:10] or d.reason for d in CodeEvidenceAdapter(self.vcs).source_dates(self.src, list(places))]


def cited(path: str, line: int, text: str, commit: str) -> tuple[Locator, Anchor]:
    return Locator("code", {"path": path, "line": line, "line_end": line}), Anchor("code", {"commit": commit, "sha256": sha256_text(text)})


class DocumentDatesTest(RepoCase):
    def blocks(self, text: str) -> list[tuple[Locator, Anchor]]:
        return [(Locator("doc", dict(c.locator)), Anchor("doc", {"sha256": sha256_text(c.text)}))
                for c in chunk_markdown_sections("s", "guide.md", text)]

    def dates(self, text: str, location: Path | None = None) -> list[str]:
        src = Source("s", "doc", str(location or self.repo / "docs"))
        return [d.at[:10] or d.reason for d in DocEvidenceAdapter().source_dates(src, self.blocks(text))]

    def test_each_block_has_the_date_of_its_own_lines(self) -> None:
        self.commit({"docs/guide.md": DOC}, "2020-01-01T12:00:00Z")
        newer = DOC.replace("goes on", "went on")
        self.commit({"docs/guide.md": newer}, "2021-02-03T12:00:00Z")
        texts = [c.text for c in chunk_markdown_sections("s", "guide.md", newer)]
        wanted = ["2021-02-03" if "went on" in t else "2020-01-01" for t in texts]
        self.assertIn("2021-02-03", wanted)
        self.assertEqual(self.dates(newer), wanted)
        self.assertEqual(self.dates(newer, self.repo / "docs" / "guide.md"), wanted)  # one file as the source

    def test_text_that_is_not_committed_or_not_in_git_says_so(self) -> None:
        self.commit({"docs/guide.md": DOC}, "2020-01-01T12:00:00Z")
        dates = self.dates(DOC + "\nA new end.\n")
        self.assertEqual((dates[0], dates[-1]), ("2020-01-01", NOT_COMMITTED))
        with tempfile.TemporaryDirectory() as plain:
            (Path(plain) / "guide.md").write_text(DOC, encoding="utf-8")
            self.assertEqual(set(self.dates(DOC, Path(plain))), {NO_GIT})


class OtherSourcesTest(unittest.TestCase):
    def test_a_law_says_since_when_it_is_in_force(self) -> None:
        found = LawEvidenceAdapter().source_dates(Source("s", "law", "."), [
            (Locator("law", {}), Anchor("law", {"effective_from": "2025-03-01"})), (Locator("law", {}), Anchor("law", {}))])
        self.assertEqual(found, [SourceDate("2025-03-01", EXACT, meaning=IN_FORCE), unknown()])

    def test_a_web_page_and_a_paper_say_why_there_is_no_date(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / "page.txt"
            page.write_text("A saved page.\n", encoding="utf-8")
            place = Locator("web", {"url": "https://example.com/a", "fragment": ""})
            bare = Source("s", "web", str(page))
            self.assertNotIn("retrieved_at", WebEvidenceAdapter().anchor(bare, place).data)  # never invented
            told = Source("s", "web", str(page), settings_json='{"retrieved_at": "2025-01-02"}')
            self.assertEqual(WebEvidenceAdapter().anchor(told, place).data["retrieved_at"], "2025-01-02")
            cited_page = [(place, Anchor("web", {}))]
            self.assertEqual(WebEvidenceAdapter().source_dates(bare, cited_page), [unknown(NO_PAGE_DATE)])
            self.assertEqual(PaperEvidenceAdapter().source_dates(bare, cited_page), [unknown(NO_PAPER_DATE)])

    def test_only_a_ticket_has_a_version_that_is_a_date(self) -> None:
        at = "2026-01-02T03:04:05.000+0900"
        places = [("jira", at), ("jira", "7"), ("confluence", at), ("figma", "123")]
        found = DesignEvidenceAdapter().source_dates(
            Source("s", "design", "."), [(Locator("design", {"connector": c}), Anchor("design", {"version": v})) for c, v in places])
        self.assertEqual(found, [SourceDate(at, OR_EARLIER, meaning=TICKET), *[unknown(NOT_STORED)] * 3])


class OutdatedSinceTest(RepoCase):
    def test_the_commit_since_which_the_text_is_gone(self) -> None:
        old = "def f():\n    return 1\n"
        first = self.commit({"a.py": old}, "2020-01-01T12:00:00Z")
        self.commit({"a.py": "# moved\n" + old}, "2021-01-01T12:00:00Z")
        self.commit({"a.py": "def f():\n    return 2\n"}, "2022-01-01T12:00:00Z")
        self.commit({"a.py": old}, "2023-01-01T12:00:00Z")  # put back
        adapter, place = CodeEvidenceAdapter(self.vcs), Locator("code", {"path": "a.py", "line": 1, "line_end": 2})
        anchor = Anchor("code", {"commit": first, "sha256": sha256_text("def f():\n    return 1")})
        self.assertEqual(adapter.outdated_since(self.src, place, anchor), "")
        self.commit({"a.py": "def f():\n    return 3\n"}, "2024-01-01T12:00:00Z")
        self.commit({"a.py": "def f():\n    return 4\n"}, "2025-01-01T12:00:00Z")
        self.assertEqual(adapter.outdated_since(self.src, place, anchor)[:10], "2024-01-01")
        never = Anchor("code", {"commit": first, "sha256": sha256_text("something else")})
        self.assertEqual(adapter.outdated_since(self.src, place, never), "")
        git(self.repo, "rm", "-q", "a.py")
        self.commit({}, "2026-01-01T12:00:00Z")
        self.assertEqual(adapter.outdated_since(self.src, place, anchor)[:10], "2024-01-01")

    def test_never_before_the_recorded_text(self) -> None:
        first = self.commit({"a.py": "one\n"}, "2020-01-01T12:00:00Z")
        self.commit({"a.py": "two\n"}, "2015-01-01T12:00:00Z")  # a computer with a wrong clock
        place, anchor = cited("a.py", 1, "one", first)
        self.assertEqual(CodeEvidenceAdapter(self.vcs).outdated_since(self.src, place, anchor), "")

    def test_a_block_of_a_document(self) -> None:
        self.commit({"docs/guide.md": DOC}, "2020-01-01T12:00:00Z")
        self.commit({"docs/guide.md": DOC.replace("goes on", "went on")}, "2021-02-03T12:00:00Z")
        anchor = Anchor("doc", {"sha256": sha256_text("Second rule\ngoes on.")})
        for location, name in ((self.repo / "docs", "guide.md"), (self.repo / "docs" / "guide.md", "any")):
            src = Source("s", "doc", str(location))
            self.assertEqual(DocEvidenceAdapter().outdated_since(src, Locator("doc", {"doc_id": name}), anchor)[:10], "2021-02-03")


class ShownDatesTest(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        git(self.author, "commit", "-q", "--amend", "-m", "v1", at="2020-02-02T12:00:00Z")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        git(self.user, "fetch", "-q")
        git(self.user, "reset", "-q", "--hard", "origin/main")

    def push(self, text: str, at: str) -> None:
        (self.author / "code" / "app.py").write_text(text, encoding="utf-8")
        git(self.author, "commit", "-qam", at, at=f"{at}T12:00:00Z")
        git(self.author, "push", "-q", "origin", "HEAD:main")

    def of_code(self, *extra: str) -> list[dict]:
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json", *extra))
        cited = [ev for fact in packet["facts"] for ev in fact["evidence"]] + packet["edges"]
        return [ev for ev in cited if "app.py" in ev["locator"]]

    def test_changed_and_put_back(self) -> None:
        self.register()
        self.push(CODE_V2, "2024-05-05")
        self.push(CODE_V1, "2025-06-06")
        dates = {ev["source_date"][:10] for ev in self.of_code()}
        self.assertIn("2025-06-06", dates)
        self.assertIn("2025-06-06 커밋", self.ok("answer", "apply_refund"))

    def test_a_changed_original_has_no_date_as_if_it_held_now(self) -> None:
        self.register()
        self.push(CODE_V2, "2025-06-06")
        changed = [ev for ev in self.of_code("--include-stale") if ev.get("drift_status") == "changed"]
        self.assertTrue(changed)
        self.assertEqual({(ev["source_date"], ev["date_unknown_reason"]) for ev in changed}, {("", CHANGED_SINCE)})
        self.assertIn(f"({CHANGED_SINCE})", self.ok("query", "apply_refund", "--include-stale"))

    def test_a_commit_that_left_the_branch_says_so(self) -> None:
        self.register()
        git(self.author, "commit", "-q", "--amend", "-m", "again", at="2021-01-01T12:00:00Z")  # the same text
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        self.assertEqual({(ev["source_date"][:10], ev["date_unknown_reason"]) for ev in self.of_code()}, {("2021-01-01", "")})  # read where it stands now
        (self.author / "code" / "app.py").write_text(CODE_V2, encoding="utf-8")
        git(self.author, "commit", "-qa", "--amend", "-m", "again", at="2021-01-01T12:00:00Z")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        self.assertIn(("", NOT_ON_BRANCH), {(ev["source_date"], ev["date_unknown_reason"]) for ev in self.of_code("--include-stale")})

    def test_a_commit_dated_in_the_future_is_no_fact(self) -> None:
        self.register()
        self.push("# later\n" + CODE_V2, "2024-01-01")
        self.push(CODE_V1, "2099-01-01")
        self.assertIn(IN_FUTURE, {ev["date_unknown_reason"] for ev in self.of_code()})
        self.assertNotIn("2099", self.ok("answer", "apply_refund"))
        self.push(CODE_V2, "2099-01-02")
        self.assertNotIn("changed since", self.ok("answer", "apply_refund"))

    def test_a_changed_original_says_since_when(self) -> None:
        self.register()
        self.push(CODE_V2, "2024-05-05")
        self.assertIn("changed since 2024-05-05)", self.ok("answer", "apply_refund"))
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        self.assertTrue(packet["stale"] and all(e["outdated_since"][:10] == "2024-05-05" and "place" not in e for e in packet["stale"]))

    def test_query_and_answer_show_the_dates_and_store_nothing(self) -> None:
        self.register()
        before = self.dumps()
        shown = self.ok("query", "apply_refund")
        self.assertIn("in this repository since 2020-02-02 or earlier", shown)
        self.assertIn("dates: the last commit that changed the cited lines", shown)
        text = self.ok("answer", "apply_refund")
        self.assertIn("또는 그 이전부터 이 저장소에 있음", text)
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        self.assertEqual(packet["schema_version"], 3)
        pins = [ev for fact in packet["facts"] for ev in fact["evidence"]]
        self.assertTrue(pins and all(ev["date_precision"] == OR_EARLIER and ev["source_date"][:10] == "2020-02-02" for ev in pins), pins)
        self.assertEqual(self.dumps(), before)


if __name__ == "__main__":
    unittest.main()
