"""Tests ensuring every check fails on empty input."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402


class TestCheckEmpty(unittest.TestCase):
    def test_missing_pack_and_empty_kb_fail_c1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fs = LocalFS(ROOT)
            results = run_checks(
                fs=fs,
                codec=SqlDumpCodec(),
                store=None,
                pack=None,
                kb_dir=tmp,
                dump_dir=str(Path(tmp) / "dumps"),
            )
            self.assertEqual(len(results), 1)
            self.assertFalse(results[0].ok)
            self.assertEqual(results[0].name, "C1_pack_valid")
            self.assertIn("empty input", results[0].detail)

    def test_each_check_fails_on_empty_dump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            dump_dir = Path(tmp) / "dumps"
            dump_dir.mkdir()
            fs = LocalFS(ROOT)
            results = run_checks(
                fs=fs,
                codec=SqlDumpCodec(),
                store=SqliteStore(str(Path(tmp) / "kb.db")),
                pack=pack,
                kb_dir=tmp,
                dump_dir=str(dump_dir),
                evidence_adapters={},
                projections=[],
                enable_evidence_checks=True,
                enable_review_checks=True,
                enable_projection_check=True,
            )
            by_name = {r.name: r for r in results}
            for must_fail in (
                "C3_inputs_present",
                "C4_store_fresh",
                "C5_rows_match_pack",
                "C6_referential_integrity",
                "C7_evidence_current",
                "C8_evidence_servable",
                "C9_confirmed_reviewed",
                "C10_no_isa_cycles",
                "C11_projection_current",
                "C12_dump_format",
            ):
                self.assertIn(must_fail, by_name)
                self.assertFalse(by_name[must_fail].ok, msg=f"{must_fail} must fail on empty input")
                self.assertIn("empty input", by_name[must_fail].detail)

            # New-KB empty failures explain that they are expected and name the clearing step.
            self.assertIn("expected on a new KB", by_name["C3_inputs_present"].detail)
            self.assertIn("add_source.py", by_name["C3_inputs_present"].detail)
            self.assertIn("ingest.py", by_name["C3_inputs_present"].detail)
            self.assertIn("expected on a new KB", by_name["C7_evidence_current"].detail)
            self.assertIn("record.py", by_name["C7_evidence_current"].detail)
            self.assertIn("expected on a new KB", by_name["C8_evidence_servable"].detail)
            self.assertIn("expected on a new KB", by_name["C9_confirmed_reviewed"].detail)
            self.assertIn("promote.py", by_name["C9_confirmed_reviewed"].detail)
            self.assertIn("expected on a new KB", by_name["C10_no_isa_cycles"].detail)
            self.assertIn("concept_rel", by_name["C10_no_isa_cycles"].detail)


if __name__ == "__main__":
    unittest.main()
