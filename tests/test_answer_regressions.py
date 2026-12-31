"""Route names, descriptions and bounded store calls in an answer."""

from __future__ import annotations

import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

from gungye_wiki.application import seed_uc
from gungye_wiki.application.open_ends_uc import _open_places
from gungye_wiki.application.snapshot_uc import snapshot_sources
from gungye_wiki.application.wiki_reads import SoFar, Wiki
from gungye_wiki.domain.answer_schema import AnswerPacket, render_answer_markdown
from gungye_wiki.domain.filters import Where
from gungye_wiki.domain.found_rows import QueryOutcome
from gungye_wiki.domain.model import Rows, SourceUnreachableError
from gungye_wiki.domain.names import exact_names, is_called, keys_of_name, keys_of_row
from tests.test_answer_length import edge, fact, said

POST = "POST /v1/orders"
NOTE = "description.shop-notes/shop-app/route-1.md::POST /v1/orders"
ROUTE = "route.shop-app/POST /v1/orders"
ADMIN = "route.shop-app/POST /admin/v1/orders"


class AnswerRegressions(unittest.TestCase):
    def ranked(self, text: str, labels: dict[str, str], rel: str = "documents") -> tuple[list[str], set[str]]:
        store, pack = MagicMock(), MagicMock()
        pack.max_rows = 200
        rows = [{"id": nid, "type": nid.partition(".")[0], "label": label, "confidence": "heuristic",
                 "summary": "주문 생성" if nid == NOTE else "주문 생성" + " 요청 사항" * 20} for nid, label in labels.items()]
        store.search_nodes.return_value = [dict(row, score=10 if row["id"] == NOTE else 1) for row in rows]
        store.search_chunks.return_value = []
        store.under_names.side_effect = lambda keys: [r for r in rows if keys_of_row(r["id"], r["label"]) & set(keys)]
        store.edges_of.return_value = [{"src": NOTE, "rel": rel, "dst": ROUTE}]
        store.concepts_in.return_value = Rows()
        store.by_id.side_effect = lambda table, ids: [r for r in rows if r["id"] in ids]
        store.term_rules.return_value = []
        store.holding.side_effect = lambda lookups: [{} for _ in lookups]
        store.holders.return_value = (0, {})
        wiki = Wiki(store, pack, {}, {}, MagicMock(), {}, (), None, {})
        outcome = QueryOutcome(True, 0, text)
        question = seed_uc.Question(text, Where(), None, None, False, True)
        with patch.object(seed_uc, "_judged", return_value=(set(labels), dict.fromkeys(labels, 1.0), {}, None)), \
                patch.object(seed_uc, "_passages", return_value=([], [])), patch.object(seed_uc, "_note_leads"):
            result = seed_uc.seed(wiki, SoFar(outcome, []), question, {}, "items")
        return [row["id"] for row in result["items"]], set(outcome.called)

    def test_path_and_method(self) -> None:
        for text in ("/v1/orders", POST):
            with self.subTest(text):
                order, called = self.ranked(text, {NOTE: POST, ROUTE: POST, ADMIN: "POST /admin/v1/orders"})
                self.assertEqual(called, {ROUTE})
                self.assertEqual(order[0], ROUTE)

    def test_dotted_routes_and_relative_files(self) -> None:
        for path in ("/api/orders.json", "/api/v1.2"):
            with self.subTest(path):
                target = "route.shop/GET " + path
                order, called = self.ranked(path, {"route.shop/GET /admin" + path: "GET /admin" + path, target: "GET " + path})
                self.assertEqual(order[0], target)
                self.assertEqual(called, {target})
        module = "mod.web/src/CartList.tsx"
        self.assertEqual(self.ranked("/src/CartList.tsx", {module: "CartList.tsx"})[1], {module})
        self.assertEqual(self.ranked("/src/CartList.tsx", {"mod.web/cart": "src/CartList.tsx"})[1], {"mod.web/cart"})

    def test_methods_and_prefixes(self) -> None:
        path = "/api/orders/{order_id}"
        labels = {"route.shop-app/" + method + path: method + path for method in ("DELETE ", "PUT ", "GET ", "GET /v1", "GET /admin")}
        for text in (path, "GET " + path, "GET /api/orders/{}"):
            with self.subTest(text):
                order, called = self.ranked(text, labels)
                self.assertEqual(set(order[:3]), set(list(labels)[:3]))
                self.assertEqual(called, set(order[:3]))
                if text.startswith("GET"):
                    self.assertEqual(order[0], "route.shop-app/GET " + path)

    def test_local_title(self) -> None:
        for path in ("/api/orders/{order_id}", "/api/orders/list", "/v1/orders", "/api/42/items", "/files/[[...path]]"):
            with self.subTest(path):
                self.assertEqual(exact_names(path)[0].key, path)
                row = "route.shop.GET:" + path.replace("{order_id}", "{}")
                self.assertTrue(is_called(row, "주문", path))
                self.assertTrue(keys_of_name(path) & keys_of_row(row, "주문"))

    def test_described_first(self) -> None:
        for rel in ("describes", "documents"):
            with self.subTest(rel):
                self.assertEqual(self.ranked("주문 생성", {NOTE: POST, ROUTE: POST}, rel)[0], [ROUTE, NOTE])

    def test_omitted(self) -> None:
        self.assertIn("0/2", said([fact(i) for i in range(21)], [edge(1), edge(2)]))
        packet = AnswerPacket("주문 생성 방법", "shop", "", "", "", (), (replace(fact(1), holds=("주문",), lacks=("생성", "방법")),), (edge(1),))
        for result, reason in (("weak", "약한 일치"), ("nothing", "맞은 행이 없어"), ("found", "질문 낱말을 충분히")):
            with self.subTest(result):
                answer = replace(packet, result=result)
                self.assertIn(f"(0/1). {reason}", render_answer_markdown(answer))
                self.assertIn("`fn.a1`", render_answer_markdown(answer, True))

    def test_all_edges_omitted_before_rendering(self) -> None:
        packet = AnswerPacket("주문", "shop", "", "", "", (), (), (), result="weak", edges_left_out=2)
        text = render_answer_markdown(packet)
        self.assertIn("관계 2건 중 0건 표시 (0/2). 약한 일치만 있어 생략함. 같은 명령에 `--all-rows`", text)
        self.assertNotIn("연결된 관계 경로 없음", text)

    def test_one_batch(self) -> None:
        store = MagicMock()
        store.matching.return_value = ["g1", "g2", "g3"]
        store.neighbours.return_value = ([{"id": i, "attrs_json": '{"kind":"db"}'} for i in store.matching.return_value], [])
        store.evidence.return_value = []
        pin = {"source": "shop", "locator_json": '{"path":"order.py","line":7}'}
        store.evidence_of.return_value = {"node:g1": [pin], "node:g2": [pin]}
        places = _open_places(store, "calls", "shop")
        store.evidence_of.assert_called_once()
        self.assertEqual(set(store.evidence_of.call_args.args[0]), {"node:g1", "node:g2", "node:g3"})
        store.evidence.assert_not_called()
        self.assertEqual(places, ["g3", "shop:order.py:7"])

    def test_prepare_once_per_branch_and_recheck_next_question(self) -> None:
        fs, codec, git = MagicMock(), MagicMock(), MagicMock()
        fs.resolve_path.return_value = "shop"
        codec.look.return_value.__enter__.return_value.find.return_value = [
            dict(name=name, location="shop", kind="code", main_branch="main") for name in ("orders", "sales")]
        git.snapshot.return_value = "tree"
        snapshot_sources(fs, codec, git, kb_dir="kb", dump_dir="rows", require_path=False)
        git.prepare.assert_called_once_with("kb", [("shop", "main")], [])
        git.snapshot.side_effect = SourceUnreachableError("away")
        with self.assertRaises(SourceUnreachableError):
            snapshot_sources(fs, codec, git, kb_dir="kb", dump_dir="rows", require_path=False)

    def test_aliases_share_a_checkout_but_never_a_failed_read(self) -> None:
        fs, codec, git = MagicMock(), MagicMock(), MagicMock()
        fs.resolve_path.return_value = "shop"
        codec.look.return_value.__enter__.return_value.find.return_value = [
            dict(name=name, location="shop", kind="code", main_branch="main") for name in ("orders", "sales")]
        git.snapshot.return_value = "tree"
        git.commits_read.return_value = {"orders": ("abcd", "today")}
        git.branches_read.return_value = {"orders": "main"}
        git.left_out.return_value = {}
        git.untracked.return_value = frozenset()
        plan = snapshot_sources(fs, codec, git, kb_dir="kb", dump_dir="rows", require_path=True)
        git.snapshot.assert_called_once()
        self.assertEqual(plan.names, {"orders", "sales"})
        self.assertEqual(plan.read, (("orders", "abcd", "today"), ("sales", "abcd", "today")))
        self.assertEqual(dict(plan.branches), {"orders": "main", "sales": "main"})
        git.snapshot.side_effect = SourceUnreachableError("offline")
        git.commits_read.return_value = {}
        git.branches_read.return_value = {}
        failed: dict[str, str] = {}
        plan = snapshot_sources(fs, codec, git, kb_dir="kb", dump_dir="rows", require_path=True, unreached=failed, nowhere="away")
        self.assertEqual(failed, {"orders": "offline", "sales": "offline"})
        self.assertEqual(plan.redirects, {"shop": "away"})
        self.assertFalse(plan.read)
