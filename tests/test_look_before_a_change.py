"""Somebody who asks what to look at before a change gets all that is linked, one step further by kind, and never "it is affected"."""

from __future__ import annotations

import json
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.look_uc import places_to_look
from gungye_wiki.application.relations_uc import direct_relations
from gungye_wiki.domain.answer_schema import grade_badge
from gungye_wiki.domain.look_at import SHOWN, asks_what_to_look_at, in_order
from gungye_wiki.domain.pack_merge import merge_packs
from gungye_wiki.domain.relations import edges_in, ids_on_lines, lines_of_relations

PACKS = Path(__file__).resolve().parents[1] / "packs"
LOADER = TomlPackLoader()
PACK = merge_packs([LOADER.load(str(PACKS / name)) for name in ("code-repo", "jira-tickets", "policy-docs", "ui-design")], LOADER.catalogue())


class Known(dict):
    def read(self, keys) -> None:
        """All of it is here."""


class Store:
    """Rows in memory; `evidence` for every relation but those in `bare`."""

    def __init__(self, nodes: dict[str, str], edges: list[tuple[str, str, str]], bare: tuple = ()) -> None:
        self.nodes = {i: {"id": i, "type": kind, "label": i.split(".", 1)[1], "attrs_json": "{}", "confidence": "heuristic"} for i, kind in nodes.items()}
        self.edges, self.bare, self.asked = edges, bare, []

    def neighbours(self, ids, rel=None, direction="both", depth=1):
        self.asked.append(list(ids))
        near = set(ids)
        want = None if rel is None else ({rel} if isinstance(rel, str) else set(rel))
        found = [e for e in self.edges if (want is None or e[1] in want) and (e[0] in near and direction != "in" or e[2] in near and direction != "out")]
        ends = near | {end for e in found for end in (e[0], e[2])}
        return ([self.nodes[i] for i in sorted(ends) if i in self.nodes],
                [{"src": a, "rel": r, "dst": b, "confidence": "tool-checked", "origin": "extract"} for a, r, b in sorted(found)])

    def edges_of(self, ids, rel=None, direction="both", depth=1):
        return self.neighbours(ids, rel=rel, direction=direction, depth=depth)[1]

    def evidence(self, key):
        if key in self.bare:
            return []
        return [{"row_key": key, "seq": 0, "source": "shop", "kind": "code", "anchor_json": '{"commit": "c0ffee1"}',
                 "locator_json": json.dumps({"path": "a.py", "line": 3, "line_end": 4})}]

    def evidence_of(self, keys):
        return {key: self.evidence(key) for key in keys}

    def reading(self):
        return nullcontext()


def ask(question: str, called: list[str], store: Store, *, stale: dict | None = None, full: Store | None = None) -> list[dict]:
    view = SimpleNamespace(full=full or store, stale=Known(stale or {}), newer=Known(), refuted=Known(), refuted_at=Known(), by_person=Known(),
                           addresses=[], decisions=Known())
    outcome = SimpleNamespace(bundle={}, several={})
    names = {one: one.split(".", 1)[1] for one in called}
    asked = direct_relations(view, store, PACK, question, names, outcome, lambda keys: {})
    return asked + places_to_look(view, store, PACK, asked, outcome, lambda keys: {}, lambda some: None)


def text(relations: list[dict], korean: bool = True) -> str:
    return "\n".join(lines_of_relations(relations, grade_badge, korean=korean))


SHOP = {"table.orders": "table", "column.orders_state": "column", "column.orders_day": "column", "function.close_order": "function", "function.nightly": "function",
        "function.read_day": "function", "requirement.states": "requirement", "ticket.shop_7": "ticket", "ticket.shop_8": "ticket", "ticket.shop_9": "ticket", "module.shop": "module",
        "article.law_1": "article", "screen.cart": "screen", "route.close": "route"}
LINKS = [("table.orders", "has", "column.orders_state"), ("table.orders", "has", "column.orders_day"),
         ("function.close_order", "updates", "table.orders"), ("function.nightly", "calls", "function.close_order"), ("route.close", "routes", "function.close_order"),
         ("requirement.states", "specifies", "column.orders_state"), ("ticket.shop_7", "changes", "column.orders_state"),
         ("ticket.shop_7", "relates_to", "ticket.shop_8"), ("ticket.shop_8", "relates_to", "ticket.shop_9"),
         ("module.shop", "contains", "function.close_order"), ("module.shop", "contains", "function.read_day"), ("function.read_day", "calls", "function.close_order")]


