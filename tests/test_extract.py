"""Extraction: ids, confirmed call targets, evidence lines and what re-extraction keeps."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.old_form import commit  # noqa: E402
from tests.test_id_migration import _KB, evidence  # noqa: E402

from kagkit.application.view_uc import _current  # noqa: E402
from kagkit.domain.model import Anchor, Locator  # noqa: E402
from kagkit.domain.node_id import new_id, search_text  # noqa: E402
from kagkit.domain.pack_schema import NodeTypeSpec  # noqa: E402
from scripts._wiring import make_evidence_adapters  # noqa: E402

STORE = '''"""Invented store."""


def write_row(row):
    return row


class Cat:
    def save(self):
        write_row("cat")

    def rename(self):
        self.save()


class Dog:
    def save(self, obj):
        obj.save()
        write_row("dog")
        send_note()


async def later():
    # purge(
    write_row("purge(")
'''
CAT = "fn.alpha/store.py::Cat.save"


class TestExtract(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "alpha"
        commit(self.repo, {"store.py": STORE})
        self.kb = _KB(self.tmp)
        self.kb.source("alpha", self.repo)

    def test_methods_get_their_own_ids_and_only_certain_calls_are_stored(self) -> None:
        outcome = self.kb.extract()
        self.assertEqual((outcome.ok, outcome.unresolved, outcome.redefined), (True, 2, 0), outcome.errors)
        rows = self.kb.rows()
        ids = {n["id"] for n in rows.table("node")}
        self.assertLessEqual({CAT, "fn.alpha/store.py::Dog.save", "fn.alpha/store.py::later"}, ids)
        calls = sorted(
            evidence(rows, f"edge:{e['src']}|calls|{e['dst']}")[0][3]
            for e in rows.table("edge")
            if e["rel"] == "calls"
        )
        self.assertEqual(calls, [10, 13, 19, 25])

    def test_open_fence_warns_with_code_repo_pack(self) -> None:
        location = self.tmp / "manual"
        commit(location, {"guide.md": "# Guide\n\n```python\npass\n"})
        self.kb.source("manual", location, "doc")
        self.assertIn("manual/guide.md:3: 닫히지 않은 코드 블록", self.kb.extract().notices)

    def test_document_reference_keeps_both_places_and_retires_an_invalid_line(self) -> None:
        pack = self.kb.pack
        refs, doc = pack.rels["references"], pack.evidence_kinds["doc"]
        pairs = refs.pairs or {(src, dst): refs.writer for src in refs.src for dst in refs.dst}
        self.kb.pack = replace(
            pack, node_types={**pack.node_types, "document": NodeTypeSpec("document", "document", {})},
            rels={**pack.rels, "references": replace(refs, pairs={**pairs, ("document", "module"): "tool"})},
            evidence_kinds={**pack.evidence_kinds, "doc": replace(doc, node_types=(*doc.node_types, "document"))},
        )
        location = self.tmp / "manual"
        commit(location, {"guide.md": "# Guide\n\nSee `store.py:5`.\n"})
        self.kb.source("manual", location, "doc")
        self.kb.ingest()
        self.assertTrue(self.kb.extract().ok)
        rows = self.kb.rows()
        edge = (new_id("document", "manual", "guide.md"), "references", new_id("module", "alpha", "store.py"))
        self.assertIsNotNone(rows.get("edge", edge))
        key = "edge:" + "|".join(edge)
        doc_proof, code_proof = (rows.get("evidence", (key, i)) for i in (1, 2))
        self.assertEqual((doc_proof["source"], code_proof["source"]), ("manual", "alpha"))
        self.assertEqual(json.loads(code_proof["locator_json"])["line"], 5)
        commit(location, {"guide.md": "# Guide\n\nSee `store.py:999`.\n"})
        self.kb.ingest()
        self.assertTrue(self.kb.extract().ok)
        self.assertIsNone(self.kb.rows().get("edge", edge))
        self.assertIsNone(self.kb.rows().get("evidence", (key, 2)))

    def test_ids_do_not_depend_on_other_sources_or_files(self) -> None:
        self.kb.extract()
        before = {n["id"] for n in self.kb.rows().table("node")}
        other = self.tmp / "beta"
        commit(other, {"store.py": "def write_row(row):\n    return row\n"})
        commit(self.repo, {"sub/store.py": "def write_row(row):\n    return row\n"})
        self.kb.source("beta", other)
        self.kb.extract()
        after = {n["id"] for n in self.kb.rows().table("node")}
        self.assertLessEqual(before, after)
        self.assertEqual(
            after - before,
            {
                "mod.alpha/sub/store.py",
                "fn.alpha/sub/store.py::write_row",
                "mod.beta/store.py",
                "fn.beta/store.py::write_row",
                "idx.beta/",
            },
        )

    def test_reextraction_keeps_hand_edits_and_lowers_only_changed_confirmed_rows(self) -> None:
        self.kb.extract()
        rows = self.kb.rows()
        later = "fn.alpha/store.py::later"
        self.kb.record("node", dict(rows.get("node", (later,)), summary="hand", origin="agent"))
        self.kb.review(f"node:{CAT}")
        self.kb.promote(f"node:{CAT}")
        commit(self.repo, {"store.py": STORE.replace('write_row("purge(")', 'write_row("x")')})
        self.assertEqual(self.kb.extract().downgraded, ())
        rows = self.kb.rows()
        self.assertEqual(rows.get("node", (later,))["summary"], "hand")
        self.assertEqual(rows.get("node", (CAT,))["confidence"], "confirmed")
        commit(self.repo, {"store.py": STORE.replace('write_row("cat")', 'write_row("lion")')})
        self.assertEqual(self.kb.extract().downgraded, (f"node:{CAT}",))
        self.assertEqual(self.kb.rows().get("node", (CAT,))["confidence"], "heuristic")

    def test_a_syntax_error_keeps_the_recorded_rows(self) -> None:
        self.kb.extract()
        commit(self.repo, {"good.py": "x = 1\n"})
        before = self.kb.rows().table("edge")
        commit(self.repo, {"store.py": "def oops(:\n"})
        self.assertEqual(self.kb.extract().unparsed, ("alpha:store.py",))
        self.assertEqual(self.kb.rows().table("edge"), before)

    def test_the_viewer_finds_a_method_by_its_full_name(self) -> None:
        source = self.kb.rows().table("source")[0]
        from kagkit.application.sources import resolve_source

        src = resolve_source(source, str(self.kb.dir), self.kb.fs)
        loc = Locator("code", {"path": "store.py", "line": 1, "line_end": 1, "symbol": "Dog.save"})
        _, text, _ = _current(make_evidence_adapters(self.kb.dir)["code"], src, loc, Anchor("code"), "", lambda *_: {})
        self.assertTrue(text.startswith("    def save(self, obj):"), text)

    def test_ids_escape_separators_and_search_only_file_and_name(self) -> None:
        self.assertEqual(new_id("function", "a/b|c", "d:e.py", "f"), "fn.a%2Fb%7Cc/d%3Ae.py::f")
        self.assertEqual(search_text("fn.alpha/src/store.py::Cat.save"), "store Cat.save")

    def test_python_docstrings_are_marked_and_reviewed_rows_wait_for_code_changes(self) -> None:
        source = (
            '"""Store module."""\n\n'
            'def keep_confirmed():\n    """Saves confirmed row."""\n    return 1\n\n'
            'def keep_refuted():\n    """Saves refuted row."""\n    return 2\n\n'
            'def fresh():\n    """Fresh summary."""\n    return 3\n'
        )
        commit(self.repo, {"docs.py": source})
        self.kb.extract()
        nodes = {n["id"]: n for n in self.kb.rows().table("node")}
        mod_id = "mod.alpha/docs.py"
        confirmed_id = "fn.alpha/docs.py::keep_confirmed"
        refuted_id = "fn.alpha/docs.py::keep_refuted"
        fresh_id = "fn.alpha/docs.py::fresh"
        self.assertEqual(nodes[mod_id]["summary"], "Module docs.py /** Store module. */")
        self.assertEqual(nodes[fresh_id]["summary"], "function fresh in docs.py /** Fresh summary. */")

        # Simulate pre-existing tool rows written with bare docstrings before this change.
        rows = self.kb.rows()
        rows.upsert("node", dict(nodes[confirmed_id], summary="Saves confirmed row.", origin="extract", confidence="heuristic"))
        rows.upsert("node", dict(nodes[refuted_id], summary="Saves refuted row.", origin="extract", confidence="heuristic"))
        self.kb.codec.write(self.kb.dumps, rows)
        self.kb.review(f"node:{confirmed_id}", verdict="pass")
        self.kb.promote(f"node:{confirmed_id}")
        self.kb.review(f"node:{refuted_id}", verdict="refuted")

        # Re-extracting unchanged code keeps reviewed wording and verdicts intact.
        self.kb.extract()
        nodes = {n["id"]: n for n in self.kb.rows().table("node")}
        self.assertEqual(nodes[confirmed_id]["summary"], "Saves confirmed row.")
        self.assertEqual(nodes[confirmed_id]["confidence"], "confirmed")
        self.assertEqual(nodes[refuted_id]["summary"], "Saves refuted row.")

        # Once the code changes, summaries move to the marked comment form.
        changed = source.replace("return 1", "return 10").replace("return 2", "return 20")
        commit(self.repo, {"docs.py": changed})
        self.kb.extract()
        nodes = {n["id"]: n for n in self.kb.rows().table("node")}
        self.assertEqual(nodes[confirmed_id]["summary"], "function keep_confirmed in docs.py /** Saves confirmed row. */")
        self.assertEqual(nodes[confirmed_id]["confidence"], "heuristic")
        self.assertEqual(nodes[refuted_id]["summary"], "function keep_refuted in docs.py /** Saves refuted row. */")


if __name__ == "__main__":
    unittest.main()
