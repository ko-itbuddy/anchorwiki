"""What a member of a team reads at first: a repository that was never cloned, a fact that lost its proof, a server that does not answer."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.domain.model import SourceUnreachableError
from scripts import add_source, answer, check, init, promote, query, record, review, update
from tests.test_peers import run
from tests.hashes import read_of  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class MessagesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.top / "config"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}))
        self.kb, self.shop, self.notes = self.top / "team" / "kb", self.top / "shop", self.top / "notes"
        self.shop.mkdir()
        self.notes.mkdir()
        (self.notes / "refund.md").write_text("# Refund\n\nA refund takes seven days.\n", encoding="utf-8")
        self.do(init, 0, "--pack", str(ROOT / "packs" / "code-repo"), "--name", "team", "--visibility", "private")
        self.do(add_source, 0, "notes", str(self.notes), "--kind", "doc")

    def do(self, command, code: int | None, *args: str) -> str:
        got, said = run(command, *args, "--kb", str(self.kb))
        if code is not None:
            self.assertEqual(got, code, said)
        self.assertNotIn("Traceback", said)
        return said

    def as_a_new_member(self) -> None:
        os.environ["GUNGYE_WIKI_CONFIG_DIR"], os.environ["GUNGYE_WIKI_CACHE_DIR"] = str(self.top / "config-two"), str(self.top / "cache-two")
        shutil.rmtree(self.kb / ".state", ignore_errors=True)

    def test_a_folder_that_was_never_here_is_not_to_be_trusted_but_fetched(self) -> None:
        self.do(update, 0)
        self.as_a_new_member()
        self.assertIn("names places outside its own repository", self.do(query, 4, "refund"))  # it is there, so it is asked about
        shutil.rmtree(self.notes)
        for command in (query, answer):
            with self.subTest(command=command.__name__):
                said = self.do(command, 0, "refund")
                self.assertNotIn("accept", said)
                self.assertRegex(said, r"notes, not on this computer: put it at \S*notes, seen from the folder of the knowledge base")
        self.assertNotIn("accept", self.do(check, None))

    def test_a_folder_that_cannot_be_looked_at_is_asked_about(self) -> None:
        if not hasattr(os, "geteuid") or os.geteuid() == 0:
            self.skipTest("the rights of a folder keep nobody out here")
        shut = self.top / "shut"
        (shut / "in").mkdir(parents=True)
        self.do(add_source, 0, "in", str(shut / "in"), "--kind", "doc")
        self.as_a_new_member()
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o755)
        self.assertRegex(self.do(query, 4, "refund"), r"outside its own repository: \S*shut")

    def test_a_confirmed_fact_that_is_stale_is_not_called_a_new_kb(self) -> None:
        row = {"id": "rule.refund", "type": "policy_rule", "label": "refund", "summary": "A refund takes seven days.", "attrs_json": {"doc_id": "refund.md"},
               "origin": "agent", "confidence": "heuristic"}
        self.do(record, 0, "node", "--json", json.dumps(row), "--evidence", "notes:refund.md:Refund")
        key = "node:rule.refund"
        self.do(review, 0, "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read the line")
        self.do(promote, 0, key)
        self.assertIn("ok C9_confirmed_reviewed", self.do(check, None))
        (self.notes / "refund.md").write_text("# Refund\n\nA refund takes nine days.\n", encoding="utf-8")
        self.do(update, None)
        line = next(line for line in self.do(check, 1).splitlines() if "C9_confirmed_reviewed" in line)
        self.assertNotIn("new KB", line)
        for part in ("FAIL", "no fact is confirmed now", key, "scripts/review.py next", "scripts/promote.py"):
            self.assertIn(part, line)

    def test_a_server_that_does_not_answer_is_no_missing_folder(self) -> None:
        self.do(update, 0)

        def fails(self_, name, *args, **more):
            raise SourceUnreachableError(f"source {name!r}: git fetch origin failed: https://git.example.com/team/notes.git does not answer")

        with mock.patch("gungye_wiki.adapters.vcs.worktree_snapshot.GitWorktreeSnapshotter.snapshot", fails):
            said = self.do(update, 4)
        self.assertIn("https://git.example.com/team/notes.git does not answer", said)
        for wrong in ("kag-not-reached", "Bring the folder back", "not on this computer"):
            self.assertNotIn(wrong, said)
        self.assertIn("its remote could not be reached", said)


if __name__ == "__main__":
    unittest.main()
