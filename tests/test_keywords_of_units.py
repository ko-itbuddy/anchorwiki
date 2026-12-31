"""The keywords of a design unit: which concept each one means, and what goes when a unit no longer says one."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests import in_program  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.living_codec import read_rows, write_rows  # noqa: E402

NODE = "component.cart-modal"


class KeywordsOfUnitsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.kb, self.ui = root / "kb", root / "ui-src"
        self.ui.mkdir()
        self.env = os.environ | {"GUNGYE_WIKI_CACHE_DIR": str(root / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(root / "config")}
        self.run_script("init.py", "--pack", "packs/ui-design", "--kb", str(self.kb))
        self.run_script("add_source.py", "ui-src", str(self.ui), "--kind", "design", "--kb", str(self.kb))

    def run_script(self, script: str, *args: str) -> None:
        done = in_program.start(script, list(args), self.env, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def say(self, keywords: str) -> None:
        """The unit file with these keywords, read into the wiki."""
        self.run_script(
            "design_unit.py", "save", "--kb", str(self.kb), "--source", "ui-src", "--unit-id", "cart-modal",
            "--title", "Cart modal", "--unit-kind", "component", "--version", "v1",
            "--url", "https://www.figma.com/design/Demo/App?node-id=1-2", "--keywords", keywords,
            "--text", "A modal of the cart.",
        )
        self.run_script("fetch.py", "--kb", str(self.kb))
        self.run_script("ingest.py", "--source", "ui-src", "--kb", str(self.kb))
        self.run_script("extract.py", "--source", "ui-src", "--kb", str(self.kb))

    def rows(self):
        ctx = load_kb_context(str(self.kb))
        return ctx, read_rows(ctx.codec, str(ctx.dump_dir))

    def linked(self) -> list[str]:
        return [link["concept"] for link in self.rows()[1].table("node_concept") if link["node_id"] == NODE]

    def test_a_keyword_means_the_concept_of_its_key_or_phrase_else_a_new_one(self) -> None:
        self.say("Order List,order-list,order list,kw.order-list,Basket")
        rows = self.rows()[1]
        self.assertEqual(
            [(c["key"], c["phrase"]) for c in rows.table("concept") if c["key"].startswith("kw.")],
            [("kw.basket", "Basket"), ("kw.order-list", "order-list")],
        )
        self.assertEqual(self.linked(), ["kw.basket", "kw.order-list"])

    def test_a_keyword_taken_out_of_the_file_takes_its_link_along(self) -> None:
        self.say("basket,coupon,parcel,payment")
        self.assertEqual(self.linked(), ["kw.basket", "kw.coupon", "kw.parcel", "kw.payment"])
        ctx, rows = self.rows()
        links = {link["concept"]: link for link in rows.table("node_concept")}
        rows.upsert("node_concept", links["kw.coupon"] | {"confidence": "confirmed"})
        rows.upsert("node_concept", links["kw.parcel"] | {"evidence": "a person"})
        rows.upsert("review", {
            "row_key": f"node_concept:{NODE}|kw.payment", "round": 1, "verdict": "unresolved", "reason": "not sure",
            "row_sha256": compute_row_sha256("node_concept", links["kw.payment"], []),
            "reviewer_checklist_version": "1", "reviewed_at": "2000-01-01",
        })
        self.assertFalse(write_rows(ctx.codec, str(ctx.dump_dir), rows))
        self.say("")
        self.assertEqual(self.linked(), ["kw.coupon", "kw.parcel", "kw.payment"])


if __name__ == "__main__":
    unittest.main()
