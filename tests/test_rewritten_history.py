"""New commits for the same code leave a checked fact checked; any other text in the cited lines does not."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec, said_by_files  # noqa: E402
from gungye_wiki.adapters.evidence import code_adapter  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Source  # noqa: E402
from test_fresh_read import GitKBCase, git  # noqa: E402
from tests.hashes import read_of  # noqa: E402

CODE = "def refund(days):\n    limit = 14\n    return days <= limit\n\n\ndef cancel(days):\n    return days <= 1\n"
KEY = "node:fn.app.refund-window"


class AdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "README").write_text("x\n", encoding="utf-8")
        self.commit("start")
        self.src = Source(name="app", kind="code", location=str(self.repo), main_branch="main", settings_json="{}")
        self.enterContext(mock.patch.object(code_adapter, "_today", return_value="2026-01-02"))

    def commit(self, message: str, *more: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message, *more)
        return git(self.repo, "rev-parse", "HEAD")

    def write(self, text: str) -> None:
        (self.repo / "app.py").write_text(text, encoding="utf-8", newline="\n")

    def cited(self, line: int = 2, line_end: int = 3, **more: str) -> tuple[Locator, Anchor]:
        self.write(CODE)
        self.commit("the rule")
        loc = Locator(kind="code", data={"path": "app.py", "line": line, "line_end": line_end, **more})
        return loc, CodeEvidenceAdapter().anchor(self.src, loc)

    def rewrite(self, text: str, forget: bool) -> str:
        self.write(text)
        tip = self.commit("the rule, said better", "--amend")
        if forget:
            git(self.repo, "reflog", "expire", "--expire=now", "--all")
            git(self.repo, "gc", "-q", "--prune=now")
        return tip

    def now(self, loc: Locator, gye: Anchor) -> Drift:
        return CodeEvidenceAdapter().is_current(self.src, loc, gye)

    def test_the_same_lines_are_taken_over(self) -> None:
        for name, text, line in (("only the message", CODE, 2), ("lines above", "# header\n\n" + CODE, 4), ("another function", CODE.replace("<= 1", "<= 2"), 2)):
            for forget in (False, True):
                with self.subTest(name, forget=forget):
                    loc, gye = self.cited(symbol="refund")
                    tip = self.rewrite(text, forget)
                    drift = self.now(loc, gye)
                    self.assertEqual(drift.status, DriftStatus.MOVED, drift.detail)
                    self.assertEqual((drift.new_locator.data["line"], drift.new_locator.data["line_end"]), (line, line + 1))
                    told = drift.new_anchor.data
                    self.assertEqual((told["commit"], told["sha256"], told["revision"]), (tip, gye.data["sha256"], f"branch main; taken over from {gye.data['commit']} on 2026-01-02"))
                    self.assertEqual(self.now(drift.new_locator, drift.new_anchor).status, DriftStatus.SAME)

    def test_another_text_or_place_is_changed(self) -> None:
        inside = "    limit = 14\n    return days <= limit\n"
        for name, text in (("one letter", CODE.replace("14", "15")), ("in another function", CODE.replace(inside, "    return True\n") + inside),
                           ("twice in the function", "# header\n" + CODE.replace(inside, inside + inside))):
            for forget in (False, True):
                with self.subTest(name, forget=forget):
                    loc, gye = self.cited(symbol="refund")
                    self.rewrite(text, forget)
                    self.assertEqual(self.now(loc, gye).status, DriftStatus.CHANGED)

    def test_a_file_of_another_name_is_not_followed(self) -> None:
        loc, gye = self.cited()
        git(self.repo, "mv", "app.py", "new.py")
        self.commit("the rule, elsewhere", "--amend")
        self.assertEqual(self.now(loc, gye).status, DriftStatus.GONE)

    def test_without_the_old_commit_and_a_name_only_the_same_file_counts(self) -> None:
        """Nobody can tell any more in which function the lines stood."""
        loc, gye = self.cited()
        self.rewrite(CODE, forget=True)
        self.assertEqual(self.now(loc, gye).status, DriftStatus.MOVED)
        loc, gye = self.cited()
        self.rewrite(CODE + "# end\n", forget=True)
        self.assertEqual(self.now(loc, gye).status, DriftStatus.CHANGED)

    def test_where_it_came_from_stays_when_the_lines_move_later(self) -> None:
        loc, gye = self.cited()
        self.rewrite(CODE, forget=False)
        first = self.now(loc, gye)
        self.commit("the rule, said once more", "--amend")
        again = self.now(first.new_locator, first.new_anchor)
        self.assertEqual(again.new_anchor.data["revision"], first.new_anchor.data["revision"])
        self.write("# header\n" + CODE)
        self.commit("a header")
        later = self.now(first.new_locator, first.new_anchor)
        self.assertEqual((later.status, later.new_anchor.data["revision"]), (DriftStatus.MOVED, f"branch main; taken over from {gye.data['commit']} on 2026-01-02"))


class UpdateTest(GitKBCase):
    def confidence(self) -> str:
        rows = WikiCodec().read(str(self.kb / "dumps"))
        return next(row["confidence"] for row in rows.table("node") if f"node:{row['id']}" == KEY)

    def push(self, text: str) -> None:
        (self.author / "code" / "app.py").write_text(text, encoding="utf-8", newline="\n")
        git(self.author, "add", "-A")
        git(self.author, "commit", "-q", "--amend", "--allow-empty", "-m", "said better")
        git(self.author, "push", "-qf", "origin", "HEAD:main")

    def test_a_checked_fact_after_a_forced_push(self) -> None:
        self.push(CODE)
        self.register()
        row = {"id": KEY[5:], "type": "function", "label": "refund window", "summary": "14 days", "attrs_json": '{"path":"app.py","symbol":"refund"}', "origin": "owner", "confidence": "heuristic"}
        proof = {"kind": "code", "source": "app", "locator_json": json.dumps({"path": "app.py", "line": 2, "line_end": 3})}
        self.ok("record", "node", "--json", json.dumps(row), "--evidence", json.dumps(proof))
        self.ok("review", "add", "--row-key", KEY, *read_of(self.kb, KEY), "--verdict", "pass", "--reason", "the lines say it")
        self.ok("promote", KEY)
        self.assertEqual(self.confidence(), "confirmed")
        old = git(self.author, "rev-parse", "HEAD")
        self.push(CODE)
        self.ok("update", "--no-map")
        self.assertEqual(self.confidence(), "confirmed")
        anchors = "".join(e["anchor_json"] for e in said_by_files(str(self.kb / "dumps")).rows.table("evidence"))
        self.assertIn(f'"revision":"branch main; taken over from {old} on 20', anchors)
        self.ok("check")
        self.push("# header\n" + CODE)
        self.ok("update", "--no-map")
        self.assertEqual(self.confidence(), "confirmed")
        self.push("# header\n" + CODE.replace("14", "15"))
        said = self.cli("update", "--no-map")
        self.assertEqual(said.returncode, 1, said.stdout + said.stderr)
        self.assertIn(f"C8_evidence_servable {KEY}#1: not servable", said.stdout + said.stderr)
        self.assertEqual(self.confidence(), "heuristic")


if __name__ == "__main__":
    unittest.main()
