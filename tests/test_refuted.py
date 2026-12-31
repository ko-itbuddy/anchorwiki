"""What review refuted is kept, but no search, answer or path uses it unless it is asked for."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.living_codec import rows_here, WikiCodec  # noqa: E402
from gungye_wiki.application import wiki_reads  # noqa: E402
from gungye_wiki.domain.model import REVIEWABLE_TABLES, Rows  # noqa: E402
from gungye_wiki.domain.refuted import refuted_rows, without_refuted  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256, parse_row_key, row_key_for_row  # noqa: E402
from scripts import answer, build, check, extract, fetch, ingest, query, record, refresh, review  # noqa: E402
from tests.test_map_kb import commit, git, run  # noqa: E402
from tests.hashes import read_of  # noqa: E402

SHOP = ROOT / "examples" / "shop"
FN = "fn.shop-code/"
CHECK, REQUEST = FN + "refunds.py::check_refund_window", FN + "refunds.py::request_refund"
CANCEL = FN + "orders.py::cancel_order"


def stored(kb: Path) -> Rows:
    return rows_here(kb)


class TestRefutedRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        for folder in ("code", "docs", "kb"):
            shutil.copytree(SHOP / folder, cls.template / folder, ignore=shutil.ignore_patterns("kb.db*", ".state"))
        toml = cls.template / "kb" / "kb.toml"
        pack = (ROOT / "packs" / "code-repo").as_posix()
        toml.write_text(toml.read_text(encoding="utf-8").replace("packs/code-repo", pack), encoding="utf-8")
        git(cls.template / "code", "init", "-b", "main")
        commit(cls.template / "code", {})
        for script in (fetch, ingest, extract, refresh):  # the example is committed anew: refresh takes its evidence over
            done = run(script.main, "--kb", str(cls.template / "kb"))
            assert done[0] == 0, done
        # The example's everyday words were reviewed and lead to rows of their own: take the verdicts back.
        rows = stored(cls.template / "kb")
        rows.set_table("review", [r for r in rows.table("review") if "|say." not in r["row_key"]])
        rows.set_table("term", [{**t, "confidence": "heuristic"} if t["concept"].startswith("say.") else t for t in rows.table("term")])
        WikiCodec().write(str(cls.template / "kb" / "dumps"), rows)

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb = self.root / "kb"
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root / "cache")))

    def ok(self, script, *args: str) -> str:
        done = run(script.main, *args, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        return done[1]

    def refute(self, key: str, verdict: str = "refuted") -> None:
        self.ok(review, "add", "--row-key", key, *read_of(self.kb, key), "--verdict", verdict, "--reason", "read it")

    def plan(self, *steps: tuple[str, dict, str]) -> str:
        path = self.root / "plan.json"
        data = {"question": "q", "steps": [{"op": op, "args": args, "out": out} for op, args, out in steps]}
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def way(self, a: str, b: str, *more: str) -> str:
        return self.ok(query, "--plan", self.plan(("Path", {"a": a, "b": b}, "p")), *more)

    def around(self, name: str, *more: str) -> str:
        plan = self.plan(("Seed", {"text": name, "limit": 1}, "s"), ("Expand", {"var": "s"}, "g"))
        return self.ok(answer, "--plan", plan, *more)

    def test_a_node_and_everything_on_it(self) -> None:
        self.assertIn(CANCEL, self.ok(query, "cancel_order"))
        self.refute(f"node:{CANCEL}")
        for script in (query, answer):
            with self.subTest(script.__name__):
                self.assertNotIn(CANCEL, self.ok(script, "cancel_order"))
                shown = [x for x in self.ok(script, "cancel_order", "--include-refuted").splitlines() if CANCEL in x]
                self.assertTrue(shown)
                for line in shown:
                    self.assertIn("[refuted]", line)
                    self.assertNotIn("미확인", line)
        self.assertIsNotNone(stored(self.kb).get("node", (CANCEL,)))
        self.ok(build)
        self.assertNotIn("FAIL", self.ok(check))

    def test_a_relation_is_no_way_through(self) -> None:
        step = f"{REQUEST} --calls--> {CHECK}"
        self.assertIn(step, self.way(REQUEST, CHECK))
        self.refute(f"edge:{REQUEST}|calls|{CHECK}")
        self.assertNotIn(step, self.way(REQUEST, CHECK))
        self.assertNotIn(step, self.way(REQUEST, CHECK, "--include-refuted"))
        said = f"`{REQUEST}` --`calls`--> `{CHECK}`"
        self.assertNotIn(said, self.around("request_refund"))
        (line,) = [x for x in self.around("request_refund", "--include-refuted").splitlines() if said in x]
        self.assertIn("`[refuted]`", line)
        self.assertNotIn("미확인", line)
        packet = json.loads(self.around("request_refund", "--include-refuted", "--format", "json"))
        self.assertEqual([e["confidence"] for e in packet["edges"] if (e["src"], e["dst"]) == (REQUEST, CHECK)], ["refuted"])

    def test_words_and_concepts_stop_matching(self) -> None:
        for key, words in (
            ("term:쿠폰|coupon", "쿠폰"),
            (f"node_concept:{FN}payments.py::charge|payment", "결제"),
            ("concept:order", "주문"),
        ):
            with self.subTest(key):
                before = self.ok(query, words)
                self.refute(key)
                self.assertNotEqual(self.ok(query, words), before)

    def test_a_link_does_not_come_back_because_the_text_names_the_node(self) -> None:
        self.ok(query, "cancel_order")  # the texts of the passages are here from now on: the links are made of them
        derived = {(r["chunk_id"], r["node_id"]) for r in self._rules()}
        link = next(r for r in stored(self.kb).table("chunk_node") if (r["chunk_id"], r["node_id"]) in derived)
        text = next(c["text"] for c in stored(self.kb).table("chunk") if c["chunk_id"] == link["chunk_id"])
        plan = self.plan(("Seed", {"text": text[:60], "limit": 30}, "s"), ("Chunks", {"var": "s"}, "c"))
        self.ok(query, "--plan", plan)
        self.refute(f"chunk_node:{link['chunk_id']}|{link['node_id']}")
        used: list[tuple[str, str]] = []
        real = wiki_reads.row_key_for_row

        def look(table, row):
            if table == "chunk_node":
                used.append((row["chunk_id"], row["node_id"]))
            return real(table, row)

        with mock.patch.object(wiki_reads, "row_key_for_row", look):
            self.ok(query, "--plan", plan)
        self.assertIn((link["chunk_id"], link["node_id"]), used)  # it was derived again, and then compared

    def _rules(self) -> list[dict[str, str]]:
        from gungye_wiki.adapters.pack_toml import TomlPackLoader
        from gungye_wiki.domain.derived import derive_chunk_node_rules

        return derive_chunk_node_rules(stored(self.kb), TomlPackLoader().load(str(ROOT / "packs" / "code-repo")))

    def test_only_what_it_says_now_is_refuted(self) -> None:
        self.refute(f"node:{CANCEL}")
        self.refute(f"node:{CANCEL}", "unresolved")  # a later review looked again
        self.assertIn(CANCEL, self.ok(query, "cancel_order"))
        self.refute("node:rule.free_shipping")
        rule = dict(stored(self.kb).get("node", ("rule.free_shipping",)))
        self.assertNotIn("rule.free_shipping", self.ok(query, "무료 배송"))
        self.ok(record, "node", "--json", json.dumps({**rule, "summary": "50,000원 이상 주문은 무료 배송이다."}))
        self.assertIn("[heuristic:미확인] rule.free_shipping", self.ok(query, "무료 배송"))

    def test_the_kept_view_knows_the_reviews(self) -> None:
        self.ok(query, "cancel_order")
        self.refute(f"node:{CANCEL}")
        self.ok(query, "cancel_order")
        kept = sorted(self.root.glob("cache/views/*/*/view.json"))
        self.ok(query, "cancel_order", "--include-refuted")
        both = sorted(self.root.glob("cache/views/*/*/view.json"))  # the one with refuted rows stands beside the other
        self.assertEqual((len(kept), len(both)), (1, 2))
        self.assertLessEqual(set(kept), set(both))
        self.assertNotIn(CANCEL, self.ok(query, "cancel_order"))


class TestEveryKindOfRow(unittest.TestCase):
    def test_nothing_is_left_of_it(self) -> None:
        rows = without_refuted(stored(SHOP / "kb"))  # the example holds refuted words of its own
        evidence: dict[str, list[dict]] = {}
        for item in rows.table("evidence"):
            evidence.setdefault(item["row_key"], []).append(item)
        for table in sorted(REVIEWABLE_TABLES):
            self.assertTrue(rows.table(table), table)
            for row in rows.table(table):
                key = row_key_for_row(table, row)
                reviewed = rows.copy()
                reviewed.upsert("review", {
                    "row_key": key, "round": 9, "verdict": "refuted", "reason": "x", "reviewer_checklist_version": "1",
                    "reviewed_at": "2026-01-01T00:00:00+00:00",
                    "row_sha256": compute_row_sha256(table, row, evidence.get(key, [])),
                })
                gone, left = refuted_rows(reviewed), without_refuted(reviewed)
                self.assertIn(key, gone)
                self.assertIsNone(left.get(table, parse_row_key(key)[1]))
                self.assertFalse({e["row_key"] for e in left.table("evidence")} & gone)
                nodes, concepts = {n["id"] for n in left.table("node")}, {c["key"] for c in left.table("concept")}
                self.assertTrue(all(e["src"] in nodes and e["dst"] in nodes for e in left.table("edge")))
                self.assertTrue(all(c["node_id"] in nodes for c in left.table("chunk_node")))
                self.assertTrue(all(t["concept"] in concepts for t in left.table("term")))
                self.assertTrue(all({r["src"], r["dst"]} <= concepts for r in left.table("concept_rel")))
                self.assertTrue(all(r["concept"] in concepts and r["node_id"] in nodes for r in left.table("node_concept")))
        self.assertIs(without_refuted(rows), rows)


if __name__ == "__main__":
    unittest.main()
