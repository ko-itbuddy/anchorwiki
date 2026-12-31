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

import tests  # noqa: E402, F401 - settings of its own
from tests.asking import decisions_in  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec, format_of  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.application.fetch_uc import fetch_sources  # noqa: E402
from gungye_wiki.application.query_uc import execute_query  # noqa: E402


class TestE2E(unittest.TestCase):
    def _run_example(self, example: str, pack_name: str, question: str, expected_substrs: list[str]) -> None:
        fs = LocalFS(ROOT)
        # the format of this example, as a command takes it from kb.toml: the check of the merge lines asks the codec for it
        codec = WikiCodec(dump_format=format_of(str(ROOT / "examples" / example / "kb" / "dumps")))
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
                        fs=fs, codec=codec, store=store, pack=pack, check_rows=faults_of,
                        kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps"),
                        evidence_adapters=adapters,
                        enable_evidence_checks=True,
                        enable_review_checks=True,
                        enable_projection_check=False,
                    )
                    failed = [c.format() for c in checks if not c.ok]
                    self.assertEqual(failed, [], f"{example}/{store_name}: {failed}")
                    qres = execute_query(
                        decisions=decisions_in(store, pack),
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
