"""Since when a row says what it says, read from the history of the KB's own dumps."""

from __future__ import annotations

import ast
import json
import shutil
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

from kagkit.adapters.cache.reading_cache import FolderReadings  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from kagkit.application.record_dates_uc import date_records  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.source_date import IN_FUTURE  # noqa: E402
from kagkit.domain.record_date import RecordDate, describe_record, describe_record_korean  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402
from test_source_dates import git  # noqa: E402


def node(name: str = "a", summary: str = "one", **more: str) -> dict:
    return {"id": f"fn.s/{name}.py::it's", "type": "function", "label": name, "summary": summary, "attrs_json": "{}",
            "origin": "extract", "confidence": "heuristic", **more}


def proof(name: str = "a", text: str = "t1", commit: str = "c1", seq: int = 1, line: int = 1) -> dict:
    return {"row_key": f"node:fn.s/{name}.py::it's", "seq": seq, "kind": "code", "source": "s",
            "locator_json": json.dumps({"path": f"{name}.py", "line": line}), "anchor_json": json.dumps({"commit": commit, "sha256": text})}


def key(name: str = "a") -> str:
    return f"node:fn.s/{name}.py::it's"


class RecordDatesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.kb = self.repo / "my kb"
        self.codec = SqlDumpCodec()
        self.write([], [], "2020-01-01")  # an empty KB comes first

    def write(self, nodes: list[dict], evidence: list[dict], day: str = "") -> None:
        rows = Rows.empty()
        rows.set_table("source", [{"name": "s", "kind": "code", "location": "../s", "main_branch": "main", "settings_json": "{}"}])
        rows.set_table("node", nodes)
        rows.set_table("evidence", evidence)
        self.codec.write(str(self.kb / "dumps"), rows)
        if day:
            self.commit(day)

    def commit(self, day: str, *args: str) -> None:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", day, "--allow-empty", *args, at=f"{day}T12:00:00+09:00")

    def date(self, name: str = "a", kb: Path | None = None) -> str:
        kb = kb or self.kb
        found = date_records([key(name)], self.codec, GitDumpHistory(kb / "dumps"), datetime.now(timezone.utc))[key(name)]
        return describe_record(found).removeprefix("in this KB: ")

    def test_only_what_the_row_says_moves_the_date(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node(confidence="confirmed"), node("b")], [proof(commit="c2", line=9), proof("b")], "2022-01-01")
        self.assertEqual((self.date(), self.date("b")), ("committed 2021-01-01", "committed 2022-01-01"))
        self.write([node(summary="two")], [proof(commit="c2")], "2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node(summary="two")], [proof(text="t2", commit="c3")], "2024-01-01")
        self.assertEqual(self.date(), "committed 2024-01-01, first committed 2021-01-01")

    def test_the_evidence_belongs_to_what_the_row_says(self) -> None:
        both = [proof(), proof(text="t2", seq=2)]
        self.write([node()], both, "2021-01-01")
        self.write([node()], [proof(text="t2", seq=1), proof(seq=2)], "2022-01-01")  # numbered anew
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node()], [proof(text="t2", seq=1)])  # one is gone, and so the review no longer fits
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")
        self.commit("2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")

    def test_old_content_that_is_not_committed_again(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node()], [proof()])
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")

    def test_a_date_in_the_future_is_no_fact(self) -> None:
        self.write([node()], [proof()], "2099-01-01")
        self.assertEqual(self.date(), f"date unknown ({IN_FUTURE})")

    def test_a_text_that_came_back_counts_from_its_return(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node()], [proof(commit="c2")], "2023-01-01")
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node(confidence="confirmed")], [proof(commit="c3", seq=2)], "2023-06-01")  # no break
        self.assertEqual(self.date(), "committed 2023-01-01, first committed 2021-01-01")
        self.write([node()], [proof(text="t2")], "2024-01-01")
        self.write([node()], [proof()], "2025-01-01")  # the same for a cited text
        self.assertEqual(self.date(), "committed 2025-01-01, first committed 2021-01-01")
        self.write([], [], "2025-06-01")
        self.write([node()], [proof()], "2026-01-01")  # and for a row that was gone
        self.assertEqual(self.date(), "committed 2026-01-01, first committed 2021-01-01")

    def test_not_committed_until_it_is(self) -> None:
        self.write([node()], [proof()])
        self.assertEqual(self.date(), "not committed yet")
        self.commit("2021-01-01")
        self.assertEqual(self.date(), "committed 2021-01-01")
        self.write([node(summary="two")], [proof()])
        self.assertEqual(self.date(), "not committed yet, first committed 2021-01-01")

    def test_where_the_history_begins_the_row_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        for name in ("renamed", "shallow", "imported"):
            with self.subTest(name):
                if name == "renamed":
                    git(self.repo, "mv", "my kb", "kb2")
                    self.commit("2022-01-01")
                    self.assertEqual(self.date(kb=self.repo / "kb2"), "committed 2022-01-01 or earlier")
                elif name == "shallow":
                    git(self.repo, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(self.repo.parent / "shallow"))
                    git(self.repo.parent / "shallow", "remote", "set-url", "origin", "https://example.com/kb.git")
                    self.assertEqual(self.date(kb=self.repo.parent / "shallow" / "kb2"), "committed 2022-01-01 or earlier")
                else:
                    other = self.repo.parent / "other"
                    other.mkdir()
                    git(other, "init", "-q", "-b", "main")
                    shutil.copytree(self.repo / "kb2", other / "kb")
                    git(other, "add", "-A")
                    git(other, "commit", "-qm", "import", at="2023-01-01T00:00:00Z")
                    self.assertEqual(self.date(kb=other / "kb"), "committed 2023-01-01 or earlier")

    def test_ids_that_moved_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        (self.kb / "id-migration-1234.json").write_text("{}", encoding="utf-8")
        self.write([node("b")], [proof("b")], "2022-01-01")
        self.assertEqual(self.date("b"), "committed 2022-01-01 or earlier")

    def test_the_next_question_reads_only_new_commits(self) -> None:
        kept = FolderReadings(self.repo.parent / "cache" / "kag" / "records", self.kb)
        asked: list[str] = []

        class Watched(GitDumpHistory):
            def changes(self, since="", wanted=None):
                asked.append(since)
                return super().changes(since, wanted)

        def date() -> str:
            now = datetime.now(timezone.utc)
            plain = date_records([key()], self.codec, GitDumpHistory(self.kb / "dumps"), now)
            found = date_records([key()], self.codec, Watched(self.kb / "dumps"), now, kept)
            self.assertEqual(found, plain)
            return describe_record(found[key()]).removeprefix("in this KB: ")

        self.write([node()], [proof()], "2021-01-01")
        first = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(date(), "committed 2021-01-01")
        self.assertEqual(date(), "committed 2021-01-01")
        self.assertEqual(asked, [""])
        self.write([node(summary="two")], [proof()])
        self.assertEqual(date(), "not committed yet, first committed 2021-01-01")
        self.commit("2022-01-01")  # the dumps stay as they are: only the commit is new
        self.assertEqual(date(), "committed 2022-01-01, first committed 2021-01-01")
        self.assertEqual(asked, ["", first])
        git(self.repo, "commit", "-q", "--amend", "-m", "again", at="2023-01-01T12:00:00Z")
        self.assertEqual(date(), "committed 2023-01-01, first committed 2021-01-01")
        self.assertEqual(asked, ["", first, ""])  # the kept commit left the history: everything again
        for file in kept.kept.glob("*.json"):
            file.write_text("damaged", encoding="utf-8")
        self.assertEqual(date(), "committed 2023-01-01, first committed 2021-01-01")

    def test_merges(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write([node(summary="side"), node("b")], [proof(), proof("b")], "2022-01-01")
        git(self.repo, "checkout", "-q", "main")
        self.write([node(summary="main")], [proof()], "2023-01-01")
        with self.assertRaises(subprocess.CalledProcessError) as stopped:
            git(self.repo, "merge", "-q", "side")
        self.assertEqual(stopped.exception.returncode, 1)  # a conflict
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").is_file())
        for file in (self.kb / "dumps").glob("*.sql"):
            file.unlink()
        self.write([node(summary="both"), node("b")], [proof(), proof("b")], "2024-01-01")
        self.assertEqual(len(git(self.repo, "log", "-1", "--format=%P").split()), 2)
        self.assertEqual(self.date(), "committed 2024-01-01, first committed 2021-01-01")  # written while solving it
        self.assertEqual(self.date("b"), "committed 2022-01-01")  # not the day it was merged

    def test_a_change_undone_on_a_branch_does_not_touch_the_other(self) -> None:
        kept = FolderReadings(self.repo.parent / "cache" / "kag" / "records", self.kb)
        self.write([node()], [proof()], "2021-01-01")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write([node(summary="two")], [proof()], "2022-01-01")
        self.write([node(), node("b")], [proof(), proof("b")], "2022-06-01")
        git(self.repo, "checkout", "-q", "main")
        (self.repo / "other.txt").write_text("x", encoding="utf-8")
        self.commit("2023-01-01")
        now, history = datetime.now(timezone.utc), GitDumpHistory(self.kb / "dumps")
        self.assertEqual(date_records([key()], self.codec, history, now, kept)[key()].recorded_at[:4], "2021")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2024-01-01T00:00:00Z")
        self.assertEqual(self.date("b"), "committed 2022-06-01")
        # The branch began before the commit that was kept: a full reading gives the same.
        asked = [key("a"), key("b")]
        self.assertEqual(date_records(asked, self.codec, history, now, kept), date_records(asked, self.codec, history, now))

    def test_the_first_commit_is_the_oldest_on_any_branch(self) -> None:
        for older, newer in (("side", "main"), ("main", "side")):
            with self.subTest(older):
                name = f"of {older}"
                git(self.repo, "checkout", "-q", "-B", "side")
                git(self.repo, "checkout", "-q", older)
                self.write([node(name)], [], "2021-02-01")
                git(self.repo, "checkout", "-q", newer)
                self.write([node(name)], [], "2021-04-01")
                git(self.repo, "checkout", "-q", "main")
                git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side", at="2021-05-01T12:00:00Z")
                self.write([node(name, summary="two")], [], "2022-01-01")
                self.assertEqual(self.date(name), "committed 2022-01-01, first committed 2021-02-01")

    def test_no_history_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as plain:
            rows = Rows.empty()
            rows.set_table("node", [node()])
            self.codec.write(str(Path(plain) / "dumps"), rows)
            self.assertEqual(self.date(kb=Path(plain)), "date unknown (not in git)")

    def test_korean(self) -> None:
        for when, text in (
            (RecordDate("2024-01-01", "exact", "2024-01-01", "exact"), "위키에 2024-01-01 커밋"),
            (RecordDate("2024-01-01", "exact", "2021-01-01", "or_earlier"), "위키에 2024-01-01 커밋, 처음은 2021-01-01 또는 그 이전"),
            (RecordDate("2024-01-01", "or_earlier", "2024-01-01", "or_earlier"), "위키에 2024-01-01 또는 그 이전 커밋"),
            (RecordDate(recorded_unknown_reason="not committed yet"), "위키에 날짜 알 수 없음 (아직 커밋 안 됨)"),
        ):
            self.assertEqual(describe_record_korean(when), text)


class ShownTest(GitKBCase):
    def test_query_and_answer_show_it(self) -> None:
        self.kb = self.user / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()
        self.assertIn("; in this KB: not committed yet", self.ok("query", "apply_refund"))
        git(self.user, "add", "-A")
        git(self.user, "commit", "-qm", "kb", at="2025-06-07T00:00:00Z")
        self.assertIn("; in this KB: committed 2025-06-07 or earlier", self.ok("query", "apply_refund"))
        self.assertIn("위키에 2025-06-07 또는 그 이전 커밋", self.ok("answer", "apply_refund"))
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        nodes = [f for f in packet["facts"] if f["type"] != "chunk"]
        self.assertTrue(nodes)
        self.assertTrue(packet["edges"])  # a relation in an answer carries more than what is stored
        self.assertEqual({(f["recorded_at"][:10], f["recorded_precision"]) for f in nodes + packet["edges"]}, {("2025-06-07", "or_earlier")})


class KeptReadingTest(unittest.TestCase):
    def test_everything_the_reading_rests_on_decides_whether_it_is_still_valid(self) -> None:
        from scripts._wiring import RECORD_READERS

        # These find the commit, refuse to write, or word a date; none of them reads the history.
        others = {"kagkit/adapters/vcs/git_vcs.py", "kagkit/domain/redaction.py", "kagkit/domain/validator.py", "kagkit/domain/source_date.py",
                  "kagkit/ports/protocols.py", "kagkit/ports/route_map.py",
                  "kagkit/adapters/vcs/trust.py", "kagkit/adapters/vcs/inside.py", "kagkit/adapters/vcs/git_facts.py"}
        used = set(RECORD_READERS)
        for file in RECORD_READERS:
            for part in ast.walk(ast.parse((ROOT / file).read_text(encoding="utf-8"))):
                if isinstance(part, ast.ImportFrom) and (part.module or "").startswith("kagkit"):
                    place = str(part.module).replace(".", "/")
                    used |= {f"{place}/{a.name}.py" for a in part.names} if (ROOT / place).is_dir() else {f"{place}.py"}
        self.assertEqual(used - others, set(RECORD_READERS))


if __name__ == "__main__":
    unittest.main()
