"""A list says what an untied connection or address may still hold: a count of 0 is never left to stand alone."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
import test_map_kb  # noqa: E402
from tests import sourced  # noqa: E402
from scripts import answer, build, extract, fetch, query  # noqa: E402
from test_tables_after_add_source import CANCEL, ORDER_CODE, KbCase, ddl_settings  # noqa: E402
from test_table_access import needs_parsers  # noqa: E402

TIE = "uv run scripts/map.py --kb <dir> --gaps --fillable --reason base-unbound"
TABLE_KO, TABLE_EN = "이 테이블의 스키마가 후보입니다", "have this table's schema as a candidate"
ROUTE_KO, ROUTE_EN = "이 주소가 후보입니다", "have this route as a candidate"
ELSEWHERE = "CREATE TABLE shop.orders (id INT PRIMARY KEY);\nCREATE TABLE crm.users (id INT PRIMARY KEY, state VARCHAR(20));\n"
USERS_CODE = {"src/users.ts": ORDER_CODE["src/orders.ts"].replace("orders", "users")}


@needs_parsers
class TestUntiedDatabase(KbCase):
    def built(self, sql: str, code: dict[str, str]) -> None:
        self.repo("api", {"db/schema.sql": sql, **code})
        self.add("api", "--settings", ddl_settings())
        from scripts import ddl

        for command in (fetch.main, ddl.main, build.main):
            self.ok(command, "--kb", str(self.kb))

    def asked(self, command, question: str) -> str:  # noqa: ANN001
        return self.ok(command, question, "--kb", str(self.kb))

    def tie(self) -> None:
        from scripts import ddl

        import json

        from scripts import map as map_cli
        from scripts import record

        gap = json.loads(self.ok(map_cli.main, "--kb", str(self.kb), "--gaps", "--fillable"))["gaps"][0]
        row = gap["fill"]["row"]
        row["attrs_json"] = json.dumps({**json.loads(row["attrs_json"]), **gap["places"][0]})
        self.ok(record.main, "node", "--kb", str(self.kb), "--gap", gap["id"], "--json", json.dumps(row), *sourced.of_gap(self.kb, gap["id"]))
        for command in (ddl.main, build.main):
            self.ok(command, "--kb", str(self.kb))

    def test_zero_places_come_with_the_open_gap(self) -> None:
        self.built("CREATE TABLE orders (id INT PRIMARY KEY, state VARCHAR(20));\n", ORDER_CODE)
        for command, zero, said, many in (
            (answer.main, "이 테이블의 행을 고치는 코드 (`updates`): 0개", TABLE_KO, "연결이 1개"),
            (query.main, "updated by (updates): 0", TABLE_EN, "1 open gap(s)"),
        ):
            with self.subTest(said):
                out = self.asked(command, "orders 테이블 누가 고쳐?")
                self.assertIn(zero, out)
                for part in (said, many, TIE, "api:src/orders.ts"):
                    self.assertIn(part, out)

    def test_what_a_function_changes_is_not_zero_while_something_in_it_is_open(self) -> None:
        dynamic = '  await pool.execute(`UPDATE ${tableOf(id)} SET a = 1`);\n}\n'
        code = {"src/orders.ts": ORDER_CODE["src/orders.ts"].replace("\n}\n", "\n" + dynamic)}
        self.built("CREATE TABLE orders (id INT PRIMARY KEY, state VARCHAR(20));\n", code)
        out = self.asked(answer.main, "cancelOrder 함수는 뭘 고쳐?")
        for part in ("이 코드가 행을 고치는 테이블 (`updates`): 0개", "정하지 못한 곳이 1곳",
                     "이 코드가 있는 소스에 스키마에 묶지 않은 데이터베이스 연결이 1개 있습니다", TIE):
            self.assertIn(part, out)

    def test_the_note_goes_once_the_connection_is_tied(self) -> None:
        self.built("CREATE TABLE orders (id INT PRIMARY KEY, state VARCHAR(20));\n", ORDER_CODE)
        self.tie()
        out = self.asked(answer.main, "orders 테이블 누가 고쳐?")
        self.assertIn(CANCEL, out)
        self.assertNotIn(TABLE_KO, out)

    def test_a_connection_of_another_schema_says_nothing(self) -> None:
        self.built(ELSEWHERE, USERS_CODE)
        out = self.asked(answer.main, "orders 테이블 누가 고쳐?")
        self.assertIn("이 테이블의 행을 고치는 코드 (`updates`): 0개", out)
        self.assertNotIn(TABLE_KO, out)
        self.assertIn(TABLE_KO, self.asked(answer.main, "users 테이블 누가 고쳐?"))


@test_map_kb.NEEDS_PARSERS
class TestUntiedAddress(test_map_kb.KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.allow(test_map_kb.FALLBACK)
        self.map()
        for command in (fetch.main, build.main):
            done = test_map_kb.run(command, "--kb", str(self.kb))
            self.assertEqual(done[0], 0, done)

    def asked(self, command, question: str) -> str:  # noqa: ANN001
        done = test_map_kb.run(command, question, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        return done[1]

    def test_a_route_that_nobody_calls_names_what_is_open(self) -> None:
        for command, said, open_said in ((answer.main, ROUTE_KO, "정하지 못한 곳이"), (query.main, ROUTE_EN, "could not be decided")):
            with self.subTest(said):
                out = self.asked(command, "GET /v1/orders 는 누가 불러?")
                for part in (said, open_said, TIE):
                    self.assertIn(part, out)


if __name__ == "__main__":
    unittest.main()
