"""Search in a KB that holds only documents: two words that no paragraph holds together, and hits in a heading alone."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from hosted import accept_places  # noqa: E402
from kagkit.domain.alignment import all_sides  # noqa: E402
from kagkit.domain.passages import best_first, one_for_each_heading  # noqa: E402
from scripts import answer, fetch, ingest, init, query, record  # noqa: E402

NOTES = "# 작업 정리\n\n" + "\n".join(f"## {i}. 단계 {i}\n\n크롤러가 {i}번 가게를 도는 시간을 {i + 40}분에서 {i}분으로 줄였다.\n" for i in range(1, 16))
PAST = """# 지난 일

### 도서관 앱 성능 개선

2020.01 – 2020.08 · 2021

- 느린 조회의 원인을 찾아 고쳤다.

기술: AWS

---

### 병원 예약

예약 문자를 보내는 작업의 성능을 쟀다.
"""
FIRST, FIRST5, MARKED = 28, 37, 4  # of 44 with an answer; before: 25, 37, 0


class DocKbCase(unittest.TestCase):
    SOURCE: Path | None = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.kb, docs = home / "kb", home / "docs"
        docs.mkdir()
        if cls.SOURCE:
            shutil.copytree(cls.SOURCE, docs, dirs_exist_ok=True)
        else:
            (docs / "crawler.md").write_text(NOTES, encoding="utf-8")
            (docs / "past.md").write_text(PAST, encoding="utf-8")
        first = cls("runTest")
        cls.addClassCleanup(first.doCleanups)
        accept_places(first, cls.kb, docs)
        source = {"name": "docs", "kind": "doc", "location": str(docs), "main_branch": None, "settings_json": "{}"}
        for command, *args in ((init, "--pack", "packs/code-repo"), (record, "source", "--json", json.dumps(source)), (fetch,), (ingest,)):
            cls.ask(command, *args)

    def runTest(self) -> None:
        """Only there to make one instance for the class."""

    @classmethod
    def ask(cls, command, *args: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([*args, "--kb", str(cls.kb)])
        if code:
            raise AssertionError((command.__name__, args, code, out.getvalue(), err.getvalue()))
        return out.getvalue()

    def facts(self, question: str) -> list[dict]:
        return json.loads(self.ask(answer, question, "--format", "json"))["facts"]

    @staticmethod
    def texts(facts: list[dict]) -> list[str]:
        return [f["evidence"][0]["excerpt"] for f in facts]


class DocSearchTest(DocKbCase):
    def test_two_words_that_nothing_holds_together_are_weak_and_both_sides_are_shown(self) -> None:
        found = self.facts("크롤러 성능")
        self.assertEqual({(f["weak"], tuple(f["holds"]), tuple(f["lacks"])) for f in found}, {(True, ("성능",), ("크롤러",)), (True, ("크롤러",), ("성능",))})
        shown = self.ask(answer, "크롤러 성능")
        self.assertIn("성능 있음, 크롤러 없음", shown)
        self.assertIn("크롤러 있음, 성능 없음", shown)
        self.assertIn("[weak: holds 크롤러, not 성능]", self.ask(query, "크롤러 성능"))

    def test_two_words_in_one_paragraph_or_in_it_and_its_heading_are_not_weak(self) -> None:
        for question, text in (("크롤러 시간", "크롤러가"), ("도서관 조회", "- 느린 조회의 원인을 찾아 고쳤다."), ("예약 성능", "예약 문자를")):
            with self.subTest(question):
                found = self.facts(question)
                self.assertFalse(found[0]["weak"])
                self.assertTrue(self.texts(found)[0].startswith(text), self.texts(found))

    def test_the_text_goes_before_the_heading_and_a_heading_brings_one_row(self) -> None:
        found = self.facts("성능")
        self.assertEqual(self.texts(found), ["예약 문자를 보내는 작업의 성능을 쟀다.", "- 느린 조회의 원인을 찾아 고쳤다."])
        self.assertEqual([f.get("same_heading", 0) for f in found], [0, 2])
        self.assertIn("같은 제목 아래 2개 더 있음", self.ask(answer, "성능"))
        self.assertIn("like 2 more below it", self.ask(query, "성능"))
        self.assertNotIn("덜 맞아 뺀 행", self.ask(answer, "성능"))  # they are counted once, in the row


class QuestionSetTest(DocKbCase):
    """60 questions about four invented documents, written by an agent that saw only the documents (docs/design.md §7).

    The rules were chosen on half of them, so this keeps what was reached and proves nothing about other KBs.
    """

    SOURCE = ROOT / "tests" / "fixtures" / "doc_search" / "docs"

    def test_the_right_paragraphs_stay_where_they_were(self) -> None:
        first = first5 = marked = 0
        kinds: dict[str, list[bool]] = {}
        for item in json.loads((self.SOURCE.parent / "questions.json").read_text(encoding="utf-8")):
            found = self.facts(item["question"])
            texts = self.texts(found)
            at = next((i for i, text in enumerate(texts, start=1) if any(r["quote"][:60] in text for r in item["right"])), 0)
            first, first5 = first + (at == 1), first5 + (0 < at <= 5)
            marked += bool(at and found[at - 1]["weak"])
            if not item["answerable"] and len(item["question"].split()) == 2:
                kinds.setdefault(item["kind"], []).append(all(f["weak"] for f in found))
        self.assertGreaterEqual(first, FIRST)
        self.assertGreaterEqual(first5, FIRST5)
        self.assertLessEqual(marked, MARKED)
        self.assertTrue(all(kinds["split"]), "two words that no paragraph holds together")


class ChoosingTest(unittest.TestCase):
    @staticmethod
    def hit(key: str, section: str, text: str, by_title: bool, document: str = "a.md") -> dict:
        return {"chunk_id": key, "source": "docs", "text": text, "by_title": by_title,
                "locator_json": json.dumps({"doc_id": document, "section": section, "paragraph": 1})}

    def test_a_row_for_each_word_is_among_the_few(self) -> None:
        held = {"a": ["x"], "b": ["x"], "c": ["x"], "d": ["y"]}
        self.assertEqual(all_sides(list("abcd"), held, 2), ["a", "d"])
        self.assertEqual(all_sides(list("abcd"), held, 3), ["a", "b", "d"])
        self.assertEqual(all_sides(list("abcd"), {}, 2), ["a", "b"])
        self.assertEqual(all_sides(list("abcd"), held, 0), [])

    def test_what_holds_the_whole_question_is_first_even_by_its_heading(self) -> None:
        hits = [self.hit("weak", "S", "t", False), self.hit("part", "S", "t", False), self.hit("title", "S", "t", True), self.hit("body", "S", "t", False)]
        self.assertEqual([h["chunk_id"] for h in best_first(hits, {"part": 1.0, "title": 2.0, "body": 2.0})], ["body", "title", "part", "weak"])

    def test_one_row_for_each_heading_of_each_document(self) -> None:
        hits = [self.hit("date", "S", "2020.01 – 2020.08 7", True), self.hit("says", "S", "It got faster.", True), self.hit("body", "S", "x", False),
                self.hit("other", "S", "x", True, "b.md")]
        kept, others = one_for_each_heading(hits)
        self.assertEqual([h["chunk_id"] for h in kept], ["says", "body", "other"])
        self.assertEqual(others, {"says": ["date"]})


if __name__ == "__main__":
    unittest.main()
