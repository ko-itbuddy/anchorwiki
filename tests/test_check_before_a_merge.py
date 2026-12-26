"""`check.py --as-merged` on what a merge leaves."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import build, check, delete, record
from tests.test_fresh_read import git
from tests.test_map_kb import run
from tests.two_computers import SHELF, TwoComputers

PLACE = "rules:loans.md:Period"
ARTICLE = {"id": "article.period", "type": "article", "label": "Period", "summary": "How long a loan is.",
           "attrs_json": {"number": "1"}, "origin": "agent", "confidence": "heuristic"}
RELATION = {"src": ARTICLE["id"], "rel": "requires", "dst": SHELF["id"], "origin": "agent", "confidence": "heuristic", "attrs_json": {}}


class AsMergedTest(TwoComputers):
    def setUp(self) -> None:
        super().setUp()
        self.wiki = self.home / "one" / "wiki"
        self.files = self.wiki / "kb" / "dumps"

    def commit(self, words: str) -> None:
        git(self.wiki, "add", "-A")
        git(self.wiki, "commit", "-qm", words)

    def says(self, *words: str, code: int, computer: str = "one") -> str:
        with self.on(computer) as kb:
            done, out, err = run(check.main, "--as-merged", *words, "--kb", str(kb))
        self.assertEqual(done, code, "\n".join(line for line in (out + err).splitlines() if not line.startswith("ok ")))
        return out

    def relate(self) -> None:
        self.does("one", record, "node", "--json", json.dumps(ARTICLE), "--evidence", PLACE)
        self.does("one", record, "edge", "--json", json.dumps(RELATION), "--evidence", PLACE)

    def test_a_relation_to_an_item_that_is_not_there_is_named_with_its_line(self) -> None:
        self.relate()
        self.assertIn("ok C23_files_made_anew", self.says(code=0))
        nodes = self.files / "node.sql"
        lines = nodes.read_text(encoding="utf-8").splitlines(keepends=True)
        nodes.write_text("".join(line for line in lines if SHELF["id"] not in line), encoding="utf-8", newline="\n")
        edges = (self.files / "edge.sql").read_text(encoding="utf-8").splitlines()
        number = next(n for n, line in enumerate(edges, start=1) if SHELF["id"] in line)
        for words in (("--as-merged",), ("--gate", "merge")):
            with self.subTest(words=words):
                said = self.does("one", check, *words, code=1)
                self.assertIn(f"FAIL dumps/edge.sql:{number}: ", said)
                self.assertIn("FAIL C23_files_made_anew", said)
                self.assertNotIn("C7_", said)

    def test_two_requests_that_pass_alone_and_do_not_fit_together(self) -> None:
        git(self.wiki, "checkout", "-qb", "takes-out")
        self.does("one", delete, f"node:{SHELF['id']}", "--reason", "no such shelf", "--apply")
        self.does("one", build)
        self.commit("takes it out")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "main")
        git(self.wiki, "checkout", "-qb", "relates")
        self.relate()
        self.commit("relates to it")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "main")
        git(self.wiki, "merge", "-q", "--no-edit", "takes-out")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "relates")
        git(self.wiki, "merge", "-q", "--no-edit", "main")  # git finds nothing to ask: the lines stand in different places
        self.assertIn("FAIL dumps/", self.says(code=1))

    def test_a_merged_wiki_gives_another_computer_the_rows_of_its_files(self) -> None:
        self.relate()
        self.commit("relates")
        self.says(code=0)
        self.clone("two", "wiki", "rules")
        self.assertIn("ok C23_files_made_anew", self.says(code=0, computer="two"))
        for file in sorted(self.files.rglob("*.sql")):
            there = self.home / "two" / "wiki" / "kb" / "dumps" / file.relative_to(self.files)
            self.assertEqual(there.read_text(encoding="utf-8"), file.read_text(encoding="utf-8"), file.name)

    def test_a_line_that_sqlite_writes_otherwise_is_named(self) -> None:
        sources = self.files / "source.sql"
        text = sources.read_text(encoding="utf-8")
        sources.write_text(text.replace(") VALUES (", ") VALUES  (", 1), encoding="utf-8", newline="\n")
        self.assertIn("dumps/source.sql:1: ", self.says(code=1))

    def test_an_original_that_is_not_here_is_counted_and_never_passed(self) -> None:
        git(self.home, "clone", "-q", str(self.wiki), str(self.home / "three" / "wiki"))
        git(self.home / "three" / "wiki", "remote", "remove", "origin")
        every = r"NOT LOOKED AT: ([1-9]\d*) of \1 piece\(s\) of evidence"
        said = self.says(code=1, computer="three")
        self.assertRegex(said, every)
        self.assertIn("This fails. Give this computer the original", said)
        said = self.says("--may-be-unread", "rules", code=0, computer="three")
        self.assertRegex(said, every)
        self.assertNotIn("This fails", said)
        self.assertRegex(said, r"WARN C7_evidence_current 0 of (\d+), \1 not looked at")
        self.assertIn("names no source", self.says("--may-be-unread", "rules", "--may-be-unread", "ruels", code=1, computer="three"))
        self.assertNotIn("NOT LOOKED AT", self.says("--may-be-unread", "rules", code=0), "an original that is here is looked at")


if __name__ == "__main__":
    unittest.main()
