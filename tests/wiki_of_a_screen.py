"""A wiki with one page of code and one design of it. Both are invented."""

from __future__ import annotations

import json

from scripts import map as map_script, record
from tests.test_map_kb import run
from tests.test_screens_drawn_by_code import InAWiki


class InTheWiki(InAWiki):
    PAIR = ("fn.web/Refund.tsx::Refund", "screen.refund")

    def page(self, *titles: str) -> str:
        heads = "".join(f"<h2>{t}</h2>" for t in titles)
        return f"export function Refund() {{\n  return <div>{heads}</div>;\n}}\nexport function Page() {{ return Refund(); }}\n"

    def start(self, *shown: str) -> str:
        self.design("refund", "1:2", "환불", body="\n".join(f"- {t}" for t in shown))
        self.code(Refund=self.page("환불 신청", "돌려받을 곳"))
        self.register()
        return self.draw()

    def fillable(self) -> list[dict]:
        out = self.ok(map_script, "--kb", str(self.kb), "--gaps", "--fillable", "--reason", "screen-ambiguous")
        return json.loads(out)["gaps"]

    def answer(self, table: str, gap: dict, *more: str) -> tuple[int, str]:
        code, out, err = run(record.main, table, "--kb", str(self.kb), "--gap", gap["id"], *more)
        return code, out + err
