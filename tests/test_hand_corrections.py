"""A ticket, page, screen or article that a person corrected stays as they wrote it, and says when its original changed."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import add_source, init, query, record, update
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows

ROOT = Path(__file__).resolve().parents[1]
UNITS = "packs/{}/examples/{}.unit.md"


class HandCorrections(unittest.TestCase):
    def ok(self, script, *args: str) -> str:
        code, out, err = run_script(script.main, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        return out

    def commit(self, text: str) -> None:
        self.file.write_text(text, encoding="utf-8")
        for words in (("add", "-A"), ("-c", "user.name=n", "-c", "user.email=n@example.com", "commit", "-qm", "s", "--allow-empty")):
            subprocess.run(("git", "-c", "commit.gpgsign=false", *words), cwd=self.file.parent, check=True)

    def rows(self):
        ctx = load_kb_context(self.kb, sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def of(self, table: str, key: str) -> list[dict]:
        return [r for r in self.rows().table(table) if r.get("row_key") == key]

    def stays(self, pack: str, original: str, kind: str, types: tuple[str, ...], asked: str) -> None:
        tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.kb, self.file = str(tmp / "kb"), tmp / "src" / Path(original).name
        self.file.parent.mkdir()
        subprocess.run(("git", "init", "-q", "-b", "main"), cwd=self.file.parent, check=True)
        text = (ROOT / original).read_text(encoding="utf-8")
        self.commit(text)
        self.ok(init, "--pack", f"packs/{pack}")
        self.ok(add_source, "src", str(self.file.parent), "--kind", kind)
        self.ok(update)
        mine, proofs = {}, {}
        for node in [n for n in self.rows().table("node") if n["type"] in types]:
            row = {**node, "attrs_json": json.loads(node["attrs_json"]), "origin": "agent", "label": f"{node['label']} BY HAND", "summary": "Said by a person."}
            self.ok(record, "node", "--json", json.dumps(row))
            mine[node["id"]] = self.rows().get("node", (node["id"],))
            proofs[node["id"]] = self.of("evidence", f"node:{node['id']}")
        self.assertEqual({n["type"] for n in mine.values()}, set(types))
        edges = [{**e, "origin": "agent"} for e in self.rows().table("edge")]
        for edge in edges:
            self.ok(record, "edge", "--json", json.dumps(edge))
        proof_of_edges = [e for e in self.rows().table("evidence") if e["row_key"].startswith("edge:")]

        def after(changed: int) -> None:
            code, out, err = run_script(update.main, "--kb", self.kb)
            fails = {line.split()[1] for line in out.splitlines() if line.startswith("FAIL")}
            # The old text of such an original is kept nowhere, so somebody has to look at the correction.
            self.assertEqual((code, fails), (1, {"C8_evidence_servable"}) if changed else (0, set()), out + err)
            left = next(line for line in out.splitlines() if line.startswith("left for"))
            rows = self.rows()
            for name, row in mine.items():
                self.assertEqual(rows.get("node", (name,)), row)
                self.assertEqual(self.of("evidence", f"node:{name}"), proofs[name])
            self.assertEqual(rows.table("edge"), edges)
            self.assertEqual([e for e in rows.table("evidence") if e["row_key"].startswith("edge:")], proof_of_edges)
            self.assertIn(f"{len(mine)} item(s) corrected by hand and kept, {changed} of them with a changed original", left)

        after(0)
        self.assertIn("BY HAND", self.ok(query, asked))

        self.commit(text.rstrip("\n") + " A new end.\n")
        after(len(mine))
        self.assertIn("A new end.", "".join(str(c["text"]) for c in self.rows().table("chunk")))
        current, _, changed = self.ok(query, asked).partition("[Changed originals]")
        self.assertNotIn("BY HAND", current)
        self.assertTrue([name for name in mine if f"`node:{name}`" in changed], changed)

        self.commit(text)
        after(0)
        self.assertIn("BY HAND", self.ok(query, asked))

    def test_a_ticket(self) -> None:
        self.stays("jira-tickets", UNITS.format("jira-tickets", "proj-101-refund"), "design", ("ticket",), "환불")

    def test_a_page(self) -> None:
        self.stays("confluence-wiki", UNITS.format("confluence-wiki", "architecture-overview"), "design", ("page",), "서비스 아키텍처 개요")

    def test_a_screen(self) -> None:
        self.stays("ui-design", UNITS.format("ui-design", "checkout-screen"), "design", ("screen",), "결제 화면")

    def test_a_regulation_and_its_article(self) -> None:
        self.stays("policy-docs", "examples/town-library/regulations/개정-2025.md", "law", ("regulation", "article"), "대출 기간")


if __name__ == "__main__":
    unittest.main()
