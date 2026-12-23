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
FIRST, FIRST5, MARKED, PLAIN = 28, 37, 8, 80  # of 44 with an answer; the wrong rows without a mark were 177 before
CV = """# 홍길동

## 기술 스택

- 백엔드: Java, MySQL

- 일 통계와 주간 통계 도구

## 조사 범위

제목과 상태, 날짜만 봤다. 무슨 문서인지는 일을 맡은 사람에게 물었다.

## 경력

### 나무소프트 · 플랫폼 팀 · 2020.01 – 2022.03

예약 서버를 새로 만들었다.

정산 화면의 오류를 고쳤다.

### 바다시스템 · 2022.04 – 현재

일 단위 배치를 운영한다.

## 이전 프로젝트

### 예약 서버 — 나무소프트

Java 로 예약 API 를 개발했다.

### 정산 화면 — 나무소프트

정산 화면의 조회 속도를 높였다.
"""


class DocKbCase(unittest.TestCase):
    SOURCE: Path | None = None
    TEXTS = {"crawler.md": NOTES, "past.md": PAST}

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        home = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.kb, docs = home / "kb", home / "docs"
        docs.mkdir()
        if cls.SOURCE:
            shutil.copytree(cls.SOURCE, docs, dirs_exist_ok=True)
        else:
            for name, text in cls.TEXTS.items():
                (docs / name).write_text(text, encoding="utf-8")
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


class SentenceTest(DocKbCase):
    """Whole sentences: the words that only carry a question must not take the place of the name in it."""

    TEXTS = {"cv.md": CV}

    def test_the_rows_of_the_name_answer_and_the_others_do_not(self) -> None:
        for question in ("나무소프트에서 무슨 일을 했어?", "나무소프트에서 뭐 했어", "나무소프트 관련해서 알려 줘", "what did I do at 나무소프트?"):
            with self.subTest(question):
                found = self.facts(question)
                self.assertEqual([f["weak"] for f in found], [False] * 3)
                self.assertNotIn("제목과 상태", " ".join(self.texts(found)))

    def test_a_name_that_the_kb_does_not_know_gets_no_row_without_a_mark(self) -> None:
        for question in ("구름소프트에서 무슨 일을 했어?", "없는회사에서 무슨 일을 했어?", "있는그대로에서 무슨 일을 했어?", "알려줌컴퍼니에서 무슨 일을 했어?", "할 일 목록"):
            with self.subTest(question):
                found = self.facts(question)
                self.assertTrue(found and all(f["weak"] for f in found), found)
        self.assertFalse(self.facts("일")[0]["weak"])  # the word is all there is

    def test_a_name_that_is_nowhere_is_said_once_above_the_rows(self) -> None:
        question = "가나다상사 예약 서버는 며칠이야?"
        text, table, packet = self.ask(query, question), self.ask(answer, question), json.loads(self.ask(answer, question, "--format", "json"))
        self.assertEqual(packet["missing"], ["가나다상사"])
        self.assertEqual(text.count("not in this knowledge base: 가나다상사"), 1)
        self.assertLess(text.index("not in this knowledge base"), text.index("[s1]"))
        self.assertEqual(table.count("이 지식 베이스에 없는 낱말: 가나다상사"), 1)
        self.assertLess(table.index("없는 낱말"), table.index("| 신뢰도 |"))
        self.assertEqual([f["evidence"] for f in packet["facts"]], [f["evidence"] for f in self.facts("예약 서버는 며칠이야?")])
        for name in ("없는회사", "있는그대로", "알려줌컴퍼니", "하나투어"):
            with self.subTest(name):
                self.assertEqual(json.loads(self.ask(answer, f"{name}에서 무슨 일을 했어?", "--format", "json"))["missing"], [name])
        for known in ("나무소프트에서는 무슨 일을 했어?", "바다시스템들 배치", "what did I do at 나무소프트?", "Java API 개발"):
            with self.subTest(known):
                self.assertEqual(json.loads(self.ask(answer, known, "--format", "json"))["missing"], [])
        self.assertEqual(json.loads(self.ask(answer, "What did we do with Kubernetes and MySQL?", "--format", "json"))["missing"], ["Kubernetes"])

    def test_a_small_part_of_a_longer_question_is_weak_and_each_row_says_what_it_holds(self) -> None:
        found = self.facts("예약 서버 조회 속도 배치")
        held = {text: (f["weak"], f["holds"]) for text, f in zip(self.texts(found), found, strict=True)}
        self.assertEqual(held["일 단위 배치를 운영한다."], (True, ["배치"]))
        self.assertEqual(held["정산 화면의 조회 속도를 높였다."][1], ["조회", "속도"])
        self.assertIn("[weak: holds only 배치]", self.ask(query, "예약 서버 조회 속도 배치"))
        self.assertIn("**[weak: 질문의 일부만 맞음. 배치 있음]**", self.ask(answer, "예약 서버 조회 속도 배치"))

    def test_a_sound_row_that_lacks_a_word_says_which_it_holds_once(self) -> None:
        question = "나무소프트 정산 화면 조회 색상"
        found = self.facts(question)
        self.assertEqual((found[0]["weak"], found[0]["holds"], found[0]["lacks"]), (False, ["나무소프트", "정산", "화면", "조회"], ["색상"]))
        self.assertEqual(self.ask(query, question).count("[holds 나무소프트, 정산, 화면, 조회]"), 1)
        self.assertIn("[맞는 낱말: 나무소프트, 정산, 화면, 조회]", self.ask(answer, question))
        self.assertNotIn("holds", self.facts("나무소프트 정산 화면")[0])  # it lacks nothing


