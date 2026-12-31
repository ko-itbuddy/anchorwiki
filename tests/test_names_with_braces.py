"""An address with `{orderId}` in it is one name, and what was found of a longer name is never listed as the thing asked for."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec
from gungye_wiki.domain.names import exact_names, is_called  # noqa: E402
from scripts import add_source, answer, build, extract, fetch, ingest, init, query  # noqa: E402

ROUTES = {
    "GET /v1/api/orders": "list_orders", "POST /v1/api/orders": "add_order", "GET /v1/api/orders/{orderId}": "one_order", "GET /v1/api/orders/{orderId}/items": "items_of_order",
    "GET /shop/:shopId": "one_shop", "GET /page/[slug]": "one_page", "GET /user/<name>": "one_user", "GET /user": "all_users", "GET /carts/{}": "one_cart", "GET /{tenant}/bills": "bills_of", "GET /bills": "all_bills",
}


def run(command, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.object(sys, "argv", [command.__name__, *args]), redirect_stdout(out), redirect_stderr(out):
        try:
            code = command.main()
        except SystemExit as stop:
            code = stop.code
    return int(code or 0), out.getvalue()


class NameTest(unittest.TestCase):
    def test_dots_do_not_turn_a_route_into_a_suffix_or_hide_a_file(self) -> None:
        route, = exact_names("/api/orders.json")
        self.assertEqual(route.typed, "/api/orders.json")
        self.assertTrue(is_called("route.shop/GET /api/orders.json", "GET /api/orders.json", route.key))
        self.assertFalse(is_called("route.shop/GET /admin/api/orders.json", "GET /admin/api/orders.json", route.key))
        file, = exact_names("/src/CartList.tsx")
        self.assertEqual(file.typed, "/src/CartList.tsx")
        self.assertTrue(is_called("mod.web/src/CartList.tsx", "CartList.tsx", file.key))

    def test_what_is_read_as_the_name(self) -> None:
        for text, right in (
            ("/v1/api/orders/{orderId}는 어디서 불러?", "/v1/api/orders/{orderId}"), ("`/v1/api/orders/{orderId}`", "/v1/api/orders/{orderId}"), ("/v1/api/orders/{주문번호}를 봐", "/v1/api/orders/{주문번호}"),
            ("/v1/api/orders/:orderId는?", "/v1/api/orders/:orderId"), ("/v1/api/orders/<orderId>?", "/v1/api/orders/<orderId>"), ("/v1/api/orders/[orderId].", "/v1/api/orders/[orderId]"),
            ("/v1/api/orders/${id}", "/v1/api/orders/${id}"), ("/files/[[...path]]", "/files/[[...path]]"), ("/orders/{}", "/orders/{}"), ("/{tenant}/orders 는", "/{tenant}/orders"),
            ("/a/{b}/c/{d}/e_f는", "/a/{b}/c/{d}/e_f"), ("pages/[id].tsx", "pages/[id].tsx"), ("/v1/api/orders 는", "/v1/api/orders"), ("/v1/api/orders/ 는", "/v1/api/orders"), ("/v1/api/orders?", "/v1/api/orders"),
        ):
            with self.subTest(text):
                self.assertEqual([(n.typed, n.cut) for n in exact_names(text)], [(right, False)])

    def test_what_goes_on_behind_or_before_is_said(self) -> None:
        for text in ("/v1/api/orders/~me", "/v1/api/orders/$id 는?", "/v1/api/orders/{id:[0-9]{2}}", "/v1/api/orders{id}", "/v1/api/orders/{a}-{b}", "/v1/api/orders/{id}:cancel", "/v1/api/orders:batch", "{base}/v1/api/orders",
                     "/v1/api/orders[/{id}]", "/v1/api/orders/%7Bid%7D", "/v1/api/orders/{two words}", "/v1/api/orders/{" + "a" * 200 + "}", "<tenant>/v1/api/orders", "/v1/api/orders/*", "/order_items/~me", "/order_items:batch"):
            with self.subTest(text):
                self.assertTrue(exact_names(text)[0].cut, exact_names(text))
        for text in ("(/v1/api/orders)", "**/v1/api/orders/**", "\"/v1/api/orders\"", "a/b.py:12", "/v1/api/orders, /api/carts", "/v1/api/orders: 뭐야?", "GET:/v1/api/orders", "/v1/api/orders?a=1", "a.b</code>",
                     "getOrders<Order> 는 뭘 불러?", "$order_items 는", "rows_of[0] 는", "${order_items}", "list_orders{x}"):  # as in code: the thing itself is meant
            with self.subTest(text):
                self.assertEqual([n.typed for n in exact_names(text) if n.cut], [])

    def test_a_place_holder_is_one_whatever_it_is_called(self) -> None:
        for name in ("v1/api/orders/{orderid}", "v1/api/orders/{}", "v1/api/orders/:id", "v1/api/orders/<id>", "v1/api/orders/[id]"):
            with self.subTest(name):
                self.assertTrue(is_called("route.shop/GET /v1/api/orders/{}", "x", name))
                self.assertTrue(is_called("r.1", "/v1/api/orders/{orderId}", f"/{name}"))
                self.assertFalse(is_called("route.shop/GET /v1/api/orders", "GET /v1/api/orders", name))
                self.assertFalse(is_called("route.shop/GET /v1/api/orders/{}/items", "x", name))
                self.assertFalse(is_called("route.shop/GET /v1/api/orders/new", "x", name))
        self.assertFalse(is_called("route.shop/GET /v1/api/orders/{}", "x", "v1/api/orders"))

class AnswerTest(unittest.TestCase):
    kb: str

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.kb = str(top / "kb")
        (top / "shop").mkdir()
        (top / "shop" / "shop.py").write_text("".join(f"def {f}(a):\n    return a\n\n\n" for f in ROUTES.values()), encoding="utf-8")
        for git in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qm", "x"]):
            subprocess.run(["git", *git], cwd=top / "shop", check=True, capture_output=True)
        for command, *args in ((init, "--pack", str(ROOT / "packs/code-repo")), (add_source, "shop", str(top / "shop"), "--kind", "code"), (fetch,), (ingest,), (extract,)):
            cls.do(command, *args)
        codec, dumps = WikiCodec(), str(top / "kb" / "dumps")
        rows = codec.read(dumps)
        ids = {str(n["label"]): str(n["id"]) for n in rows.table("node") if n["type"] == "function"}
        proof = {str(e["row_key"]): e for e in rows.table("evidence")}
        for route, handler in ROUTES.items():
            key = f"route.shop/{route}"
            rows.upsert("node", dict(id=key, type="route", label=route, summary="", attrs_json=json.dumps(dict(zip(("method", "path"), route.split()))), origin="extract", confidence="heuristic"))
            rows.upsert("edge", dict(src=key, rel="routes", dst=ids[handler], origin="extract", confidence="heuristic"))
            for row in (f"node:{key}", f"edge:{key}|routes|{ids[handler]}"):
                rows.upsert("evidence", dict(proof[f"node:{ids[handler]}"], row_key=row))
        codec.write(dumps, rows)
        cls.do(build)

    @classmethod
    def do(cls, command, *args: str) -> str:
        code, said = run(command, *args, "--kb", cls.kb)
        if code:
            raise AssertionError((command.__name__, args, code, said[-800:]))
        return said

    def asked(self, question: str) -> list[str]:
        """The things whose relations are listed; the texts of both commands name the same ones."""
        said = self.do(answer, question, "--format", "json")
        listed = [r["id"].removeprefix("route.shop/") for r in json.loads(said[said.index("{"):])["relations"]]
        text = self.do(answer, question)
        first = text.split("## 1a.")[1].split("\n## ")[0] if "## 1a." in text else ""
        in_query = self.do(query, question)
        second = in_query.split("[relations]")[1].split("\n[s1]")[0] if "[relations]" in in_query else ""
        for route, handler in ROUTES.items():
            self.assertEqual((handler in first, handler in second), (route in listed,) * 2, (question, route))
        return sorted(listed)

    def test_the_address_asked_for(self) -> None:
        one, both = ["GET /v1/api/orders/{orderId}"], ["GET /v1/api/orders", "POST /v1/api/orders"]
        for question, right in (
            ("/v1/api/orders/{orderId}는 어디서 불러?", one), ("/v1/api/orders/{orderId}", one), ("GET /v1/api/orders/{orderId}", one), ("/v1/api/orders/{id}", one), ("/v1/api/orders/:orderId", one),
            ("/v1/api/orders", both), ("/v1/api/orders는 어디서 불러?", both), ("/v1/api/orders/{orderId}/items", ["GET /v1/api/orders/{orderId}/items"]),
            ("/shop/:shopId", ["GET /shop/:shopId"]), ("/page/[slug]", ["GET /page/[slug]"]), ("/user/<name>", ["GET /user/<name>"]), ("/carts/{cartId}", ["GET /carts/{}"]), ("`GET /carts/{cartId}`", ["GET /carts/{}"]), ("/{tenant}/bills", ["GET /{tenant}/bills"]),
        ):
            with self.subTest(question):
                self.assertEqual(self.asked(question), right)

    def test_a_name_as_it_stands_in_code(self) -> None:
        for question in ("list_orders<Order> 는 어디서 불러?", "$list_orders 는 어디서 불러?", "list_orders[0] 는 어디서 불러?"):
            with self.subTest(question):
                said = self.do(answer, question, "--format", "json")
                self.assertEqual([r["id"] for r in json.loads(said[said.index("{"):])["relations"]], ["fn.shop/shop.py::list_orders"])
                self.assertIn("## 1a.", self.do(answer, question))
                self.assertIn("[relations]", self.do(query, question))

    def test_a_longer_name_that_is_not_there_lists_nothing(self) -> None:
        for question in ("/v1/api/orders/{orderId}/refunds", "/v1/api/orders/~me", "/v1/api/orders/{id:[0-9]{2}}", "/v1/api/orders:batch", "/v1/api/orders/{orderId}/items/{itemId}", "{base}/v1/api/orders"):
            with self.subTest(question):
                self.assertEqual(self.asked(question), [])


if __name__ == "__main__":
    unittest.main()
