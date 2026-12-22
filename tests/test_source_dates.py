"""When the original of a citation last changed: read from git, worded, and shown with the answer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.design_adapter import DesignEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from kagkit.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from kagkit.adapters.vcs.source_files import sha256_text  # noqa: E402
from kagkit.domain.chunking import chunk_markdown_sections  # noqa: E402
from kagkit.domain.model import Anchor, Locator, Source  # noqa: E402
from kagkit.domain.source_date import (  # noqa: E402
    COMMIT_GONE, EXACT, IN_FORCE, NO_GIT, NOT_COMMITTED, NOT_STORED, OR_EARLIER, TICKET, UNREADABLE,
    SourceDate, describe, describe_korean, unknown,
)
from test_fresh_read import GitKBCase  # noqa: E402

NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)
DOC = "# Guide\n\nFirst rule.\n\nSecond rule\ngoes on.\n\n## More\n\nFirst rule.\n"


def git(repo: Path, *args: str, at: str = "2020-01-01T12:00:00+09:00") -> str:
    env = {**os.environ, "GIT_AUTHOR_DATE": at, "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(["git", *who, *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


class WordingTest(unittest.TestCase):
    def test_every_case_is_worded(self) -> None:
        day = "2024-03-02T10:00:00+09:00"
        for when, english, korean in (
            (SourceDate(day, EXACT), "changed 2024-03-02 (2 y 9 m)", "2024-03-02 변경 (2년 9개월 전)"),
            (SourceDate("2026-12-19", EXACT), "changed 2026-12-19 (3 d)", "2026-12-19 변경 (3일 전)"),
            (SourceDate("2026-12-22T01:00:00Z", EXACT), "changed 2026-12-22 (today)", "2026-12-22 변경 (오늘)"),
            (SourceDate("2027-01-01", EXACT), "changed 2027-01-01", "2027-01-01 변경"),
            (SourceDate(day, OR_EARLIER), "in this repository since 2024-03-02 or earlier", "2024-03-02 또는 그 이전부터 이 저장소에 있음"),
            (SourceDate("2025-03-01", EXACT, meaning=IN_FORCE), "in force from 2025-03-01 (1 y 9 m)", "2025-03-01 시행 (1년 9개월 전)"),
            (SourceDate(day, OR_EARLIER, meaning=TICKET), "ticket updated 2024-03-02, this text then or earlier",
             "티켓 수정일 2024-03-02, 이 글은 그날 또는 그 이전"),
            (unknown(NO_GIT), "source date unknown (not in git)", "원본 날짜 알 수 없음 (git 에 없음)"),
            (unknown(COMMIT_GONE), "source date unknown (commit no longer exists)", "원본 날짜 알 수 없음 (커밋이 더는 없음)"),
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
        git(self.repo, "config", "blame.showRoot", "true")
        (self.repo / "skipped").write_text(self.second + "\n", encoding="utf-8")
        git(self.repo, "config", "blame.ignoreRevsFile", "skipped")
        self.assertEqual(self.dates(self.second, (2, 2), (4, 4)), [("2020-01-01", OR_EARLIER), ("2022-05-06", EXACT)])
        git(self.repo, "config", "blame.ignoreRevsFile", "no-such-file")  # then git refuses to blame at all
        self.assertEqual(self.dates(self.second, (4, 4)), [("", UNREADABLE)])

    def test_a_range_outside_the_file_does_not_hide_the_others(self) -> None:
        self.assertEqual(self.dates(self.second, (4, 4), (90, 91)), [("2022-05-06", EXACT), ("", UNREADABLE)])

    def test_a_shallow_clone_says_or_earlier(self) -> None:
        shallow = self.repo.parent / "shallow"
        git(self.repo, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(shallow))
        src = Source("s", "code", str(shallow), "main")
        self.assertEqual(self.dates(self.second, (2, 2), src=src), [("2022-05-06", OR_EARLIER)])
        old = CodeEvidenceAdapter(self.vcs).source_dates(src, [cited("a.py", 1, 1, self.first)])
        self.assertEqual(old, [unknown(UNREADABLE)])  # the clone cannot say that the commit is gone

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

    def test_a_commit_outside_the_history_has_no_date(self) -> None:
        git(self.repo, "reset", "-q", "--hard", self.first)
        found = CodeEvidenceAdapter(self.vcs).source_dates(
            self.src, [cited("a.py", 1, 1, self.first), cited("a.py", 4, 4, self.second), cited("a.py", 1, 1, "0" * 40), cited("a.py", 1, 1, "")])
        self.assertEqual([d.precision for d in found], [OR_EARLIER, "unknown", "unknown", "unknown"])
        self.assertEqual([d.reason for d in found], ["", COMMIT_GONE, COMMIT_GONE, ""])


def cited(path: str, line: int, end: int, commit: str) -> tuple[Locator, Anchor]:
    return Locator("code", {"path": path, "line": line, "line_end": end}), Anchor("code", {"commit": commit})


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

    def test_only_a_ticket_has_a_version_that_is_a_date(self) -> None:
        at = "2026-01-02T03:04:05.000+0900"
        places = [("jira", at), ("jira", "7"), ("confluence", at), ("figma", "123")]
        found = DesignEvidenceAdapter().source_dates(
            Source("s", "design", "."), [(Locator("design", {"connector": c}), Anchor("design", {"version": v})) for c, v in places])
        self.assertEqual(found, [SourceDate(at, OR_EARLIER, meaning=TICKET), *[unknown(NOT_STORED)] * 3])


class ShownDatesTest(GitKBCase):
    def test_query_and_answer_show_the_dates_and_store_nothing(self) -> None:
        self.register()
        before = self.dumps()
        today = datetime.now().astimezone().date().isoformat()
        shown = self.ok("query", "apply_refund")
        self.assertIn(f"in this repository since {today} or earlier", shown)
        self.assertIn("dates: when the cited lines last changed", shown)
        text = self.ok("answer", "apply_refund")
        self.assertIn("또는 그 이전부터 이 저장소에 있음", text)
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        self.assertEqual(packet["schema_version"], 3)
        pins = [ev for fact in packet["facts"] for ev in fact["evidence"]]
        self.assertTrue(pins and all(ev["date_precision"] == OR_EARLIER and ev["source_changed_at"][:10] == today for ev in pins), pins)
        self.assertEqual(self.dumps(), before)


if __name__ == "__main__":
    unittest.main()