class QuestionSetTest(DocKbCase):
    """60 questions about four invented documents, written by an agent that saw only the documents (docs/design.md §7).

    The rules were chosen on half of them, so this keeps what was reached and proves nothing about other KBs.
    """

    SOURCE = ROOT / "tests" / "fixtures" / "doc_search" / "docs"

    def test_the_right_paragraphs_stay_where_they_were(self) -> None:
        first = first5 = marked = plain = 0
        kinds: dict[str, list[bool]] = {}
        for item in json.loads((self.SOURCE.parent / "questions.json").read_text(encoding="utf-8")):
            found = self.facts(item["question"])
            texts = self.texts(found)
            at = next((i for i, text in enumerate(texts, start=1) if any(r["quote"][:60] in text for r in item["right"])), 0)
            first, first5 = first + (at == 1), first5 + (0 < at <= 5)
            marked += bool(at and found[at - 1]["weak"])
            if item["right"]:
                plain += sum(not f["weak"] and not any(r["quote"][:60] in text for r in item["right"]) for f, text in zip(found, texts, strict=True))
            if not item["answerable"] and len(item["question"].split()) == 2:
                kinds.setdefault(item["kind"], []).append(all(f["weak"] for f in found))
        self.assertGreaterEqual(first, FIRST)
        self.assertGreaterEqual(first5, FIRST5)
        self.assertLessEqual(marked, MARKED)
        self.assertLessEqual(plain, PLAIN)
        self.assertTrue(all(kinds["split"]), "two words that no paragraph holds together")

    def test_whole_sentences(self) -> None:
        """40 more, as people type them; the rules were chosen on 20 of them."""
        shown = plain = strange = 0
        for item in json.loads((self.SOURCE.parent / "sentences.json").read_text(encoding="utf-8")):
            found = self.facts(item["question"])
            right = [any(r["quote"][:60] in text for r in item["right"]) for text in self.texts(found)]
            shown += any(right)
            wrong = sum(not f["weak"] and not ok for f, ok in zip(found, right, strict=True))
            plain, strange = plain + wrong * item["answerable"], strange + wrong * (not item["answerable"])
        self.assertGreaterEqual(shown, 25)  # of 26 with an answer, as before
        self.assertLessEqual(plain, 16)  # 129 before
        self.assertLessEqual(strange, 20)  # 60 before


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
