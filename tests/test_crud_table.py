"""A question on one table shows who creates, reads, updates and deletes: one line for each function. A cell is empty only
where the code was read and nothing was found; what the code does not say is `?`."""

from __future__ import annotations

import json
import re
import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.crud_table import NOT_KNOWN, crud_rows
from gungye_wiki.domain.relations import edges_in, grouped, lines_of_relations
from scripts import answer, query
from tests import test_what_a_list_may_miss as may
from tests.test_ddl_kb import commit

# one function that reads the table and also changes a table that only the running program knows
MIXED = '  void mixed(String t) { jdbc.queryForList("SELECT * FROM orders"); jdbc.update("DELETE FROM " + t); }\n}\n'
SHOP = may.SHOP.rstrip().removesuffix("}") + MIXED


def entry(rel: str, name: str, **more: str) -> dict:
    return {"rel": rel, "direction": "in", "under": "", "why": "", "item": {"id": name, "confidence": "tool-checked"}, **more}


def columns(rows: list) -> dict[str, str]:
    """Function -> the four cells: the letter where something was found, `?` where it is not known, `.` where it is empty."""
    return {row.id: "".join(c if row.found[c] else "?" if c in row.unknown else "." for c in "CRUD") for row in rows}


class CrudRowsTest(unittest.TestCase):
    def test_each_function_has_its_cells(self) -> None:
        groups = grouped([entry("creates", "f.a"), entry("reads", "f.a"), entry("updates", "f.b"), entry("deletes", "f.b"),
                          entry("contains", "s.shop")], {}, {})
        self.assertEqual(columns(crud_rows(groups, {})), {"f.a": "CR..", "f.b": "..UD"})

    def test_a_write_of_no_kind_is_not_known_and_a_save_never_deletes(self) -> None:
        saved = {"rel": "writes", "direction": "in", "under": "", "why": "", "item": {"id": "f.save", "confidence": "tool-checked", "said": "save"}}
        groups = grouped([entry("writes", "f.old"), saved, entry("writes", "f.both"), entry("creates", "f.both")], {}, {})
        self.assertEqual(columns(crud_rows(groups, {})), {"f.old": "?.??", "f.save": "?.?.", "f.both": "C.??"})

    def test_an_open_place_in_the_function_and_a_relation_left_out_are_not_known(self) -> None:
        gone = {"rel": "deletes", "direction": "in", "under": "", "why": "changed", "item": None, "other": "f.a"}
        refuted = {"rel": "updates", "direction": "in", "under": "", "why": "refuted", "item": None, "other": "f.a"}
        groups = grouped([entry("reads", "f.a"), entry("reads", "f.b"), gone, refuted], {}, {})
        self.assertEqual(columns(crud_rows(groups, {"f.b": NOT_KNOWN["writes"]})), {"f.a": ".R.?", "f.b": "?R??"})

    def test_an_empty_cell_needs_a_function_that_the_program_has_read(self) -> None:
        by_hand = {"rel": "reads", "direction": "in", "under": "", "why": "", "item": {"id": "f.a", "confidence": "heuristic", "by_hand": True}}
        groups = grouped([by_hand, entry("reads", "f.b"), {**by_hand, "rel": "creates", "item": {**by_hand["item"], "id": "f.b"}}], {}, {})
        self.assertEqual(columns(crud_rows(groups, {})), {"f.a": "?R??", "f.b": "CR.."})

    def test_a_delete_that_may_only_mark_is_not_known(self) -> None:
        groups = grouped([entry("updates", "f.turn", apart="value not in the code")], {}, {})
        self.assertEqual(columns(crud_rows(groups, {})), {"f.turn": "..U?"})


