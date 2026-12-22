"""Since when a row says what it says, read from the history of the KB's own dumps."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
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
from kagkit.domain.record_date import RecordDate, describe_record, describe_record_korean  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402
from test_source_dates import git  # noqa: E402


def node(name: str = "a", summary: str = "one", **more: str) -> dict:
    return {"id": f"fn.s/{name}.py::it's", "type": "function", "label": name, "summary": summary, "attrs_json": "{}",
            "origin": "extract", "confidence": "heuristic", **more}


def proof(name: str = "a", text: str = "t1", commit: str = "c1", seq: int = 1, line: int = 1) -> dict:
    return {"row_key": f"node:fn.s/{name}.py::it's", "seq": seq, "kind": "code", "source": "s",
            "locator_json": json.dumps({"path": f"{name}.py", "line": line}), "anchor_json": json.dumps({"commit": commit, "sha256": text})}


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
        rows = self.codec.read(str(kb / "dumps"))
        said = [("node", n, [e for e in rows.table("evidence") if e["row_key"] == f"node:{n['id']}"]) for n in rows.table("node")]
        return describe_record(date_records(said, self.codec, GitDumpHistory(kb / "dumps"))[f"node:fn.s/{name}.py::it's"])

    def test_only_what_the_row_says_moves_the_date(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        self.assertEqual(self.date(), "written 2021-01-01")
        self.write([node(confidence="confirmed"), node("b")], [proof(commit="c2", line=9), proof("b")], "2022-01-01")
        self.assertEqual((self.date(), self.date("b")), ("written 2021-01-01", "written 2022-01-01"))
        self.write([node(summary="two")], [proof(commit="c2")], "2023-01-01")
        self.assertEqual(self.date(), "written 2023-01-01, first recorded 2021-01-01")
        self.write([node(summary="two")], [proof(text="t2", commit="c3")], "2024-01-01")
        self.assertEqual(self.date(), "written 2024-01-01, first recorded 2021-01-01")

    def test_numbering_the_evidence_anew_is_no_change(self) -> None:
        self.write([node()], [proof(), proof(text="t2", seq=2)], "2021-01-01")
        self.write([node()], [proof(text="t2", seq=1)], "2022-01-01")
        self.assertEqual(self.date(), "written 2021-01-01")

    def test_not_committed_until_it_is(self) -> None:
        self.write([node()], [proof()])
        self.assertEqual(self.date(), "not committed yet")
        self.commit("2021-01-01")
        self.assertEqual(self.date(), "written 2021-01-01")
        self.write([node(summary="two")], [proof()])
        self.assertEqual(self.date(), "not committed yet, first recorded 2021-01-01")

    def test_where_the_history_begins_the_row_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        for name in ("renamed", "shallow", "imported"):
            with self.subTest(name):
                if name == "renamed":
                    git(self.repo, "mv", "my kb", "kb2")
                    self.commit("2022-01-01")
                    self.assertEqual(self.date(kb=self.repo / "kb2"), "written 2022-01-01 or earlier")
                elif name == "shallow":
                    git(self.repo, "clone", "-q", "--depth", "1", self.repo.as_uri(), str(self.repo.parent / "shallow"))
                    self.assertEqual(self.date(kb=self.repo.parent / "shallow" / "kb2"), "written 2022-01-01 or earlier")
                else:
                    other = self.repo.parent / "other"
                    other.mkdir()
                    git(other, "init", "-q", "-b", "main")
                    shutil.copytree(self.repo / "kb2", other / "kb")
                    git(other, "add", "-A")
                    git(other, "commit", "-qm", "import", at="2023-01-01T00:00:00Z")
                    self.assertEqual(self.date(kb=other / "kb"), "written 2023-01-01 or earlier")

    def test_ids_that_moved_may_be_older(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        (self.kb / "id-migration-1234.json").write_text("{}", encoding="utf-8")
        self.write([node("b")], [proof("b")], "2022-01-01")
        self.assertEqual(self.date("b"), "written 2022-01-01 or earlier")

    def test_the_next_question_reads_only_new_commits(self) -> None:
        kept = FolderReadings(self.repo.parent / "cache" / "kag" / "records", self.kb)
        asked: list[str] = []

        class Watched(GitDumpHistory):
            def added_lines(self, since="", wanted=None):
                asked.append(since)
                return super().added_lines(since, wanted)

        def date() -> str:
            rows = self.codec.read(str(self.kb / "dumps"))
            said = [("node", n, rows.table("evidence")) for n in rows.table("node")]
            plain = date_records(said, self.codec, GitDumpHistory(self.kb / "dumps"))
            found = date_records(said, self.codec, Watched(self.kb / "dumps"), kept)
            self.assertEqual(found, plain)
            return describe_record(next(iter(found.values())))

        self.write([node()], [proof()], "2021-01-01")
        first = git(self.repo, "rev-parse", "HEAD")
        self.assertEqual(date(), "written 2021-01-01")
        self.assertEqual(date(), "written 2021-01-01")
        self.assertEqual(asked, [""])
        self.write([node(summary="two")], [proof()])
        self.assertEqual(date(), "not committed yet, first recorded 2021-01-01")
        self.commit("2022-01-01")  # the dumps stay as they are: only the commit is new
        self.assertEqual(date(), "written 2022-01-01, first recorded 2021-01-01")
        self.assertEqual(asked, ["", first])
        git(self.repo, "commit", "-q", "--amend", "-m", "again", "--date", "2023-01-01T12:00:00Z")
        self.assertEqual(date(), "written 2023-01-01, first recorded 2021-01-01")
        self.assertEqual(asked, ["", first, ""])  # the kept commit left the history: everything again
        for file in kept.kept.glob("*.json"):
            file.write_text("damaged", encoding="utf-8")
        self.assertEqual(date(), "written 2023-01-01, first recorded 2021-01-01")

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
        self.assertEqual(self.date(), "written 2024-01-01, first recorded 2021-01-01")  # written while solving it
        self.assertEqual(self.date("b"), "written 2022-01-01")  # not the day it was merged

    def test_settings_of_the_user_do_not_change_it(self) -> None:
        self.write([node()], [proof()], "2021-01-01")
        for name, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("color.ui", "always"), ("log.showSignature", "true"),
                            ("diff.external", "false"), ("log.date", "relative"), ("diff.context", "9")):
            git(self.repo, "config", name, value)
        (self.repo / ".gitattributes").write_text("*.sql binary\n", encoding="utf-8")
        self.assertEqual(self.date(), "written 2021-01-01")

    def test_no_history_says_so(self) -> None:
        with tempfile.TemporaryDirectory() as plain:
            rows = Rows.empty()
            rows.set_table("node", [node()])
            self.codec.write(str(Path(plain) / "dumps"), rows)
            self.assertEqual(self.date(kb=Path(plain)), "record date unknown")

    def test_korean(self) -> None:
        for when, text in (
            (RecordDate("2024-01-01", "exact", "2024-01-01", "exact"), "2024-01-01 기록"),
            (RecordDate("2024-01-01", "exact", "2021-01-01", "or_earlier"), "2024-01-01 기록, 처음 기록 2021-01-01 또는 그 이전"),
            (RecordDate("2024-01-01", "or_earlier", "2024-01-01", "or_earlier"), "2024-01-01 또는 그 이전 기록"),
            (RecordDate(recorded_unknown_reason="not committed yet"), "기록 날짜 알 수 없음 (아직 커밋 안 됨)"),
        ):
            self.assertEqual(describe_record_korean(when), text)


class ShownTest(GitKBCase):
    def test_query_and_answer_show_it(self) -> None:
        self.kb = self.user / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()
        self.assertIn("; not committed yet", self.ok("query", "apply_refund"))
        git(self.user, "add", "-A")
        git(self.user, "commit", "-qm", "kb", at="2025-06-07T00:00:00Z")
        self.assertIn("; written 2025-06-07 or earlier", self.ok("query", "apply_refund"))
        self.assertIn("2025-06-07 또는 그 이전 기록", self.ok("answer", "apply_refund"))
        packet = json.loads(self.ok("answer", "apply_refund", "--format", "json"))
        nodes = [f for f in packet["facts"] if f["type"] != "chunk"]
        self.assertTrue(nodes)
        self.assertEqual({(f["recorded_at"][:10], f["recorded_precision"]) for f in nodes}, {("2025-06-07", "or_earlier")})


if __name__ == "__main__":
    unittest.main()
