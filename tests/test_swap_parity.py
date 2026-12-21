"""Swap parity test (D6): sqlite vs jsonfile produce identical citation lines."""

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

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.jsonl_codec import JsonlCodec  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.jsonfile_store import JsonFileStore  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from kagkit.application.fetch_uc import fetch_sources  # noqa: E402
from kagkit.application.query_uc import execute_query  # noqa: E402
from kagkit.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from kagkit.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402


class TestSwapParity(unittest.TestCase):
    def test_d6_sqlite_and_jsonfile_same_citations(self) -> None:
        question = "환불 가능 기간은 어디서 검사해?"
        with tempfile.TemporaryDirectory() as tmp:
            kb_copy = Path(tmp) / "shop" / "kb"
            shutil.copytree(
                ROOT / "examples" / "shop" / "kb",
                kb_copy,
                ignore=shutil.ignore_patterns("kb.db*", ".state"),
            )
            # Symlink or copy code/docs? Copy docs; point code to real repo path via temp fs?
            # Easier: copy full examples/shop into tmp and keep git anchors valid by pointing
            # directly at ROOT/examples/shop/kb dumps read-only into tmp stores.
            shutil.copytree(ROOT / "examples" / "shop" / "docs", Path(tmp) / "shop" / "docs")
            # Copy source dumps verbatim, replacing only shop-code location in temp copy for git anchor lookup.
            fs = LocalFS(ROOT)
            codec = SqlDumpCodec()
            pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
            clock = FixedClock(datetime.now(timezone.utc))
            real_code_loc = str((ROOT / "examples" / "shop" / "code").resolve())
            rows = codec.read(str(kb_copy / "dumps"))
            new_sources = []
            for s in rows.table("source"):
                if s["name"] == "shop-code":
                    s = dict(s, location=real_code_loc)
                new_sources.append(s)
            rows.set_table("source", new_sources)
            codec.write(str(kb_copy / "dumps"), rows)

            vcs_map = {"code": GitVersionControl(), "doc": NoneVersionControl(), "none": NoneVersionControl()}
            adapters = {"code": CodeEvidenceAdapter(), "doc": DocEvidenceAdapter()}

            fres = fetch_sources(fs, codec, clock, vcs_map, kb_dir=str(kb_copy), dump_dir=str(kb_copy / "dumps"))
            self.assertTrue(fres.ok, fres.errors)

            s_sqlite = SqliteStore(str(kb_copy / "kb.db"))
            s_json = JsonFileStore(str(kb_copy / ".state" / "jsonstore.json"))

            results = {}
            for name, store in (("sqlite", s_sqlite), ("jsonfile", s_json)):
                bres = build_kb(codec, store, clock, str(kb_copy / "dumps"), pack)
                self.assertTrue(bres.ok, f"{name} build failed: {bres.errors}")
                checks = run_checks(
                    fs=fs,
                    codec=codec,
                    store=store,
                    pack=pack,
                    kb_dir=str(kb_copy),
                    dump_dir=str(kb_copy / "dumps"),
                    evidence_adapters=adapters,
                    enable_evidence_checks=True,
                    enable_review_checks=True,
                    enable_projection_check=False,
                )
                failed = [c.format() for c in checks if not c.ok]
                self.assertEqual(failed, [], f"{name} check failed: {failed}")
                qres = execute_query(
                    fs=fs,
                    codec=codec,
                    store=store,
                    clock=clock,
                    pack=pack,
                    evidence_adapters=adapters,
                    kb_dir=str(kb_copy),
                    dump_dir=str(kb_copy / "dumps"),
                    question=question,
                )
                self.assertTrue(qres.ok, f"{name} query failed: {qres.errors}")
                results[name] = sorted(qres.citations)

            self.assertTrue(any("refunds.py:" in c for c in results["sqlite"]), results["sqlite"])
            self.assertEqual(results["sqlite"], results["jsonfile"])

            # Verify sqldump -> jsonl roundtrip on real shop KB rows.
            jsonl_dir = Path(tmp) / "jsonl_dumps"
            JsonlCodec().write(str(jsonl_dir), rows)
            self.assertEqual(JsonlCodec().check_format(str(jsonl_dir)), [])
            self.assertEqual(JsonlCodec().read(str(jsonl_dir)).to_dict(), rows.to_dict())


if __name__ == "__main__":
    unittest.main()
