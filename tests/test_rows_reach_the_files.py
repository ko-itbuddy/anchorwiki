"""What a use case puts is in the SQL files afterwards, and so is what somebody else wrote while it asked the originals."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec, rows_here  # noqa: E402
from gungye_wiki.application.documents_uc import follow_documents  # noqa: E402
from gungye_wiki.application.ingest_uc import ingest_sources  # noqa: E402
from gungye_wiki.application.migrate_uc import apply_pending_migrations  # noqa: E402
from gungye_wiki.application.refresh_uc import refresh_evidence  # noqa: E402
from scripts import add_source, fetch, init, pack, record  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from tests.test_documents import Wiki  # noqa: E402
from tests.test_map_kb import run as run_script  # noqa: E402


class Asked:
    """An original whose first question gives somebody else the time to write. Who waits for the lock then fails the test."""

    def __init__(self, inner: Any, meanwhile: Callable[[], None]) -> None:
        self.inner, self.meanwhile, self.times = inner, meanwhile, 0

    def __getattr__(self, name: str) -> Any:
        found = getattr(self.inner, name)
        if name not in ("list_files", "is_current"):
            return found

        def ask(*args: Any, **kwargs: Any) -> Any:
            self.times += 1
            if self.times == 1:
                writer = threading.Thread(target=self.meanwhile, daemon=True)
                writer.start()
                writer.join()
                if writer.is_alive():
                    raise AssertionError("the KB is locked while the originals are asked")
            return found(*args, **kwargs)

        return ask


class WhileTheOriginalsAreAsked(Wiki):
    def setUp(self) -> None:
        super().setUp()
        self.write("app.py", "def pay():\n    return 1\n")
        self.commit()
        self.assertEqual(run_script(add_source.main, "app", str(self.docs), "--kind", "code", "--kb", self.kb)[0], 0)
        self.update()
        self.rule("guide.md", "반품 안내 > 예외")

    def rows(self, table: str) -> list[dict[str, Any]]:
        """Read by a codec that knows nothing of the one that wrote."""
        return WikiCodec().read(str(Path(self.kb) / "dumps")).table(table)

    def nodes(self) -> set[str]:
        return {str(n["id"]) for n in self.rows("node")}

    def somebody(self) -> None:
        self.rule("more/0.md", "안내 0", "policy_rule.other")

    def test_ingest(self) -> None:
        self.write("ship/fees.md", "# 배송비\n\n이제 4,000원이다.\n")
        self.commit()
        ctx, vcs = load_kb_context(self.kb), make_vcs_by_kind()
        asked = Asked(vcs["doc"], self.somebody)
        done = ingest_sources(ctx.fs, ctx.codec, ctx.pack, {**vcs, "doc": asked}, make_evidence_adapters(ctx.kb_dir),
                              kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), source_filter="docs")
        self.assertTrue(done.ok and done.chunks_written, done)
        self.assertGreater(asked.times, 1, "what was read belongs to rows that are no longer the stored ones")
        texts = "".join(str(c["text"]) for c in rows_here(Path(self.kb)).table("chunk"))
        self.assertIn("4,000원", texts)
        self.assertNotIn("3,000원", texts)
        self.assertLessEqual({"policy_rule.food", "policy_rule.other"}, self.nodes())

    def test_ingest_reads_once_when_nobody_wrote(self) -> None:
        self.write("ship/fees.md", "# 배송비\n\n이제 4,000원이다.\n")
        self.commit()
        ctx, vcs = load_kb_context(self.kb), make_vcs_by_kind()
        asked = Asked(vcs["doc"], lambda: None)
        ingest_sources(ctx.fs, ctx.codec, ctx.pack, {**vcs, "doc": asked}, make_evidence_adapters(ctx.kb_dir),
                       kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), source_filter="docs")
        self.assertEqual(asked.times, 1)

    def test_refresh(self) -> None:
        row = {"id": "module.app/pay", "type": "module", "label": "pay", "summary": "결제한다", "attrs_json": json.dumps({"path": "app.py"}), "origin": "agent", "confidence": "heuristic"}
        done = run_script(record.main, "node", "--json", json.dumps(row), "--evidence", "app:app.py:1", "--kb", self.kb)
        self.assertEqual(done[0], 0, done)
        self.write("app.py", "import os\n\n\ndef pay():\n    return 1\n")
        self.commit()
        self.assertEqual(run_script(fetch.main, "--kb", self.kb)[0], 0)
        ctx = load_kb_context(self.kb)
        adapters = make_evidence_adapters(ctx.kb_dir)
        res = refresh_evidence(ctx.fs, ctx.codec, ctx.clock, ctx.pack, {**adapters, "doc": Asked(adapters["doc"], self.somebody)},
                               kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))
        self.assertTrue(res.ok and res.moved, res)
        (cited,) = [json.loads(e["locator_json"]) for e in self.rows("evidence") if e["row_key"] == "node:module.app/pay"]
        self.assertEqual(cited["line"], 4)
        self.assertIn("policy_rule.other", self.nodes())

    def test_follow_documents(self) -> None:
        self.git("mv", "docs/ship/fees.md", "docs/ship/cost.md")
        self.git("rm", "-q", "docs/more/3.md")
        self.commit()
        ctx, vcs = load_kb_context(self.kb), make_vcs_by_kind()
        asked = Asked(vcs["doc"], self.somebody)
        done = follow_documents(ctx.fs, ctx.codec, ctx.clock, ctx.pack, ctx.check_rows, asked, vcs["code"], kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))
        self.assertEqual(asked.times, 2, "git is asked again of the rows that are stored now")
        self.assertEqual((done.errors, len(done.renamed), len(done.deleted)), ([], 1, 1))
        nodes = self.nodes()
        self.assertLessEqual({"document.docs/ship/cost.md", "policy_rule.food", "policy_rule.other"}, nodes)
        self.assertFalse({"document.docs/ship/fees.md", "document.docs/more/3.md"} & nodes)
        self.assertIn("document.docs/more/3.md", (Path(self.kb) / "dumps" / "deleted_row.sql").read_text(encoding="utf-8"))

        self.write("more/3.md", "# 안내 3\n\n3번 창구에서 받는다.\n")  # it comes back, with its number and reviews
        self.commit()
        done = follow_documents(ctx.fs, ctx.codec, ctx.clock, ctx.pack, ctx.check_rows, vcs["doc"], vcs["code"], kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir))
        self.assertEqual(done.restored, ["node:document.docs/more/3.md"])
        self.assertIn("document.docs/more/3.md", self.nodes())


class ChangesOfPacks(unittest.TestCase):
    def test_a_pack_that_comes_and_goes(self) -> None:
        top = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, top, True)
        kb = str(top / "wiki" / "kb")

        def recorded() -> set[str]:
            return {str(r["pack"]) for r in WikiCodec().read(str(Path(kb) / "dumps")).table("schema_migration")}

        self.assertEqual(run_script(init.main, "--pack", "packs/code-repo", "--kb", kb)[0], 0)
        ctx = load_kb_context(kb, sources="skip")
        done = apply_pending_migrations(ctx.codec, ctx.clock, str(ctx.dump_dir), ctx.pack)
        self.assertTrue(done.ok, done)
        self.assertEqual(recorded(), {"code-repo"})
        self.assertEqual(run_script(pack.main, "add", "packs/ui-design", "--kb", kb)[0], 0)
        self.assertEqual(recorded(), {"code-repo", "ui-design"})
        self.assertEqual(run_script(pack.main, "remove", "ui-design", "--kb", kb)[0], 0)
        self.assertEqual(recorded(), {"code-repo"})


if __name__ == "__main__":
    unittest.main()
