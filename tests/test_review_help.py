"""The reviewer gets a fair sample of many descriptions, and every line that names the function it judges."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.application.review_help import searched_name  # noqa: E402
from folders import remove_tree  # noqa: E402
from hosted import HOST  # noqa: E402
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402

ORDERS = "def round_price(p):\n    return round_price(p)\n\n\ndef add_fee(p):\n    return p + 300\n\n\ndef add_fees(p):\n    return p\n"


class ReviewHelpTest(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        commit_push(self.author, {
            "code/orders.py": ORDERS, "code/app.py": "from orders import add_fee\n\ntotal = add_fee(1)\n",
            "code/tests/orders.py": "round_price(1)\n",
        }, "orders")
        self.register()

    def describe(self, name: str, line: int, summary: str = "said by a model") -> str:
        row = {"id": f"fn.{name}", "type": "function", "label": name, "summary": summary, "origin": "owner", "confidence": "heuristic",
               "attrs_json": json.dumps({"path": "orders.py", "symbol": name})}
        proof = {"kind": "code", "source": "app", "locator_json": json.dumps({"path": "orders.py", "line": line, "line_end": line + 1})}
        self.ok("record", "node", "--json", json.dumps(row), "--evidence", json.dumps(proof))
        return f"node:fn.{name}"

    def next(self, *args: str) -> dict:
        return json.loads(self.cli("review", "next", *args).stdout)

    def test_the_lines_that_name_a_function(self) -> None:
        alone = self.next("--row-key", self.describe("round_price", 1))["name_in_code"]
        self.assertEqual((alone["places"], alone["places_not_shown"]), ([], 0))
        self.assertEqual((alone["files_not_searched"].get("test_file"), list(alone["sources_searched"]), alone["sources_not_read"]), (1, ["app"], {}))
        used = self.next("--row-key", self.describe("add_fee", 5))["name_in_code"]
        self.assertEqual(used["places"], ["app:app.py:3: total = add_fee(1)", "app:app.py:1: from orders import add_fee"])

    def test_a_caller_in_another_source_and_a_source_that_cannot_be_read(self) -> None:
        commit_push(self.author, {"shop/main.py": "print(round_price(2))\n", "far/far.py": "x = 1\n"}, "a shop")
        git(self.user, "pull", "-q", "origin", "main")
        self.ok("add_source", "shop", str(self.user / "shop"), "--kind", "code", "--branch", "main")
        away = self.user.parent / "away"
        git(self.author, "clone", "-q", f"{HOST}remote.git", str(away))
        self.ok("add_source", "away", str(away / "far"), "--kind", "code", "--branch", "main")  # its own files: one thing stands in a wiki once
        remove_tree(away)
        found = self.next("--row-key", self.describe("round_price", 1))["name_in_code"]
        self.assertEqual(found["places"], ["shop:main.py:1: print(round_price(2))"])
        self.assertEqual((sorted(found["sources_searched"]), list(found["sources_not_read"])), (["app", "shop"], ["away"]))

    def test_uses_come_before_strings_imports_and_comments(self) -> None:
        notes = "".join(f"# add_fee {n}\n" for n in range(25))
        commit_push(self.author, {"code/a_notes.py": notes + 'from orders import add_fee\nsaid = "add_fee"\ntotal = add_fee(1)\n', "code/app.py": "x = 1\n"}, "notes")
        self.ok("fetch")
        found = self.next("--row-key", self.describe("add_fee", 5))["name_in_code"]
        self.assertEqual([p.split(":")[2] for p in found["places"][:4]], ["28", "27", "26", "1"])
        self.assertEqual((len(found["places"]), found["places_not_shown"]), (20, 8))
        self.assertNotIn("not looked at", found["about"])
        commit_push(self.author, {"code/a_notes.py": notes}, "only notes")
        self.ok("fetch")
        self.assertIn("none of the lines shown looks like a use, and 5 more were not looked at", self.next("--row-key", "node:fn.add_fee")["name_in_code"]["about"])

    def test_only_what_can_be_called_is_searched(self) -> None:
        def row(kind: str, symbol: str) -> dict:
            return {"type": kind, "attrs_json": json.dumps({"symbol": symbol})}

        self.assertEqual([searched_name(row("function", s)) for s in ("run", "Shop.run", "Shop::run", "")], ["run", "run", "run", ""])
        self.assertEqual(searched_name(row("module", "Shop")), "")


class SampleTest(GitKBCase):
    def fill(self, count: int) -> None:
        codec, dumps = WikiCodec(), str(self.kb / "dumps")
        rows = codec.read(dumps)
        rows.set_table("node", rows.table("node") + [
            {"id": f"rule.{n}", "type": "concept", "label": f"rule {n}", "summary": f"text {n}", "attrs_json": "{}",
             "origin": "agent", "confidence": "heuristic"} for n in range(count)
        ])
        codec.write(dumps, rows)

    def sample(self) -> dict:
        return json.loads(self.ok("review", "next", "--sample"))

    def test_fifty_are_drawn_and_the_others_stay_unconfirmed(self) -> None:
        self.fill(60)
        first = self.sample()
        self.assertEqual((first["waiting"], first["drawn"], len(set(first["row_keys"])), first["review_all_from_refuted"]), (60, 50, 50, 3))
        self.assertIn("50 of 60", first["about"])
        self.assertIn("the other 10 stay 미확인", first["about"])
        self.assertEqual(self.sample(), first)
        self.assertNotEqual(first["row_keys"], sorted(first["row_keys"]))
        wrong = {f"node:rule.{n}" for n in range(0, 60, 10)}  # 6 of 60
        self.assertGreaterEqual(len(wrong.intersection(first["row_keys"])), first["review_all_from_refuted"])
        self.assertIn(self.next_key(), {f"node:rule.{n}" for n in range(60)})
        self.assertEqual({n["confidence"] for n in WikiCodec().read(str(self.kb / "dumps")).table("node") if n["id"].startswith("rule.")}, {"heuristic"})

    def next_key(self) -> str:
        return json.loads(self.ok("review", "next"))["row_key"]

    def test_fifty_or_fewer_are_all_reviewed(self) -> None:
        self.fill(50)
        told = self.sample()
        self.assertEqual((told["drawn"], len(told["row_keys"])), (50, 50))
        self.assertNotIn("review_all_from_refuted", told)


if __name__ == "__main__":
    unittest.main()