class TheQuestion(unittest.TestCase):
    def test_words_of_every_day(self) -> None:
        for question in ("orders 테이블 바꾸면 뭐 봐야 해?", "orders 고치기 전에 살펴볼 곳", "orders 를 수정하면 어디가 깨져?", "이 정책을 바꾸면 어느 화면, 코드, 테이블을 고쳐야 해?",
                         "orders 지우려는데 확인할 곳 있어?", "orders 변경 시 영향 범위", "orders 바꿀 때 조심할 거", "orders 의 영향도",
                         "what should I look at before I change orders?", "what breaks if I rename orders?", "what is affected by changing orders", "impact of dropping orders"):
            with self.subTest(question):
                self.assertTrue(asks_what_to_look_at(question, ["orders"]))

    def test_who_changes_it_is_another_question(self) -> None:
        for question in ("orders 를 누가 바꿔?", "orders 를 바꾸는 코드 보여줘", "orders", "orders 확인하는 곳", "who changes orders?", "orders 바꾸면 환불은 며칠이야?",
                         "change_impact 를 누가 불러?", "what calls orders?"):
            with self.subTest(question):
                self.assertFalse(asks_what_to_look_at(question, ["orders", "change_impact"]))


class BeforeAChange(unittest.TestCase):
    def test_a_column_leads_to_its_code_its_rule_and_its_ticket(self) -> None:
        said = text(ask("orders_state 바꾸면 뭐 봐야 해?", ["column.orders_state"], Store(SHOP, LINKS)))
        for wanted in ("이것을 정하는 규칙 (`specifies`): 1개 중 1개", "`requirement.states`", "이것을 바꾸는 티켓 (`changes`): 1개 중 1개", "`ticket.shop_7`",
                       "이 열이 든 테이블에서도 찾음", "`function.close_order`", "영향을 받는다고 확인한 것은 아닙니다", "shop:a.py:3-4"):
            self.assertIn(wanted, said)
        self.assertNotIn("orders_day", said)  # another column of the table is no place to look at
        self.assertIn("관계 1개 중 1개** · 이것을 따라 바뀌어야 할 수 있음", said)  # in the table of who creates, reads, updates and deletes

    def test_the_direction_is_the_one_of_the_catalogue(self) -> None:
        found = ask("close_order 바꾸면 뭐 봐야 해?", ["function.close_order"], Store(SHOP, LINKS))
        look = {(g["rel"], g["direction"]): bool(g.get("look")) for g in found[0]["groups"]}
        self.assertEqual(look, {("contains", "in"): False, ("calls", "in"): True, ("routes", "in"): True, ("updates", "out"): False})
        self.assertEqual([g["rel"] for g in found[0]["groups"]], [r for r in in_order(PACK) if (r, "in") in look or (r, "out") in look])

    def test_a_table_with_many_links_loses_none(self) -> None:
        many = {f"function.f{n:03}": "function" for n in range(400)}
        links = [(one, "reads" if n % 2 else "updates", "table.orders") for n, one in enumerate(many)]
        found = ask("orders 바꾸면 뭐 봐야 해?", ["table.orders"], Store({**SHOP, **many}, [*LINKS, *links]))
        said = text(found)
        self.assertEqual([one for one in many if f"`{one}`" not in said], [])
        self.assertIn("관계 401개 중 401개**", said)
        self.assertEqual(sum(g["total"] for g in found[0]["groups"]), 403)  # with its two columns

    def test_a_module_and_a_table_start_at_what_is_in_them(self) -> None:
        found = ask("shop 바꾸면 뭐 봐야 해?", ["module.shop"], Store(SHOP, LINKS))
        self.assertEqual([(one["id"], one.get("as")) for one in found], [("module.shop", None), ("function.close_order", "part")])
        self.assertEqual(found[0]["look"]["parts"], 2)
        self.assertEqual(sum(("function.read_day", "calls", "function.close_order") == e for e in edges_in(found)), 1)
        found = ask("orders 바꾸면 뭐 봐야 해?", ["table.orders"], Store(SHOP, LINKS))
        self.assertEqual([(one["id"], one.get("as")) for one in found], [("table.orders", None), ("column.orders_state", "part")])

    def test_a_method_of_a_class_is_in_its_module_too(self) -> None:
        nodes = {"module.m": "module", "class.c": "class", "function.deep": "function", "function.far": "function"}
        links = [("module.m", "contains", "class.c"), ("class.c", "contains", "function.deep"), ("function.far", "calls", "function.deep")]
        self.assertIn("`function.far`", text(ask("m 고치기 전에 볼 것", ["module.m"], Store(nodes, links))))

    def test_one_step_further_is_counted_by_kind_and_says_what_it_leaves_out(self) -> None:
        callers = {f"function.c{n:02}": "function" for n in range(SHOWN + 7)}
        links = [*LINKS, *((one, "calls", "function.close_order") for one in callers), *((one, "calls", "function.nightly") for one in callers)]
        found = ask("orders 바꾸면 뭐 봐야 해?", ["table.orders"], Store({**SHOP, **callers}, links))
        calls = next(kind for kind in found[0]["look"]["further"] if kind["rel"] == "calls")
        self.assertEqual((calls["total"], calls["shown"], len(calls["items"])), (len(callers) + 2, SHOWN, SHOWN))  # nightly and read_day too
        said = text(found)
        self.assertIn(f"이것을 부르는 곳 (`calls`): {len(callers) + 2}개 중 {SHOWN}개, {len(callers) + 2 - SHOWN}개는 줄임", said)
        self.assertIn("(`function.close_order` 를 거쳐)", said)
        self.assertIn("이 코드가 처리하는 API (`routes`): 1개 중 1개\n", said)
        self.assertLessEqual({item["id"] for item in calls["items"]}, ids_on_lines(found))

    def test_a_link_without_a_reason_is_named_and_not_followed(self) -> None:
        store = Store(SHOP, LINKS)
        found = ask("shop_7 바꾸면 뭐 봐야 해?", ["ticket.shop_7"], store)
        said = text(found)
        self.assertIn("관련(까닭 없음) (`relates_to`): 1개 중 1개** · 이어진 까닭이 적혀 있지 않아 더 따라가지 않음", said)
        self.assertNotIn("shop_9", said)
        self.assertNotIn(["ticket.shop_8"], store.asked)

    def test_marks_are_those_of_every_answer(self) -> None:
        bare = Store(SHOP, LINKS, bare=("edge:function.nightly|calls|function.close_order",))
        said = text(ask("orders 바꾸면 뭐 봐야 해?", ["table.orders"], bare))
        self.assertRegex(said, r"`\[tool-checked\]` `function\.nightly` .*\[관계의 근거 없음, 위치는 항목의 것\]")
        current = Store(SHOP, [e for e in LINKS if e[0] != "function.nightly"])
        stale = {"edge:function.nightly|calls|function.close_order": [{"status": "changed"}]}
        said = text(ask("orders 바꾸면 뭐 봐야 해?", ["table.orders"], current, full=Store(SHOP, LINKS), stale=stale))
        self.assertIn("(`calls`): 2개 중 1개, 1개는 원본이 바뀜", said)
        self.assertNotIn("`function.nightly`", said)

    def test_a_thing_that_nothing_is_linked_to_says_so(self) -> None:
        for korean, words in ((True, "살펴볼 곳이 없다는 뜻은 아닙니다"), (False, "does not mean that there is nothing to look at")):
            self.assertIn(words, text(ask("cart 바꾸면 뭐 봐야 해?", ["screen.cart"], Store(SHOP, LINKS)), korean))

    def test_other_questions_are_answered_as_before(self) -> None:
        found = ask("orders 를 누가 바꿔?", ["table.orders"], Store(SHOP, LINKS))
        self.assertEqual(len(found), 1)
        self.assertNotIn("look", found[0])
        self.assertNotIn("이것을 따라", text(found))

    def test_impact_boilerplate_is_dropped_from_terms_and_omitted_footer_stays_consistent(self) -> None:
        from gungye_wiki.application.parts_uc import _terms
        from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, render_answer_markdown
        from gungye_wiki.domain.look_at import boilerplate_words

        drop = boilerplate_words()
        for word in ("breaks", "if", "remove", "what", "i"):
            self.assertIn(word, drop)
        self.assertEqual(list(_terms("what breaks if I remove save_order")), ["save_order"])

        fact = CitedFact(id="fn.shop/a.py::save_order", node_type="function", label="save_order", summary="saves", confidence="heuristic")
        packet = AnswerPacket(
            question="what breaks if I remove save_order",
            kb="shop",
            synced_at="",
            store_fingerprint="abc123",
            sync_mode="manual",
            sync_fetched=(),
            facts=(fact,),
            edges=(),
            parts={"hold_a_word": 5, "not_shown": 5, "not_shown_with_every_word": 0},
            result="ok",
        )
        rendered = render_answer_markdown(packet)
        self.assertNotIn("모두 5개이고, 그 가운데 5개는 여기 없습니다", rendered)
        self.assertIn("위에 보인 행과 별도로", rendered)

    def test_answer_drops_impact_boilerplate_from_missing_and_lacks(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        from old_form import commit
        from test_add_source import run
        from test_id_migration import _KB
        from scripts import answer as answer_cli, build as build_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "shop"
            commit(repo, {"a.py": "def save_order():\n    return 1\n"})
            kb = _KB(root)
            kb.source("shop", repo)
            kb.extract()
            self.assertEqual(run(build_cli, "--kb", str(kb.dir))[0], 0)
            code, out = run(answer_cli, "--kb", str(kb.dir), "what breaks if I remove save_order", "--format", "json")
            self.assertEqual(code, 0, out)
            data = json.loads(out)
            for word in ("breaks", "if", "remove"):
                self.assertNotIn(word, data.get("missing", []))
                for row in data.get("facts", []):
                    self.assertNotIn(word, row.get("lacks", []))

    def test_check_results_are_in_numerical_order(self) -> None:
        import tempfile
        from pathlib import Path
        from old_form import commit
        from test_add_source import run
        from test_id_migration import _KB
        from scripts import build as build_cli, check as check_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "shop"
            commit(repo, {"a.py": "def save_order():\n    return 1\n"})
            kb = _KB(root)
            kb.source("shop", repo)
            kb.extract()
            self.assertEqual(run(build_cli, "--kb", str(kb.dir))[0], 0)
            _, out = run(check_cli, "--kb", str(kb.dir), "--offline")
            names = [line.split()[1] for line in out.splitlines() if len(line.split()) > 1 and line.split()[1].startswith("C") and "_" in line.split()[1]]
            nums = [int(name.split("_", 1)[0].removeprefix("C")) for name in names]
            self.assertEqual(nums, sorted(nums), names)
            self.assertIn("C21_groups", names)
            self.assertIn("C22_function_names", names)
            self.assertLess(names.index("C21_groups"), names.index("C22_function_names"))

    def test_missing_symbol_in_impact_question_reports_unindexed_first(self) -> None:
        import json
        import tempfile
        from pathlib import Path
        from old_form import commit
        from test_add_source import run
        from test_id_migration import _KB
        from scripts import answer as answer_cli, build as build_cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "shop"
            commit(repo, {
                "a.py": "def save_order():\n    return 1\n",
                "guide.md": "# Guide\nchange remove breaks what check order guide note\n",
            })
            kb = _KB(root)
            kb.source("shop", repo)
            kb.extract()
            self.assertEqual(run(build_cli, "--kb", str(kb.dir))[0], 0)

            for question in ("nonexistent_fn 바꾸면 뭐 봐야 해?", "what breaks if I remove nonexistent_fn"):
                with self.subTest(question=question):
                    code, out = run(answer_cli, "--kb", str(kb.dir), question, "--format", "json")
                    self.assertEqual(code, 0, out)
                    data = json.loads(out)
                    self.assertEqual(data["result"], "nothing")
                    self.assertEqual(data["facts"], [])
                    self.assertTrue(any("색인되어 있지 않습니다" in line and "nonexistent_fn" in line for line in data["about"]), data["about"])

            code, out = run(answer_cli, "--kb", str(kb.dir), "what breaks if I remove save_order", "--format", "json")
            self.assertEqual(code, 0, out)
            indexed = json.loads(out)
            self.assertNotEqual(indexed["result"], "nothing")
            self.assertTrue(indexed["facts"])


if __name__ == "__main__":
    unittest.main()