class TwoWayTest(unittest.TestCase):
    def test_a_two_way_relation_is_one_list_and_each_row_keeps_its_direction(self) -> None:
        def side(way: str, name: str) -> dict:
            item = {"id": name, "type": "ticket", "label": name, "place": "j:1", "confidence": "heuristic"}
            return {"rel": "relates_to", "direction": way, "under": "", "why": "", "item": item}

        entries = [side("in", "ticket.a"), side("out", "ticket.b"), side("out", "ticket.a")]  # a is stored from both ends
        name = ("관련", "related", True)
        groups = grouped(entries, {}, {"relates_to": "관련"}, {("relates_to", "in"): name, ("relates_to", "out"): name})
        self.assertEqual([(g["arrow"], g["name"], g["total"], g["shown"]) for g in groups], [("↔", "관련", 2, 2)])
        one = {"id": "ticket.x", "type": "ticket", "label": "X", "place": "", "confidence": "heuristic", "groups": groups}
        self.assertEqual(edges_in([one]), {("ticket.a", "relates_to", "ticket.x"), ("ticket.x", "relates_to", "ticket.b")})
        said = "\n".join(lines_of_relations([one], lambda item: "[x]", korean=True))
        self.assertIn("**`X ↔ *` 관련 (`relates_to`): 2개 중 2개**", said)


class CrudAnswerTest(unittest.TestCase):
    setUp = may.WhatAListMayMissTest.setUp
    add, run_it, tables, bind = (may.WhatAListMayMissTest.add, may.WhatAListMayMissTest.run_it,
                                 may.WhatAListMayMissTest.tables, may.WhatAListMayMissTest.bind)

    def shop(self) -> None:
        commit(self.top / "api", {"src/Orders.java": SHOP})
        self.tables()
        self.bind()

    def rows(self, said: str) -> dict[str, list[str]]:
        """Function -> its four cells as they are written."""
        return {m[1]: [c.strip() for c in m[2].split("|")] for m in re.finditer(r"^ *\| [^|]*::Shop\.(\w+)\b[^|]*\|(.*)\|$", said, re.M)}

    def test_a_question_on_one_table_shows_the_table(self) -> None:
        self.shop()
        for command in (answer, query):
            said = self.run_it(command, "orders 테이블")[1]
            with self.subTest(command.__name__):
                rows = self.rows(said)
                self.assertEqual({name: "".join(c if cell.startswith("`:") else "?" if cell.startswith("?") else "." if not cell else cell
                                                for c, cell in zip("CRUD", cells, strict=True)) for name, cells in rows.items()},
                                 {"put": "C...", "fix": "..U.", "hide": "..U.", "back": "..U.", "turn": "..U?", "drop": "...D",
                                  "both": "..U.", "keep": "?.?.", "see": ".R..", "mixed": "?R??"})
                self.assertIn("orders ← *", said)
                self.assertIn("[merge]", rows["keep"][0])
                self.assertIn("[UPDATE deleted_at]", rows["hide"][2])
                self.assertIn("더 있을 수 있습니다" if command is answer else "there may be more", said)
                self.assertEqual(rows["put"][0], f"`:{SHOP.splitlines().index(next(l for l in SHOP.splitlines() if ' put(' in l)) + 1}`")

    def test_a_question_for_one_kind_lists_only_that(self) -> None:
        self.shop()
        said = self.run_it(answer, "orders 테이블을 누가 지워?")[1]
        self.assertNotIn("| C | R | U | D |", said)
        self.assertIn("`orders ← *` 이 테이블의 행을 지우는 코드 (`deletes`): 1개 중 1개", said)
        self.assertIn("orders ← * deleted by (deletes): 1 of 1", self.run_it(query, "who deletes from the orders table?")[1])

    def test_the_other_end_has_the_arrow_the_other_way_and_the_name_of_that_end(self) -> None:
        self.shop()
        said = self.run_it(answer, "Shop.drop 이 뭘 지워?")[1]
        self.assertIn("`Shop.drop(Long) → *` 이 코드가 행을 지우는 테이블 (`deletes`): 1개 중 1개", said)
        packet = json.loads(self.run_it(answer, "Shop.drop 이 뭘 지워?", "--format", "json")[1])
        group = next(g for one in packet["relations"] for g in one["groups"] if g["rel"] == "deletes")
        self.assertEqual((group["arrow"], group["name"], group["name_en"]), ("→", "이 코드가 행을 지우는 테이블", "deletes from"))


if __name__ == "__main__":
    unittest.main()
