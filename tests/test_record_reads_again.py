"""`record` with evidence at a place that is newer than the pieces read last: the source is read again, then written."""

from __future__ import annotations

import json
import unittest

from scripts import record
from tests.living_codec import said_by_files  # noqa: E402
from tests.test_committed_only import Folder, run_script
from tests.test_fresh_read import DOC_V1, GitKBCase, commit_push, git

ROW = {"id": "policy_rule:x", "type": "policy_rule", "label": "rx", "summary": "s",
       "attrs_json": json.dumps({"doc_id": "a.md"}), "confidence": "heuristic", "origin": "owner"}
# The heading stands below another one and is written alone: only the pieces can complete it.
NEW_PART = "\n## 환불\n\n환불 문장이다.\n"


class ALocalFolder(Folder):
    def setUp(self) -> None:
        super().setUp()
        self.commit()
        self.add()
        self.update()

    def grow(self) -> None:
        self.write("a.md", (self.docs / "a.md").read_text(encoding="utf-8") + NEW_PART)

    def record(self) -> tuple[int, str]:
        code, out, err = run_script(record.main, "node", "--json", json.dumps(ROW), "--evidence", "docs:a.md:환불", "--kb", self.kb)
        return code, out + err

    def test_a_paragraph_committed_after_the_last_reading_is_recorded(self) -> None:
        self.grow()
        self.commit()
        code, said = self.record()
        self.assertEqual(code, 0, said)
        self.assertIn("note record source 'docs' was read again", said)
        self.assertIn("환불 문장", self.stored())
        self.assertIn("policy_rule:x", self.stored())

    def test_one_that_is_not_committed_is_refused_with_what_to_do(self) -> None:
        self.grow()
        code, said = self.record()
        self.assertEqual(code, 2, said)
        self.assertIn("doc block not found", said)
        self.assertIn("commit it, push it", said)
        self.assertNotIn("환불 문장", self.stored())
        self.assertNotIn("policy_rule:x", self.stored())

    def test_many_reads_again_too(self) -> None:
        self.grow()
        self.commit()
        given = self.top / "rows.jsonl"
        given.write_text(json.dumps({"table": "node", "row": ROW, "evidence": ["docs:a.md:환불"]}) + "\n", encoding="utf-8")
        code, out, err = run_script(record.main, "many", "--file", str(given), "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        self.assertIn("note record line 1: source 'docs' was read again", out)
        self.assertIn("환불 문장", self.stored())
        self.assertIn("policy_rule:x", self.stored())

    def test_a_line_that_names_the_row_of_such_a_line_is_written_too(self) -> None:
        self.grow()
        self.commit()
        said = json.dumps({"state": "valid", "decided_on": "2026-12-01", "decided_by": "product owner"})
        lines = [{"table": "node", "row": {**ROW, "id": name, "type": "decision", "label": name, "attrs_json": said}, "evidence": ["docs:a.md:환불"]}
                 for name in ("decision:old", "decision:new")]
        lines.append({"table": "edge", "row": {"src": "decision:new", "rel": "replaces", "dst": "decision:old", "origin": "owner", "confidence": "heuristic"},
                      "evidence": ["docs:a.md:환불"]})
        given = self.top / "rows.jsonl"
        given.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        code, out, err = run_script(record.main, "many", "--file", str(given), "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.count("was read again"), 1, out)
        self.assertIn("ok record many rows=3", out)


class ASourceWithAnOrigin(GitKBCase):
    def sections(self) -> set[str]:
        """The headings of the passages that the files name; one of code has none."""
        return {json.loads(c["locator_json"]).get("section") for c in said_by_files(str(self.kb / "dumps")).rows.table("chunk")}

    def record(self):
        row = {**ROW, "attrs_json": json.dumps({"doc_id": "guide.md"})}
        return self.cli("record", "node", "--json", json.dumps(row), "--evidence", "guide:guide.md:Returns")

    def test_what_was_pushed_after_the_last_reading_is_recorded(self) -> None:
        self.register()
        commit_push(self.author, {"docs/guide.md": DOC_V1 + "\n## Returns\n\nReturns take a week.\n"}, "v2")
        cp = self.record()
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn("Refund rule > Returns", self.sections())

    def test_what_is_not_pushed_is_refused_with_what_to_do(self) -> None:
        self.register()
        (self.user / "docs/guide.md").write_text(DOC_V1 + "\n## Returns\n\nReturns take a week.\n", encoding="utf-8")
        git(self.user, "commit", "-qam", "not pushed")
        cp = self.record()
        self.assertEqual(cp.returncode, 2, cp.stdout + cp.stderr)
        self.assertIn("commit it, push it", cp.stderr)
        self.assertNotIn("Refund rule > Returns", self.sections())


if __name__ == "__main__":
    unittest.main()
