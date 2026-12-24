"""A row that is called just what the question names comes first, however many others share its words."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import random
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.domain.model import DUMP_FORMATS
from kagkit.domain.names import is_called, keys_of_name, keys_of_row
from scripts import answer, build, init, query, review
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
TABLE, NAME = "tbl.db/shop.order_daily_info", "order_daily_info"
WRITERS = [f"fn.code/zz/jobs.py::{w}" for w in "close_day open_day fix_totals import_sales recount purge_old copy_forward apply_late mark_sent".split()]
QUESTIONS = [NAME, f"{NAME} 테이블에 누가 써?", f"누가 {NAME} 테이블에 써?", f"{NAME} 에 쓰는 함수", f"{NAME}에 쓰는 함수", f"{NAME}에서 읽는 함수", f"{NAME}을 쓰는 곳",
             "ORDER_DAILY_INFO 테이블에 누가 써?", "shop.order_daily_info 에 쓰는 함수", "Order_Daily_Info은 누가 써?",
             f"who writes {NAME}", f"which functions write to the table {NAME}?"]


class IsCalledTest(unittest.TestCase):
    def test_the_whole_label_or_the_last_part_of_the_id(self) -> None:
        for name, right in ((NAME, True), ("shop.order_daily_info", True), (TABLE, True), ("daily_info", False), ("order_daily", False), ("x.order_daily_info", False)):
            with self.subTest(name):
                self.assertEqual(is_called(TABLE, "Order_Daily_Info" if name == NAME else "", name), right)


class CalledByNameTest(unittest.TestCase):
    """More rows share the three words of the table than a search takes, and all of them are shorter."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(top / "c"), KAG_CACHE_DIR=str(top / "k")))
        cls.kb = str(top / "kb")
        shutil.copytree(ROOT / "packs/code-repo", top / "pack")
        settings = (top / "pack" / "pack.toml").read_text(encoding="utf-8")
        assert "max_rows = 200" in settings
        (top / "pack" / "pack.toml").write_text(settings.replace("max_rows = 200", "max_rows = 24"), encoding="utf-8")
        cls.do(init, "--pack", str(top / "pack"))
        codec, dumps = SqlDumpCodec(list(DUMP_FORMATS)[-1]), str(top / "kb" / "dumps")
        rows = codec.read(dumps)

        def node(key: str, kind: str, label: str, summary: str, **attrs: str) -> None:
            rows.upsert("node", dict(id=key, type=kind, label=label, summary=summary, attrs_json=json.dumps(attrs), origin="extract", confidence="heuristic"))

        def writes(function: str, table: str) -> None:
            rows.upsert("edge", dict(src=function, rel="writes", dst=table, origin="extract", confidence="heuristic"))

        node(TABLE, "table", NAME, " ".join(["table", *(f"col_{n}" for n in range(60))]), database="db", schema="shop")
        node("tbl.db/shop.parcel_log", "table", "parcel_log", "여러 서비스가 쓰는 테이블", database="db", schema="shop")
        rows.upsert("source", {"name": "code", "kind": "code", "location": "code", "main_branch": "main", "settings_json": "{}"})
        for key in WRITERS:
            node(key, "function", key.split("::")[1], "", path="zz/jobs.py", symbol=key.split("::")[1])
            writes(key, TABLE)
        for n in range(40):
            label = f"OrderDailyInfo{['Repository', 'Mapper', 'Service', 'Client'][n % 4]}{n}.find"
            node(f"fn.code/aa/{n}.py::{label}", "function", label, "테이블에 써 넣는 order daily info", path=f"aa/{n}.py", symbol=label)
            writes(f"fn.code/aa/{n}.py::{label}", "tbl.db/shop.parcel_log")
        for n in range(13):
            node(f"tbl.db/{'abcdefghijklm'[n]}.stock_level_day", "table", "stock_level_day", "table", database="db", schema="abcdefghijklm"[n])
        node("tbl.db/shop.weigh", "table", "weigh", " ".join(["table", *(f"col_{n}" for n in range(60))]), database="db", schema="shop")
        for n in range(30):
            node(f"fn.code/ww/{n}.py::pack_{n}", "function", f"pack_{n}", "parcels weigh too much for the lift", path=f"ww/{n}.py", symbol=f"pack_{n}")
        node("tbl.db/shop.busy_hour_sum", "table", "busy_hour_sum", "table", database="db", schema="shop")
        for n in range(30):
            node(f"fn.code/bb/{n}.py::hour_{n}", "function", f"hour_{n}", "", path=f"bb/{n}.py", symbol=f"hour_{n}")
            writes(f"fn.code/bb/{n}.py::hour_{n}", "tbl.db/shop.busy_hour_sum")
        node("tbl.db/shop.old_tax_rate", "table", "old_tax_rate", "table", database="db", schema="shop")
        for place in ("shop", "till"):  # an everyday word as the name, and labels that say more than the name
            node(f"tbl.{place}/order", "table", f"order ({place})", "table", database=place, schema="")
            node(f"fn.code/oo/{place}.py::keep_{place}", "function", f"keep_{place}", "", path=f"oo/{place}.py", symbol=f"keep_{place}")
            writes(f"fn.code/oo/{place}.py::keep_{place}", f"tbl.{place}/order")
        codec.write(dumps, rows)
        cls.do(build)
        cls.do(review, "add", "--row-key", "node:tbl.db/shop.old_tax_rate", "--verdict", "refuted", "--reason", "gone")

    @classmethod
    def do(cls, command, *args: str) -> str:
        code, out = run(command, *args, "--kb", cls.kb)[:2]
        if code:
            raise AssertionError((command.__name__, args, code, out))
        return out

    def test_answer_has_the_row_first_and_all_that_write_it(self) -> None:
        for question in QUESTIONS:
            with self.subTest(question):
                out = self.do(answer, question, "--format", "json")
                packet = json.loads(out[out.index("{"):])
                self.assertIn(TABLE, str(packet["facts"][0]))
                self.assertEqual({e["src"] for e in packet["edges"] if e["dst"] == TABLE}, set(WRITERS))

    def test_query_has_the_row_first(self) -> None:
        for question in QUESTIONS:
            with self.subTest(question):
                rows = [line for line in self.do(query, question).splitlines() if line.startswith("  - ")]
                self.assertIn(TABLE, rows[0])

    def packet(self, *args: str) -> dict:
        out = self.do(answer, *args, "--format", "json")
        return json.loads(out[out.index("{"):])

    def test_no_filter_and_no_review_is_passed_by(self) -> None:
        for more in (("--type", "function"), ("--source", "code"), ("--updated-until", "2020-01-01")):
            with self.subTest(more):
                self.assertNotIn(TABLE, [f["id"] for f in self.packet(NAME, *more)["facts"]])
        self.assertNotIn("tbl.db/shop.old_tax_rate", [f["id"] for f in self.packet("old_tax_rate 테이블에 누가 써?")["facts"]])

    def test_many_of_one_name_stand_in_front_and_the_rest_is_a_number(self) -> None:
        packet = self.packet("stock_level_day 테이블에 누가 써?")
        self.assertEqual({f["label"] for f in packet["facts"][:10]}, {"stock_level_day"})
        said = self.do(query, "stock_level_day 테이블에 누가 써?")
        self.assertIn("left out: 3 more row(s) of the very name asked for; --limit shows more", said)
        self.assertIn("똑같은 행이 더 있음: 3건", self.do(answer, "stock_level_day 테이블에 누가 써?"))

    def test_an_everyday_word_leads_only_when_it_is_the_whole_question(self) -> None:
        ids = [f["id"] for f in self.packet("weigh")["facts"]]
        self.assertEqual(ids[0], "tbl.db/shop.weigh")
        ids = [f["id"] for f in self.packet("why do parcels weigh too much for the lift?")["facts"]]
        self.assertTrue(ids[0].startswith("fn.code/ww/"), ids[:3])

    def test_a_table_called_by_an_everyday_word_is_known_whatever_its_label_adds(self) -> None:
        for question, meant in (("order 테이블에 누가 써?", True), ("order 테이블", True), ("order", True), ("what do they pack in order to lift parcels?", False)):
            with self.subTest(question):
                said = self.do(query, question)
                self.assertEqual({place for place in ("shop", "till") if f"tbl.{place}/order (table): 1 relation(s)" in said and f"` fn.code/oo/{place}.py::keep_{place} |" in said}, {"shop", "till"} if meant else set(), said)

    def test_the_edges_keep_their_limit_and_the_list_of_relations_has_all(self) -> None:
        packet = self.packet("busy_hour_sum")
        self.assertEqual((len(packet["edges"]), packet["edges_left_out"]), (24, 6))
        for command in (answer, query):  # a table asked about by its name alone: the table of its CRUD
            said = self.do(command, "busy_hour_sum")
            self.assertEqual(sum(line.startswith("    | ") and "::" in line for line in said.splitlines()), 30)

    def test_a_name_that_no_row_has_changes_nothing(self) -> None:
        out = self.do(answer, "parcel_daily_info 테이블에 누가 써?", "--format", "json")
        self.assertNotIn(TABLE, str(json.loads(out[out.index("{"):])["facts"][:1]))


class TestKeys(unittest.TestCase):
    def test_whoever_is_called_so_stands_under_a_key_of_the_name(self) -> None:
        rnd = random.Random(4)
        pieces = ["orders", "Order", "주문", "{id}", "{}", ":no", "<n>", "a_b", "GET", "x-y"]
        hits = 0
        for _ in range(400):
            row = rnd.choice(["route.", "fn.", ""]) + "".join(rnd.choice(pieces) + rnd.choice("././:#/") for _ in range(rnd.randint(1, 4))) + rnd.choice(pieces)
            label = rnd.choice([row, rnd.choice(pieces), "/" + rnd.choice(pieces)])
            name = (row[rnd.randrange(len(row)):] if rnd.random() < 0.7 else rnd.choice([label, row, *pieces])).lower().replace("{id}", rnd.choice(["{id}", "{other}", "{}"]))
            if is_called(row, label, name):
                hits += 1
                self.assertTrue(keys_of_name(name) & keys_of_row(row, label), (row, label, name))
        self.assertGreater(hits, 40)


if __name__ == "__main__":
    unittest.main()
