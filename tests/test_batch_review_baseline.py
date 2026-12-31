"""Tests for batch review verdicts, sibling discovery, baseline checks, and hygiene listings."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - isolated test settings
from old_form import commit  # noqa: E402
from test_add_source import run  # noqa: E402
from test_id_migration import _KB, sha_of  # noqa: E402

from gungye_wiki.application.hygiene_uc import baseline_entries, find_duplicate_locators, find_orphans, split_against_baseline  # noqa: E402
from gungye_wiki.application.review_uc import BatchDecision, apply_batch_reviews, same_origin_siblings  # noqa: E402
from gungye_wiki.domain.checks import CheckResult  # noqa: E402
from gungye_wiki.domain.row_hash import format_row_key  # noqa: E402
from scripts import build as build_cli, check as check_cli, review as review_cli  # noqa: E402


class TestBatchReviewAndBaseline(unittest.TestCase):
    def test_batch_reviews_fifty_items_and_blocks_wrong_unbacked_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            code = "\n".join(f"def fn_{i:02d}():\n    return {i}\n" for i in range(50))
            commit(repo, {"mod.py": code})
            kb = _KB(root)
            kb.source("app", repo)
            kb.extract()
            rows = kb.rows()
            nodes = sorted(n["id"] for n in rows.table("node") if n["type"] == "function")
            self.assertEqual(len(nodes), 50)

            items = []
            for idx, nid in enumerate(nodes):
                key = format_row_key("node", (nid,))
                verdict = "refuted" if idx == 0 else "pass"
                sha = None if idx == 1 else sha_of(kb.dumps, key)  # idx 1 lacks sha -> must be rejected
                items.append(BatchDecision(key, verdict, f"checked {idx}", tried="read source line", expected_sha256=sha))

            result = apply_batch_reviews(kb.codec, kb.clock, kb.dumps, kb.pack, kb.pack.check_rows if hasattr(kb.pack, "check_rows") else (lambda r, p: []), items)
            self.assertEqual(result["total"], 50)
            self.assertEqual(result["recorded"], 49)
            self.assertEqual(result["rejected"], 1)
            self.assertIn(format_row_key("node", (nodes[0],)), result["refuted_siblings"])
            after = kb.rows()
            self.assertEqual(after.get("node", (nodes[0],))["confidence"], "heuristic")
            self.assertEqual(after.get("node", (nodes[1],))["confidence"], "heuristic")
            revs = after.table("review")
            self.assertTrue(all("[tried: read source line]" in str(r["reason"]) for r in revs))

    def test_same_origin_siblings_and_hygiene_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            commit(repo, {"a.py": "def one():\n    return 1\n\ndef two():\n    return 2\n\ndef solo():\n    return 3\n"})
            kb = _KB(root)
            kb.source("app", repo)
            kb.extract()
            rows = kb.rows()
            k1 = "node:fn.app/a.py::one"
            sibs = same_origin_siblings(rows, k1)
            self.assertIn("node:fn.app/a.py::two", sibs)
            self.assertIn("node:fn.app/a.py::solo", sibs)
            self.assertNotIn(k1, sibs)

            # Orphan node (no edges attached) and duplicate locator check.
            rows.upsert("node", {"id": "fn.app/orphan.py::alone", "type": "function", "label": "alone", "summary": "s", "attrs_json": "{}", "origin": "extract", "confidence": "heuristic"})
            ev1 = next(e for e in rows.table("evidence") if e["row_key"] == k1)
            rows.upsert("evidence", {**ev1, "row_key": "node:fn.app/orphan.py::alone", "seq": 1})
            self.assertIn("fn.app/orphan.py::alone", find_orphans(rows))
            dups = find_duplicate_locators(rows)
            self.assertTrue(any("node:fn.app/orphan.py::alone" in keys and k1 in keys for _, keys in dups))

    def test_check_baseline_passes_with_known_failures_and_fails_on_new(self) -> None:
        old_fail = CheckResult("C7_evidence_fresh", False, "old issue")
        new_fail = CheckResult("C8_evidence_readable", False, "new issue")
        saved = baseline_entries([old_fail])
        known, fresh = split_against_baseline([old_fail], saved)
        self.assertEqual((len(known), len(fresh)), (1, 0))
        known2, fresh2 = split_against_baseline([old_fail, new_fail], saved)
        self.assertEqual((len(known2), len(fresh2)), (1, 1))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            commit(repo, {"a.py": "def f():\n    return 1\n"})
            kb = _KB(root)
            kb.source("app", repo)
            kb.extract()
            self.assertEqual(run(build_cli, "--kb", str(kb.dir))[0], 0)
            baseline = root / "baseline.json"
            baseline.write_text(json.dumps(saved), encoding="utf-8")
            code, out = run(check_cli, "--kb", str(kb.dir), "--offline", "--baseline", str(baseline), "--hygiene")
            self.assertEqual(code, 0, out)
            code_sib, sib_out = run(review_cli, "siblings", "--kb", str(kb.dir), "--row-key", "node:fn.app/a.py::f")
            self.assertEqual(code_sib, 0, sib_out)


if __name__ == "__main__":
    unittest.main()
