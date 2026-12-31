"""Text of an original that was written into a row or a wiki page a second time (issue 295)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain import copied_text  # noqa: E402

# Invented: a method of a skill, and two of its paragraphs.
STEPS = ("먼저 창고의 재고표를 열고 어제 날짜의 줄을 복사해 오늘 줄을 만든다. 다음으로 입고 전표를 한 장씩 넘기며 품목 번호와 수량을 옮긴다. "
         "수량이 전표와 다르면 그 줄에 붉은 표시를 하고 담당 창고지기에게 알린다. 모두 옮긴 뒤에는 합계를 두 번 더해 보고 두 값이 같을 때만 마감한다. "
         "마감한 뒤에는 표를 인쇄해 서류함의 셋째 칸에 넣고, 다음 날 아침에 당번이 서명한 것을 확인한 다음 지난달 묶음에 끼워 일 년 동안 보관한다.")
SHORT = ("상자를 쌓을 때에는 무거운 것을 아래에 두고 네 귀퉁이가 맞도록 돌려 놓으며 가장 위의 상자에는 반드시 품목 번호가 앞을 보도록 "
         "표를 붙이고 끈으로 두 번 감아 흔들리지 않는지 손으로 밀어 확인한 다음에 통로 밖의 정해진 칸으로 옮긴다.")
assert len(STEPS) > copied_text.RUN > len(SHORT) >= copied_text.WHOLE


def chunk(source: str, document: str, number: int, text: str) -> dict:
    return {"chunk_id": f"{source}.{document}.{number}", "source": source, "text": text,
            "locator_json": json.dumps({"doc_id": document, "section": "방법", "paragraph": number})}


def wiki(skill: list[str], nodes: list[dict] = [], pages: list[str] = [], reviews: list[dict] = []) -> dict:
    where = json.dumps({"doc_id": "stock/SKILL.md", "section": "방법", "paragraph": 1})
    return {
        "source": [{"name": "skills", "kind": "docs"}, {"name": "notes", "kind": "docs"}],
        "chunk": [chunk("skills", "stock/SKILL.md", n, text) for n, text in enumerate(skill, 1)]
        + [chunk("notes", "stock.md", n, text) for n, text in enumerate(pages, 1)],
        "node": nodes, "edge": [], "review": reviews, "chunk_node": [],
        "evidence": [{"row_key": f"node:{row['id']}", "source": "skills", "locator_json": where} for row in nodes],
    }


def node(summary: str, **more: str) -> dict:
    return {"id": "rule.stock", "type": "policy_rule", "label": "재고 마감", "summary": summary, "attrs_json": "{}", "origin": "agent", "confidence": "heuristic", **more}


def look(tables: dict, only: list[str] | None = None) -> copied_text.Looked:
    return copied_text.look(lambda name: tables[name], lambda name: name == "notes", lambda name: name == "notes", only)


class CopiedText(unittest.TestCase):
    def test_a_repeated_passage_is_named(self) -> None:
        looked = look(wiki([STEPS], [node("재고를 마감하는 방법", attrs_json=json.dumps({"how": f"방법:  {STEPS}"}))]))
        [copy] = looked.copies
        self.assertEqual((copy.place, copy.part, copy.letters, copy.original), ("node:rule.stock", "attrs.how", len(STEPS), "skills:stock/SKILL.md:방법"))
        self.assertIn("skills:stock/SKILL.md:방법", copy.said())
        self.assertNotIn(STEPS[:61], copy.said())

    def test_a_whole_short_passage_in_a_reason_is_named(self) -> None:
        review = {"row_key": "node:rule.stock", "reason": f"원문에 이렇게 있다. {SHORT}"}
        looked = look(wiki(["앞 문단", SHORT], [node("상자 쌓기")], reviews=[review]))
        self.assertEqual([(c.part, c.original) for c in looked.copies], [("reason", "skills:stock/SKILL.md:방법 #2")])

    def test_a_short_quote_is_no_alarm(self) -> None:
        review = {"row_key": "node:rule.stock", "reason": f"원문이 “{SHORT}” 라고 하므로 맞다."}
        for tables in (
            wiki([SHORT], [node("상자 쌓기")], reviews=[review]),
            wiki([STEPS], [node(STEPS[:200])]),  # a copied first sentence of up to 200 letters is a summary
            wiki([STEPS], [node(STEPS[:100], attrs_json=json.dumps({"how": STEPS[:copied_text.RUN]}))]),
            wiki([STEPS], [node("마감", attrs_json=json.dumps({"signature": STEPS}))]),
            wiki([STEPS], [node(STEPS, origin="extract")]),
        ):
            self.assertEqual(look(tables).copies, [])

    def test_the_method_copied_into_pages_is_named(self) -> None:
        sentences = [f"{part}." for part in STEPS.split(".") if part]
        pointer = node("재고 마감 방법은 stock 스킬에 있다")
        looked = look(wiki(sentences, [pointer], pages=["stock/SKILL.md 의 방법을 적어 둔다.", *sentences]))
        self.assertEqual([(c.place, c.part) for c in looked.copies], [("notes:stock.md", "")])
        self.assertGreater(looked.copies[0].letters, copied_text.RUN)

    def test_a_page_that_names_no_source_is_compared_with_none(self) -> None:
        self.assertEqual(look(wiki([STEPS], pages=[STEPS])).copies, [])

    def test_what_could_not_be_compared_is_counted(self) -> None:
        tables = wiki([STEPS, ""], [node("마감", attrs_json=json.dumps({"how": STEPS}))])
        tables["evidence"].append({"row_key": "node:rule.stock", "source": "tickets", "locator_json": "{}"})
        said = " ".join(look(tables).not_compared())
        self.assertIn("1 passages have no text", said)
        self.assertIn("tickets", said)

    def test_only_the_named_rows_are_looked_at(self) -> None:
        tables = wiki([STEPS], [node("마감", attrs_json=json.dumps({"how": STEPS}))])
        self.assertEqual(look(tables, only=["node:rule.other"]).copies, [])
        self.assertEqual(len(look(tables, only=["node:rule.stock"]).copies), 1)


class SaidByTheCommands(unittest.TestCase):
    """check.py and record.py with rows in memory."""

    def setUp(self) -> None:
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.domain.model import Rows

        tables = wiki([STEPS], [node("마감", attrs_json=json.dumps({"how": STEPS}))])
        tables.pop("chunk_node")
        tables.pop("review")
        tables.pop("edge")
        tables["source"] = [{"name": "skills", "kind": "docs", "location": "nowhere", "main_branch": "main", "settings_json": "{}"}]
        tables["chunk"] = [dict(c, parent_id=None, anchor_json="{}") for c in tables["chunk"]]
        tables["evidence"] = [dict(e, seq=1, kind="docs", anchor_json="{}") for e in tables["evidence"]]
        self.rows = Rows(tables)
        self.ctx = SimpleNamespace(fs=LocalFS(ROOT), pack=SimpleNamespace(evidence_kinds={}), kb_dir=ROOT / "tests")

    def test_check_warns(self) -> None:
        import contextlib
        import io

        from scripts.check import _print_copies

        with contextlib.redirect_stdout(said := io.StringIO()):
            _print_copies(self.ctx, self.rows)
        self.assertTrue(said.getvalue().startswith("WARN copied text: node:rule.stock (attrs.how): 원문"), said.getvalue())

    def test_record_warns_and_names_the_place(self) -> None:
        from scripts.record import _copied

        [said] = _copied(self.ctx, self.rows, "node", node("마감"))
        self.assertIn("cite skills:stock/SKILL.md:방법", said)


class SummariesAreCut(unittest.TestCase):
    def test_a_law_article(self) -> None:
        from gungye_wiki.application.law_rows import _draw_article

        rows: list[dict] = []
        drawing = SimpleNamespace(node=lambda row, cited: rows.append(row), link=lambda *a: None, edge=lambda *a: None)
        article = SimpleNamespace(locator={"article": "1", "effective_from": "2026-01-01"}, text=f"제1조\n{STEPS * 2}", chunk_id="c")
        _draw_article(drawing, "stock", article, None, None)
        self.assertEqual(len(rows[0]["summary"]), copied_text.SUMMARY)
        self.assertTrue(rows[0]["summary"].endswith("(effective_from 2026-01-01)"))

    def test_a_unit_of_a_design(self) -> None:
        from gungye_wiki.application.design_rows import draw_units
        from gungye_wiki.domain.model import Rows

        rows: list[dict] = []
        drawing = SimpleNamespace(
            rows=Rows(), files=0, text_of=lambda *a: f"# 화면\nunit_id: u1\n\n{STEPS * 2}\n",
            has_text=lambda *a: True, node=lambda row, cited: rows.append(row), link=lambda *a: None, edge=lambda *a: None)
        pack = SimpleNamespace(node_types={"screen": SimpleNamespace(fields={})}, rels={})
        src = SimpleNamespace(name="design", kind="design")
        units = SimpleNamespace(new_id=lambda *a: "screen.u1", shown={}, said=[])
        adapter = SimpleNamespace(anchor=lambda *a: None)
        draw_units(drawing, pack, src, SimpleNamespace(list_files=lambda s: ["u1.unit.md"]), adapter, units)
        self.assertEqual(len(rows[0]["summary"]), copied_text.SUMMARY)


if __name__ == "__main__":
    unittest.main()
