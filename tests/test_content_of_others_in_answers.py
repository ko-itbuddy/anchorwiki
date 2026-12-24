"""Rows that hold content of a KB which is not public come out in no answer; the answer says how many, and nothing of them."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.peers import PeersOfThisMachine, read_identity  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from scripts import answer, check, peers, query  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.test_peers import NamingCase, a_node  # noqa: E402

WORD = "approve_refund_now"


class TestContentOfOthers(NamingCase):
    def setUp(self) -> None:
        super().setUp()
        self.shop = self.new_kb("shop", "--name", "shop", "--visibility", "private")
        self.tell(self.shop, WORD)
        self.home = self.new_kb("home", "--name", "home")
        rows = Rows.empty()
        rows.upsert("node", self.rule("rule.told", f"refunds go through {WORD}()"))
        rows.upsert("node", self.rule("rule.own", "refunds take seven days"))
        self.assertEqual(self.write(self.home, rows)[1], "")  # the list is empty: nothing to compare with

    def rule(self, node_id: str, label: str) -> dict:
        return a_node(node_id, label=label, attrs_json=json.dumps({"doc_id": "d"}))

    def tell(self, kb: Path, name: str) -> None:
        rows = Rows.empty()
        rows.upsert("source", {"name": "store-api", "kind": "code", "location": "../api", "main_branch": "main", "settings_json": "{}"})
        rows.upsert("node", a_node(f"fn.store-api/app/refunds.py::{name}", type="function", label=name, origin="extract"))
        self.assertEqual(self.write(kb, rows)[1], "")

    def said(self, script=answer, *more: str) -> str:
        code, out, err = run(script.main, *(more or ("refunds",)), "--kb", str(self.home))
        self.assertEqual(code, 0, out + err)
        return out + err

    def shown(self) -> set[str]:
        for script in (answer, query):
            text = self.said(script)
            found = {name for name in ("rule.told", "rule.own") if name in text}
            self.assertIn("rule.own", found)
        packet = json.loads(run(answer.main, "refunds", "--format", "json", "--kb", str(self.home))[1])
        self.assertEqual({f["id"] for f in packet["facts"]}, found)
        return found

    def test_it_is_left_out_as_soon_as_the_other_one_is_on_the_list(self) -> None:
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(run(check.main, "--kb", str(self.home))[0], 1)
        for _ in range(2):  # made anew, then the kept view
            self.assertEqual(self.shown(), {"rule.own"})
            self.assertIn("1개를 뺐습니다", self.said())
            self.assertIn("left out: 1 row(s)", self.said(query))
        for text in (self.said(), self.said(query), self.said(answer, "refunds", "--in-parts"), self.said(answer, WORD), self.said(query, WORD)):
            self.assertIn("1", text)
            self.assertNotIn("shop", text)
            self.assertNotIn("go through", text)
        self.assertNotIn(WORD, self.said())

    def test_a_new_row_over_there_changes_the_next_answer(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", self.rule("rule.later", "refunds need close_the_drawer()"))
        self.assertEqual(self.write(self.home, rows)[1], "")
        self.ok(peers, "add", str(self.shop))
        self.assertIn("rule.later", self.said())
        self.tell(self.shop, "close_the_drawer")
        self.assertNotIn("rule.later", self.said())

    def test_one_that_cannot_be_read_is_counted_and_the_rows_stay(self) -> None:
        self.ok(peers, "add", str(self.shop))
        self.assertEqual(self.shown(), {"rule.own"})
        (self.shop / "dumps").rename(self.shop / "away")
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.assertIn("1개를 읽지 못해", self.said())
        self.assertIn("not compared: 1 knowledge base(s)", self.said(query))
        self.assertNotIn("shop", self.said())

    def test_the_readable_ones_are_compared_although_another_is_away(self) -> None:
        other = self.new_kb("other", "--name", "other", "--visibility", "private")
        for kb in (self.shop, other):
            self.ok(peers, "add", str(kb))
        (other / "dumps").rename(other / "away")
        self.assertEqual(self.shown(), {"rule.own"})
        self.assertIn("1개를 읽지 못해", self.said())

    def test_a_private_kb_and_public_ones_change_nothing(self) -> None:
        self.ok(peers, "add", str(self.shop))
        me = read_identity(self.home)
        rows = self.write(self.home, Rows.empty())[0]
        self.assertEqual(PeersOfThisMachine(self.home, me).compared(rows).left_out, 1)
        toml = self.shop / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('"private"', '"public"'), encoding="utf-8")
        self.assertEqual(self.shown(), {"rule.told", "rule.own"})
        self.assertNotIn("뺐습니다", self.said())


if __name__ == "__main__":
    unittest.main()
