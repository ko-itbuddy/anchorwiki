"""Who "calls" a thing: what calls it, what shows it as a component, and for an address what requests it."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (ROOT, ROOT / "tests"):
    if str(place) not in sys.path:
        sys.path.insert(0, str(place))

import tests  # noqa: E402, F401 - settings of its own
from tests import sourced  # noqa: E402
from gungye_wiki.domain.names import either_or, exact_names, is_called  # noqa: E402
from gungye_wiki.domain.relation_catalogue import read_catalogue  # noqa: E402
from gungye_wiki.domain.relations import IN, OUT, asked_for, grouped, lines_of_relations  # noqa: E402
from scripts import add_source, answer, build, check, init, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import PINNED, StandIn, run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

CATALOGUE = ROOT / "packs" / "relations.toml"
LABELS = {"reads": "읽기", "writes": "쓰기", "calls": "호출", "uses_component": "컴포넌트 사용", "requests": "API 호출",
          "routes": "처리"}


def entry(rel: str, way: str, name: str, **more) -> dict:
    return {"rel": rel, "direction": way, "why": "", "item": {"id": name}, **more}


def words(labels: dict) -> dict:
    meant = read_catalogue(tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))).relations
    return {rel: meant[rel].asked for rel in labels if rel in meant}


def listed(question: str, name: str, entries: list, labels: dict = LABELS) -> list[tuple[str, str, bool, list[str]]]:
    """(relation, direction, asked for, names) of each list of the answer."""
    asked = asked_for(question, name, [name], words(labels))
    return [(g["rel"], g["direction"], g["asked"], [i["id"] for i in g["items"]]) for g in grouped(entries, asked, labels)]


class Calls(unittest.TestCase):
    def test_an_address_lists_every_request_from_every_source(self) -> None:
        entries = [entry("requests", IN, "web.load"), entry("requests", IN, "admin.load"), entry("routes", OUT, "handler")]
        self.assertEqual(listed("`/api/orders`는 어디서 불러?", "/api/orders", entries), [
            ("requests", IN, True, ["web.load", "admin.load"]), ("routes", OUT, False, ["handler"])])

    def test_a_component_is_called_by_those_that_show_it(self) -> None:
        entries = [entry("calls", OUT, "loadCart"), entry("uses_component", IN, "CartPage")]
        self.assertEqual(listed("누가 CartList를 불러?", "CartList", entries), [
            ("uses_component", IN, True, ["CartPage"]), ("calls", OUT, False, ["loadCart"])])

    def test_what_a_page_calls_shows_what_it_shows_and_not_what_it_requests_alone(self) -> None:
        entries = [entry("uses_component", OUT, "CartList"), entry("requests", OUT, "GET /api/cart")]
        self.assertEqual(listed("CartPage는 뭘 불러?", "CartPage", entries), [
            ("uses_component", OUT, True, ["CartList"]), ("requests", OUT, False, ["GET /api/cart"])])

    def test_calls_come_first_then_components_then_requests(self) -> None:
        entries = [entry("requests", IN, "r"), entry("uses_component", IN, "page"), entry("calls", IN, "helper")]
        self.assertEqual([g[0] for g in listed("who calls Card?", "Card", entries)], ["calls", "uses_component", "requests"])

    def test_nobody_is_said_only_when_no_list_has_a_row(self) -> None:
        self.assertEqual(listed("누가 pay를 불러?", "pay", [entry("calls", OUT, "log")]), [
            ("calls", IN, True, []), ("calls", OUT, False, ["log"])])

    def test_a_function_without_components_and_requests_is_answered_as_before(self) -> None:
        entries = [entry("calls", OUT, "log")]
        self.assertEqual(listed("pay 호출", "pay", entries), [("calls", IN, True, []), ("calls", OUT, True, ["log"])])

    def test_a_relation_of_ones_own_under_calls_still_answers(self) -> None:
        entries = [entry("notifies", IN, "job", under="calls")]
        self.assertEqual(listed("누가 pay를 불러?", "pay", entries, {**LABELS, "notifies": "알림"}), [
            ("notifies", IN, True, ["job"])])


class Uses(unittest.TestCase):
    def test_the_words_that_ask_who_uses_a_component(self) -> None:
        entries = [entry("uses_component", IN, "CartPage"), entry("calls", OUT, "loadCart")]
        for question in ("CartList 어디서 써?", "CartList를 사용하는 곳", "CartList를 보여 주는 화면은?", "CartList를 그리는 곳",
                         "CartList는 어디에서 사용되나", "where is CartList used?", "what renders CartList?",
                         "which pages show CartList?", "who uses CartList?"):
            with self.subTest(question):
                found = listed(question, "CartList", entries)
                self.assertEqual(found[0], ("uses_component", IN, True, ["CartPage"]))
                self.assertEqual([g for g in found if not g[3]], [])  # no "0" beside what answers

    def test_what_a_component_uses(self) -> None:
        entries = [entry("uses_component", IN, "App"), entry("uses_component", OUT, "CartList")]
        self.assertEqual(listed("CartPage가 사용하는 부품은?", "CartPage", entries)[0], ("uses_component", OUT, True, ["CartList"]))

    def test_the_names_of_the_lists(self) -> None:
        entries = [entry("uses_component", IN, "a"), entry("uses_component", OUT, "b")]
        meant = read_catalogue(tomllib.loads(CATALOGUE.read_text(encoding="utf-8"))).relations["uses_component"]
        assert meant.at_dst is not None and meant.at_src is not None
        names = {("uses_component", way): (end.ko, end.en, False) for way, end in ((IN, meant.at_dst), (OUT, meant.at_src))}
        groups = grouped(entries, {}, LABELS, names)
        items = [{**g, "items": [{"id": i["id"], "place": "", "confidence": "heuristic"} for i in g["items"]]} for g in groups]
        one = {"id": "x", "label": "X", "type": "function", "place": "", "confidence": "heuristic", "groups": items}
        said = "\n".join(lines_of_relations([one], lambda _: "-", korean=True))
        self.assertIn("이 부품을 사용하는 곳 (`uses_component`): 1개", said)
        self.assertIn("이것이 사용하는 부품 (`uses_component`): 1개", said)

    def test_a_table_is_asked_about_as_before(self) -> None:
        entries = [entry("writes", IN, "save"), entry("reads", IN, "load")]
        for question in ("orders 테이블 어디서 써?", "orders 테이블을 사용하는 곳", "show me the orders table"):
            with self.subTest(question):
                found = listed(question, "orders", entries)
                self.assertNotIn("uses_component", [g[0] for g in found])
        self.assertEqual(listed("orders 테이블 어디서 써?", "orders", entries), [
            ("writes", IN, True, ["save"]), ("reads", IN, False, ["load"])])

    def test_a_request_to_show_is_no_question_about_components(self) -> None:
        for question in ("CartList 보여 주세요", "show me CartList", "show CartList"):
            with self.subTest(question):
                self.assertNotIn("uses_component", asked_for(question, "CartList", ["CartList"], words(LABELS)))


class TheNameOfAnAddress(unittest.TestCase):
    def test_a_path_with_its_slash_is_a_name_and_no_choice_of_two_words(self) -> None:
        for question, written in (("who calls /api/cart?", "/api/cart"), ("/api/cart 누가 불러?", "/api/cart"),
                                  ("`/api/cart`는 어디서 불러?", "/api/cart"), ("/cart 누가 불러?", "/cart")):
            with self.subTest(question):
                self.assertEqual([n.typed for n in exact_names(question)], [written])
                self.assertEqual(either_or(question), [])

    def test_what_is_no_path_is_read_as_before(self) -> None:
        self.assertEqual([n.typed for n in either_or("api/cart 중 무엇?")], ["api/cart"])
        file, = exact_names("/src/CartList.tsx 누가 불러?")
        self.assertEqual(file.typed, "/src/CartList.tsx")
        self.assertEqual(file.in_text("src/CartList.tsx"), "src/CartList.tsx")
        self.assertEqual(exact_names("읽기 / 쓰기"), [])

    def test_a_path_calls_the_routes_at_that_address_of_every_method(self) -> None:
        for method in ("GET", "POST"):
            self.assertTrue(is_called(f"route.api/{method} /api/cart", f"{method} /api/cart", "/api/cart"))
        self.assertTrue(is_called("route.api/GET /orders/{id}", "GET /orders/{id}", "/orders/{orderId}"))
        for other in ("/api/cart/{}", "/v1/api/cart", "/api/carts"):
            with self.subTest(other):
                self.assertFalse(is_called(f"route.api/GET {other}", f"GET {other}", "/api/cart"))

    def test_the_path_of_a_file_is_no_address(self) -> None:
        for row_id, label in (("mod.web/src/api/cart", "src/api/cart"), ("fn.web/src/api.ts::cart", "cart"),
                              ("mod.web/app/api/cart", "app/api/cart")):
            with self.subTest(row_id):
                self.assertFalse(is_called(row_id, label, "/api/cart"))


SERVER = ("import express from 'express'\nconst app = express()\n"
          "function list(req, res) { res.json([]) }\nfunction add(req, res) { res.json({}) }\n"
          "app.get('/api/cart', list)\napp.post('/api/cart', add)\napp.get('/api/cart/:id', list)\n")
CLIENTS = {
    "web": "export function loadCart() { return fetch('/api/cart') }\n"
           "export function addToCart(item) { return fetch('/api/cart', { method: 'POST', body: item }) }\n",
    "admin": "export function watchCart() { return fetch('/api/cart') }\n",
}


@NEEDS_PARSERS
class AskedByTheAddress(unittest.TestCase):
    root: Path
    kb: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.kb = cls.root / "kb"
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(cls.root / "cache")))
        cls.enterClassContext(mock.patch.object(map_cli, "LocalServers", lambda **_: StandIn({}, {})))
        for module in (map_cli, check):
            cls.enterClassContext(mock.patch.object(module, "pinned_versions", lambda: PINNED))
        cls.cli(init.main, "--pack", str(ROOT / "packs" / "code-repo"))
        for name, files in (("api", {"src/server.ts": SERVER}), *((n, {"src/api/cart.ts": t}) for n, t in CLIENTS.items())):
            (cls.root / name).mkdir()
            git(cls.root / name, "init", "-b", "main")
            commit(cls.root / name, files)
            cls.cli(add_source.main, name, f"../{name}", "--kind", "code", "--branch", "main")
        cls.cli(map_cli.main)
        for gap in json.loads(cls.cli(map_cli.main, "--gaps", "--reason", "base-unbound", "--json")):
            client = gap["id"].partition("/")[0].removeprefix("gap.")
            row = {"id": f"bind.{client}//", "type": "binding", "label": "/", "summary": "", "origin": "agent",
                   "confidence": "heuristic",
                   "attrs_json": json.dumps({"client": client, "base": "/", "server": "api", "prefix": ""})}
            cls.cli(record.main, "node", "--json", json.dumps(row), "--gap", gap["id"], *sourced.of_gap(cls.kb, gap["id"]))
        cls.cli(map_cli.main)
        cls.cli(build.main)

    @classmethod
    def cli(cls, main, *args: str) -> str:
        done = run(main, *args, "--kb", str(cls.kb))
        assert done[0] == 0, done
        return done[1]

    def direct(self, question: str) -> str:
        """The part of the answer that lists the relations of what was asked by name."""
        said = self.cli(answer.main, question)
        return said.partition("## 1a.")[2].partition("\n## 2.")[0]

    def test_every_method_at_the_address_is_listed_with_all_its_requests(self) -> None:
        for question in ("who calls /api/cart?", "/api/cart 누가 불러?", "/api/cart는 어디서 불러?"):
            with self.subTest(question):
                listed = self.direct(question)
                for name in ("route.api/GET /api/cart`", "route.api/POST /api/cart`", "web/src/api/cart.ts::loadCart",
                             "web/src/api/cart.ts::addToCart", "admin/src/api/cart.ts::watchCart"):
                    self.assertIn(name, listed)
                self.assertNotIn("/api/cart/{", listed)

    def test_the_path_of_a_file_brings_no_route(self) -> None:
        for question in ("who calls /src/api/cart?", "/src/api 누가 불러?"):
            with self.subTest(question):
                self.assertNotIn("route.api/", self.direct(question))


if __name__ == "__main__":
    unittest.main()
