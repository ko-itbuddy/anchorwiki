"""check.py finds the row of each piece of evidence by its key, and does not walk the table for each."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.check_uc import CheckResult, run_checks  # noqa: E402
from gungye_wiki.domain import model  # noqa: E402
from gungye_wiki.domain.model import Drift, DriftStatus, Rows  # noqa: E402
from gungye_wiki.domain.row_hash import parse_row_key  # noqa: E402

KB = ROOT / "examples" / "shop" / "kb"


class _AllChanged:
    def is_current(self, *_: object) -> Drift:
        return Drift(status=DriftStatus.CHANGED, detail="other text")

    def is_servable(self, *_: object, **__: object) -> bool:
        return True


class CheckLookupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = WikiCodec().load(str(KB / "dumps")).rows

    def evidence_check(self) -> CheckResult:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        names = {spec.adapter for spec in pack.evidence_kinds.values()} | set(pack.evidence_kinds)
        results = run_checks(
            fs=LocalFS(ROOT), codec=WikiCodec(), store=None, pack=pack, check_rows=faults_of, kb_dir=str(KB), dump_dir=str(KB / "dumps"),
            evidence_adapters=dict.fromkeys(names, _AllChanged()), enable_evidence_checks=True,
        )
        return next(r for r in results if r.name == "C7_evidence_current")

    def test_changed_evidence_of_a_confirmed_row_fails(self) -> None:
        sure = [ev for ev in self.rows.table("evidence") if (self.rows.get(*parse_row_key(ev["row_key"])) or {}).get("confidence") == "confirmed"]
        self.assertTrue(sure)
        self.assertLess(len(sure), len(self.rows.table("evidence")))
        result = self.evidence_check()
        self.assertFalse(result.ok)
        self.assertEqual(result.stale, len(self.rows.table("evidence")))
        self.assertEqual(result.detail, "; ".join(f"{ev['row_key']}#{ev['seq']}: changed (other text)" for ev in sure[:5]))

    def test_the_tables_are_not_walked_for_each_piece(self) -> None:
        """`Rows.get` walks the table for one row. How often a check passes over a whole table is its own matter."""
        walked: list[tuple[object, ...]] = []
        with mock.patch.object(Rows, "get", lambda rows, *key: walked.append(key)):
            self.evidence_check()
        self.assertEqual(walked, [])

    def test_the_same_row_as_get(self) -> None:
        for table in model.TABLE_ORDER:
            found = self.rows.by_key(table)
            self.assertEqual(list(found.values()), self.rows.table(table))
            for key in list(found)[:20]:
                self.assertEqual(found[key], self.rows.get(table, key))

    def test_of_two_rows_with_one_key_the_first_as_get(self) -> None:
        row = self.rows.table("node")[0]
        self.rows.set_table("node", [{**row, "label": "one"}, {**row, "label": "two"}])
        self.assertEqual(self.rows.by_key("node"), {(row["id"],): self.rows.get("node", (row["id"],))})


if __name__ == "__main__":
    unittest.main()
