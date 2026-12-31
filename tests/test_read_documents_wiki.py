"""Documents read into items in a whole wiki: committed, read, changed, renamed. No model runs."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import tests
from gungye_wiki.domain.document_items import documents_in, in_parts
from gungye_wiki.domain.reading_parts import CHARACTERS
from gungye_wiki.domain.row_hash import compute_row_sha256
from scripts import check, extract, fetch, ingest, read_documents, record
from tests.test_documents import GUIDE, Wiki
from tests.test_map_kb import run


class Reading(Wiki):
    """A wiki of six invented documents, stored without the checks of an update."""

    def setUp(self) -> None:
        super().setUp()
        self.read_in()

    def read_in(self) -> None:
        for step in (fetch, ingest, extract):
            code, out, err = run(step.main, "--kb", self.kb)
            self.assertEqual(code, 0, out + err)

    def ask(self, *args: str, code: int = 0) -> str:
        ended, out, err = run(read_documents.main, *args, "--kb", self.kb)
        self.assertEqual(ended, code, out + err)
        return out + err

    def answer(self, *lines: object, code: int = 0) -> str:
        file = self.top / "answers.jsonl"
        file.write_text("\n".join(line if isinstance(line, str) else json.dumps(line, ensure_ascii=False) for line in lines), encoding="utf-8")
        return self.ask("--answers", str(file), code=code)

    def codes(self, text: str) -> tuple[dict[str, str], dict[str, str]]:
        """(passage -> its code, document -> the code of its end), as a reader finds them in a part."""
        passages, ends, document, lines = {}, {}, "", text.splitlines()
        for line, after in zip(lines, [*lines[1:], ""]):
            if line.startswith("document docs:"):
                document = line.removeprefix("document docs:")
            elif line.startswith("end of document: "):
                ends[document] = line.removeprefix("end of document: ")
            elif len(line) == 10 and after.startswith("| "):
                passages[after[2:]] = line
        return passages, ends

    def item(self, at: str, name: str = "no-food", **more: object) -> dict:
        return {"type": "policy_rule", "name": name, "label": "식품", "says": "먹는 것은 돌려받지 않는다", "at": [at], "attrs": {}, **more}

    def nodes(self) -> dict[str, dict]:
        return {n["id"]: n for n in self.state().rows.table("node") if n["type"] != "document"}

    def test_an_item_read_from_a_document_is_taken_and_counted_as_not_linked(self) -> None:
        file = Path(next(line for line in self.ask("--next").splitlines() if line.endswith("part-1.txt")).strip())
        passages, ends = self.codes(file.read_text(encoding="utf-8"))
        with mock.patch.object(record, "_not_linked", tests.REFUSAL):
            self.answer(self.item(passages["식품은 받지 않는다."]), {"read": list(ends.values())})
        self.assertIn("policy_rule.no-food", self.nodes())
        said = run(check.main, "--kb", self.kb)[1]
        self.assertIn("1 of 1 items written by hand are not linked", said)
        self.assertIn("read_documents.py counted too", said)

    def test_every_document_is_read_once_also_one_without_any_item(self) -> None:
        self.assertIn("6 document(s)", self.ask())
        out = self.ask("--next")
        self.assertIn("documents=6 parts=1 left after them=0", out)
        file = Path(next(line for line in out.splitlines() if line.endswith("part-1.txt")).strip())
        passages, ends = self.codes(file.read_text(encoding="utf-8"))
        food = passages["식품은 받지 않는다."]
        rows = self.state().rows
        before = {e["row_key"]: compute_row_sha256("node", rows.get("node", (e["row_key"][5:],)), [e]) for e in rows.table("evidence") if e["row_key"].startswith("node:document.")}

        said = self.answer(
            {"from": "seven-days", "rel": "decides", "to": "no-food", "at": [food]}, self.item(food),
            {"type": "decision", "name": "seven-days", "label": "기한", "says": "반품 기한은 7일이다", "at": [food],
             "attrs": {"state": "valid", "decided_on": "2026-01-02", "decided_by": "운영 책임자"}},
            self.item(food, "wrong-type", type="document"), self.item("0123456789", "no-such-place"), "no json",
            self.item(food, "half-a-decision", type="decision", attrs={"state": "valid"}), {"read": list(ends.values())})

        self.assertIn("read=6 items=2 relations=1 there already=0 nothing found=5 refused=4 waiting=0", said)
        self.assertEqual([line.split(":")[0] for line in said.splitlines() if line.startswith("refused")], [f"refused line {n}" for n in (4, 5, 6, 7)])
        self.assertIn("no document waits", self.ask("--next"))
        rows = self.state().rows
        rule = rows.get("node", ("policy_rule.no-food",))
        self.assertEqual((rule["origin"], rule["confidence"], json.loads(rule["attrs_json"])),
                         ("agent", "heuristic", {"doc_id": "guide.md", "section": "반품 안내 > 예외"}))
        cited = next(e for e in rows.table("evidence") if e["row_key"] == "node:policy_rule.no-food")
        self.assertEqual(json.loads(cited["locator_json"])["section"], "반품 안내 > 예외")
        after = {key: compute_row_sha256("node", rows.get("node", (key[5:],)), [e for e in rows.table("evidence") if e["row_key"] == key]) for key in before}
        self.assertEqual(after, before)  # a review of the row of a document holds on

    def test_only_a_changed_document_comes_again_with_what_was_written_from_it(self) -> None:
        passages, ends = self.codes(self.ask("--next", "--show"))
        self.answer(self.item(passages["식품은 받지 않는다."]), {"read": list(ends.values())})
        self.write("prices.csv", "no document of the wiki\n")
        self.commit()
        self.read_in()
        self.assertIn("no document waits", self.ask())
        self.write("guide.md", GUIDE.replace("식품은 받지 않는다.", "식품과 화장품은 받지 않는다."))
        self.commit()
        self.read_in()

        text = self.ask("--next", "--show")
        passages, ends = self.codes(text)
        self.assertEqual(list(ends), ["guide.md"])
        self.assertIn("written before, its passage has changed: when it still holds, write it again under this name: policy_rule.no-food", text)
        said = self.answer(self.item(passages["식품과 화장품은 받지 않는다."], says="먹는 것과 바르는 것은 돌려받지 않는다"), {"read": list(ends.values())})
        self.assertIn("read=1 items=1", said)
        cited = [json.loads(e["anchor_json"])["sha256"] for e in self.state().rows.table("evidence") if e["row_key"] == "node:policy_rule.no-food"]
        self.assertEqual(len(cited), 1)
        self.assertEqual(self.nodes()["policy_rule.no-food"]["summary"], "먹는 것과 바르는 것은 돌려받지 않는다")

    def test_a_name_from_elsewhere_and_what_stands_already_are_left_alone(self) -> None:
        self.rule("guide.md", "반품 안내 > 예외")
        passages, ends = self.codes(self.ask("--next", "--show"))
        before = self.nodes()["policy_rule.food"]
        said = self.answer(self.item(passages["식품은 받지 않는다."], "food"), self.item(passages["기본은 3,000원이다."], "food", says="배송에는 삼천 원이 든다"))
        self.assertIn("items=1 relations=0 there already=1", said)
        self.assertEqual(self.nodes()["policy_rule.food"], before)
        self.assertEqual(len([i for i in self.nodes() if i.startswith("policy_rule.food-")]), 1)
        self.assertIn("6 document(s)", self.ask())  # no code of an end came back

    def test_a_long_document_is_read_when_all_its_pieces_came_back(self) -> None:
        long = [f"{n}번 규칙은 " + "가나다라 " * 1000 for n in range(8)]
        self.write("long.md", "# 긴 글\n\n" + "\n\n".join(long) + "\n")
        self.commit()
        self.read_in()
        with_long = documents_in(self.state().rows, self.pack())
        parts = in_parts(with_long, 1)
        self.assertEqual({p.document.path for part in parts for p in part}, {"guide.md"})
        text = self.ask("--document", "docs:long.md", "--show")
        ends = [line.partition(": ")[2] for line in text.splitlines() if line.startswith("end of document: ")]
        self.assertGreater(len(ends), 1)
        self.assertLess(max(map(len, text.split("end of part"))), CHARACTERS + 3000)
        self.assertIn(f"{len(ends) - 1} of {len(ends)} pieces came back", self.answer({"read": ends[1:]}, code=1))
        self.assertIn("read=1", self.answer({"read": ends}))
        passages, _ = self.codes(text)
        copied = self.item(next(iter(passages.values())), "copied", says=("가나다라 " * 20).strip())
        self.assertIn("word for word", self.answer(copied, code=1))

    def pack(self):
        from scripts._wiring import load_kb_context
        return load_kb_context(self.kb, sources="skip").pack


class Updated(Wiki):
    def test_update_says_what_waits_and_a_renamed_document_stays_read(self) -> None:
        self.assertIn("to read: 6 document(s)", self.update())
        out = run(read_documents.main, "--next", "--show", "--kb", self.kb)[1]
        file = self.top / "answers.jsonl"
        file.write_text(json.dumps({"read": [line.partition(": ")[2] for line in out.splitlines() if line.startswith("end of document: ")]}), encoding="utf-8")
        self.assertEqual(run(read_documents.main, "--answers", str(file), "--kb", self.kb)[0], 0)
        self.git("mv", "docs/guide.md", "docs/returns.md")
        self.commit()
        said = self.update()
        self.assertIn("1 renamed", said)
        self.assertNotIn("to read:", said)


del Wiki  # its tests run in their own file

if __name__ == "__main__":
    unittest.main()
