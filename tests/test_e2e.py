"""End-to-end tests: both examples on sqlite store + citation checks."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.migrate_uc import migrate_ids  # noqa: E402
from scripts._wiring import make_code_analyzers  # noqa: E402
from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from kagkit.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from kagkit.application.fetch_uc import fetch_sources  # noqa: E402
from kagkit.application.query_uc import execute_query  # noqa: E402


class TestE2E(unittest.TestCase):
    def _run_example(self, example: str, pack_name: str, question: str, expected_substrs: list[str]) -> None:
        fs = LocalFS(ROOT)
        codec = SqlDumpCodec()
        pack = TomlPackLoader().load(str(ROOT / "packs" / pack_name))
        clock = FixedClock(datetime.now(timezone.utc))
        vcs_map = {
            # The examples live in this repository: read the local checkout, no network.
            "code": GitVersionControl(is_kb_repo=lambda root: Path(root).resolve() == ROOT),
            "doc": NoneVersionControl(),
            "law": NoneVersionControl(),
            "none": NoneVersionControl(),
        }
        adapters = {
            "code": CodeEvidenceAdapter(),
            "doc": DocEvidenceAdapter(),
            "law": LawEvidenceAdapter(),
        }

        with tempfile.TemporaryDirectory() as tmp:
            kb_copy = Path(tmp) / "kb"
            shutil.copytree(
                ROOT / "examples" / example / "kb",
                kb_copy,
                ignore=shutil.ignore_patterns("kb.db*", ".state"),
            )
            # Resolve source locations relative to original example folder.
            rows = codec.read(str(kb_copy / "dumps"))
            orig_kb = ROOT / "examples" / example / "kb"
            new_sources = []
            for s in rows.table("source"):
                abs_loc = str((orig_kb / s["location"]).resolve())
                new_sources.append(dict(s, location=abs_loc))
            rows.set_table("source", new_sources)
            codec.write(str(kb_copy / "dumps"), rows)

            git_vcs = vcs_map["code"]
            migrated = migrate_ids(
                fs, fs, codec, pack, git_vcs, git_vcs, adapters["code"], make_code_analyzers(pack),
                kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps"), apply=True,
            )
            self.assertTrue(migrated.ok, migrated.errors)

            self.assertTrue(
                fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps")).ok
            )

            for store_name, store in (
                ("sqlite", SqliteStore(str(kb_copy / "kb.db"))),
            ):
                with self.subTest(example=example, store=store_name):
                    bres = build_kb(codec, store, clock, str(kb_copy / "dumps"), pack)
                    self.assertTrue(bres.ok, bres.errors)
                    checks = run_checks(
                        fs=fs, codec=codec, store=store, pack=pack,
                        kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps"),
                        evidence_adapters=adapters,
                        enable_evidence_checks=True,
                        enable_review_checks=True,
                        enable_projection_check=False,
                    )
                    failed = [c.format() for c in checks if not c.ok]
                    self.assertEqual(failed, [], f"{example}/{store_name}: {failed}")
                    qres = execute_query(
                        fs=fs, codec=codec, store=store, clock=clock, pack=pack,
                        evidence_adapters=adapters, kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps"),
                        question=question,
                    )
                    self.assertTrue(qres.ok, qres.errors)
                    joined = "\n".join(qres.citations)
                    for exp in expected_substrs:
                        self.assertIn(exp, joined, f"{example}/{store_name}: missing {exp!r} in {joined}")

    def test_shop_e2e_both_stores(self) -> None:
        self._run_example("shop", "code-repo", "환불 가능 기간은 어디서 검사해?", ["refunds.py:"])

    def test_town_library_e2e_both_stores(self) -> None:
        self._run_example(
            "town-library", "policy-docs", "지금 대출 기간은 며칠이야?", ["2025-03-01", "superseded"]
        )


if __name__ == "__main__":
    unittest.main()
