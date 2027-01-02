"""C9 where `kb.toml` says why nothing is confirmed: a warning with the reason and the count, and exit code 0."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.checks import confirmed_reviewed
from gungye_wiki.domain.model import Rows
from scripts import build, check, review
from tests.test_documents import Wiki
from tests.test_map_kb import run as run_script

WHY = "a person confirms them after the move"


class Deferred(Wiki):
    def setUp(self) -> None:
        super().setUp()
        self.update()
        self.pass_a_review()
        self.toml = Path(self.kb) / "kb.toml"
        self.plain = self.toml.read_text(encoding="utf-8")

    def pass_a_review(self) -> None:
        """A fact that a review passed and nobody confirmed: from here on C9 fails."""
        code, out, err = run_script(review.main, "next", "--kb", self.kb)
        item = json.loads(out)
        done = run_script(review.main, "add", "--kb", self.kb, "--row-key", item["row_key"], "--verdict", "pass",
                          "--reason", "read it", "--sha256", item["row_sha256"])
        self.assertEqual(done[0], 0, done)
        self.assertEqual(run_script(build.main, "--kb", self.kb)[0], 0)

    def check(self, declared: str | None = None) -> tuple[int, str, str]:
        """(how check ended, its line about C9, all it printed)."""
        self.toml.write_text(self.plain + (f"\n[check]\ndefer_promotion = {declared}\n" if declared is not None else ""), encoding="utf-8")
        code, out, err = run_script(check.main, "--kb", self.kb)
        lines = [line for line in (out + err).splitlines() if "C9_confirmed_reviewed" in line]
        self.assertEqual(len(lines), 1, out + err)
        return code, lines[0], out + err

    def test_the_declaration_alone_turns_the_failure_into_a_warning(self) -> None:
        code, line, said = self.check()
        self.assertEqual((code, line.split()[0]), (1, "FAIL"), said)
        code, line, said = self.check(f'"{WHY}"')
        self.assertEqual((code, line.split()[0]), (0, "WARN"), said)
        self.assertIn(WHY, line)
        self.assertIn("0 confirmed, 1 passed a review", line)
        self.assertNotIn("this version does not read", said)

    def test_an_empty_reason_does_not_count(self) -> None:
        for empty in ('""', '"   "'):
            with self.subTest(empty):
                code, line, said = self.check(empty)
                self.assertEqual((code, line.split()[0]), (1, "FAIL"), said)

    def test_a_reason_that_is_no_text_is_told(self) -> None:
        self.toml.write_text(self.plain + "\n[check]\ndefer_promotion = true\n", encoding="utf-8")
        code, out, err = run_script(check.main, "--kb", self.kb)
        self.assertNotEqual(code, 0)
        self.assertIn('[check] takes defer_promotion = "<why>"', out + err)


class TheCheck(unittest.TestCase):
    def test_a_confirmed_row_without_a_review_still_fails(self) -> None:
        node = {"id": "rule.a", "type": "Rule", "label": "a", "summary": None, "attrs_json": "{}", "origin": "ai",
                "confidence": "confirmed"}
        rows = Rows()
        rows.set_table("node", [node])
        found = confirmed_reviewed(rows, WHY)
        self.assertFalse(found.ok, found.detail)


if __name__ == "__main__":
    unittest.main()
