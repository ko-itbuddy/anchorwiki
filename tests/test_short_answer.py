"""An answer below a number of bytes: the best rows, no row lost without a word, and the lines of the file with all of it."""

from __future__ import annotations

import os
import re
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, EvidencePin, render_answer_markdown
from gungye_wiki.domain.redaction import MASK
from gungye_wiki.domain.short_answer import LEAST, fit
from scripts import add_source, answer, build, ingest, init
from tests.test_peers import run

FILE = "/kb/.state/reading/x/part-1.txt"


def whole(rows: int, lines: int = 3, **more: object) -> str:
    facts = tuple(
        CitedFact(f"rule.r{n}", "policy_rule", f"r{n}", f"등불 규칙 {n}", "heuristic",
                  (EvidencePin("docs", "doc", f"r{n}.md:1", "rev:1", excerpt="\n".join(f"글 {n}-{k}" for k in range(lines))),), holds=("등불",))
        for n in range(rows)
    )
    return render_answer_markdown(AnswerPacket(question="등불", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(), facts=facts, edges=(), **more))


def size(text: str) -> int:
    return len(text.encode())


class TestFit(unittest.TestCase):
    def test_a_short_answer_stays_as_it_is(self) -> None:
        text = whole(1)
        self.assertEqual(fit(text, FILE, 4000), text)

    def test_the_limit_holds_in_bytes_for_every_size(self) -> None:
        for rows in (1, 2, 5, 6, 20, 40):
            for lines in (1, 12, 39):
                for most in (LEAST, 3800, 8000):
                    with self.subTest(rows=rows, lines=lines, most=most):
                        self.assertLessEqual(size(fit(whole(rows, lines), FILE, most)), most)

    def test_the_best_row_has_its_excerpt_and_the_others_are_seen_or_counted(self) -> None:
        text = fit(whole(20), FILE, 3800)
        self.assertIn("글 0-2", text)
        seen = len(set(re.findall(r"^- `\[heuristic:미확인\]`.*?`(rule\.r\d+)`", text, re.M)))
        left = int(m[1]) if (m := re.search(r"\((\d+) more row\(s\) in 5a\)", text)) else 0
        self.assertEqual(seen + left, 20)
        self.assertGreater(seen, 10)

    def test_each_row_of_one_line_names_the_lines_of_its_excerpt(self) -> None:
        text = whole(20)
        lines = text.split("\n")
        named = re.findall(r"^- .*?`(r\d+\.md:1)`.* \[(\d+), (\d+)\]$", fit(text, FILE, 3800), re.M)
        self.assertGreaterEqual(len(named), 5)
        for place, begin, count in named:
            part = lines[int(begin) - 1:int(begin) - 1 + int(count)]
            self.assertTrue(part[0].startswith(f"- **`{place}`**"), part[0])
            n = place[1:].split(".")[0]
            self.assertIn(f"글 {n}-0", "".join(part))
            self.assertIn(f"글 {n}-2", "".join(part))

    def test_a_row_without_an_excerpt_names_the_place_to_ask_for(self) -> None:
        def row(n: int, end: int) -> CitedFact:
            return CitedFact(f"fn.code/a{n}.py::f", "function", "f", "등불", "heuristic", (EvidencePin("code", "code", f"a{n}.py:3-{end}", "git:1", excerpt="x\n" * 30 if n < 4 else ""),), holds=("등불",))
        text = render_answer_markdown(AnswerPacket(question="등불", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(),
                                                   facts=tuple(row(n, 90 if n == 6 else 9) for n in range(20)), edges=()))
        short = fit(text, FILE, LEAST)
        self.assertRegex(short, r"`code:a7\.py:3-9` .* \[place\]\n")
        self.assertIn("a6.py:3-90", short)
        self.assertNotRegex(short, r"a6\.py:3-90` .*\[place\]")  # more lines than --place prints

    def test_a_row_of_one_line_keeps_what_warns_of_it(self) -> None:
        facts = tuple(
            CitedFact(f"rule.r{n}", "policy_rule", f"r{n}", "등불", "refuted" if n == 7 else "heuristic",
                      (EvidencePin("docs", "doc", f"r{n}.md:1", "rev:1", excerpt="a longer line\n" * 30 if n < 4 else "",
                                   drift_status="superseded" if n == 6 else "changed" if n == 5 else "", superseded_by="rev:2" if n == 6 else ""),),
                      undecided=("type",) if n == 8 else (), no_source=n == 9)
            for n in range(12)
        )
        whole_text = render_answer_markdown(AnswerPacket(question="등불", kb="kb", synced_at="", store_fingerprint="", sync_mode="", sync_fetched=(), facts=facts, edges=()))
        short = {m[1]: line for line in fit(whole_text, FILE, LEAST).split("\n") if (m := re.match(r"- `[^`]+` (?:· )?`rule\.(r\d+)`", line))}
        for n, mark in ((5, "[changed]"), (6, "[superseded -> rev:2]"), (7, "refuted"), (8, "undecided")):
            row = next(line for line in whole_text.split("\n") if f"`rule.r{n}`" in line)
            self.assertIn(mark, row)
            self.assertIn(mark, short[f"r{n}"])

    def test_a_text_of_marks_that_never_end_comes_to_an_end(self) -> None:
        for mark in (" **[weak: ", " [맞는 낱말: ", " | ", "- **`", "["):
            self.assertLessEqual(size(fit(whole(6).replace("등불 규칙 2", mark * 1000), FILE, 3800)), 3800)

    def test_a_long_excerpt_says_that_it_is_cut(self) -> None:
        text = fit(whole(1, 39).replace("글 0-", "아주 긴 글이 여기에 있습니다 여기에 아주 긴 글이 있습니다 0-"), FILE, 2000)
        self.assertIn("cut: the rest stands in 4", text)

    def test_the_named_lines_hold_the_named_section(self) -> None:
        text = whole(20)
        lines = text.split("\n")
        named = re.findall(r"(\w+): offset (\d+) limit (\d+)", fit(text, FILE, 3800))
        self.assertEqual([name for name, _, _ in named], ["1", "2", "4", "5", "5a"])
        for name, begin, count in named:
            part = lines[int(begin) - 1:int(begin) - 1 + int(count)]
            self.assertTrue(part[0].startswith(f"## {name}. "), part[0])
            self.assertFalse(any(line.startswith("## ") for line in part[1:]))
            self.assertTrue(part[-1])

    def test_warnings_and_the_words_about_the_question_stay(self) -> None:
        text = fit(whole(20, about=("이 지식 베이스에 없는 낱말: 촛대",), gone=1), FILE, 3800)
        self.assertIn("없는 낱말: 촛대", text)
        self.assertIn("원본이 바뀌었습니다", text)

    def test_a_long_head_leaves_room_for_the_rows(self) -> None:
        folders = ", ".join(f"source{n}=/a/long/folder/of/this/computer/source{n}" for n in range(60))
        about = (*(f"읽은 원본 {n}: {folders}" for n in range(5)), f"원본을 찾아봐야 함 (look in the originals): {folders}")
        for most in (LEAST, 3800):
            text = fit(whole(20, about=about), FILE, most)
            self.assertLessEqual(size(text), most)
            self.assertIn("look in the originals", text)
            self.assertIn("cut here, whole in 1", text)
            self.assertIn("`rule.r0`", text)

    def test_a_complete_list_that_does_not_fit_is_named_and_not_cut(self) -> None:
        text = whole(6)
        relations = "## 1a. 물은 이름의 관계\n" + "\n".join(f"- `fn.caller{n}` 가 부름" for n in range(200)) + "\n\n## 2. "
        short = fit(text.replace("## 2. ", relations, 1), FILE, 3800)
        self.assertNotIn("fn.caller7`", short)
        self.assertRegex(short, r"관계 200줄은 여기 다 들어가지 않습니다.*read 1a")
        self.assertRegex(short, r"1a: offset \d+ limit 201")


class TestFile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(root / "cache")}))
        self.kb = root / "kb"
        (root / "docs").mkdir()
        for n in range(12):
            (root / "docs" / f"lamp{n}.md").write_text(f"# 등불 {n}\n\n등불 {n} 은 밤에 켠다. " + "등불은 마당에 있다. " * 12 + "\n", encoding="utf-8")
        for script, *args in ((init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private"), (add_source, "docs", "../docs", "--kind", "doc"), (ingest,), (build,)):
            code, said = run(script, *args, "--kb", str(self.kb))
            self.assertEqual(code, 0, said)

    def test_the_file_holds_the_whole_answer_for_this_user_only(self) -> None:
        _, text = run(answer, "--kb", str(self.kb), "등불")
        code, short = run(answer, "--kb", str(self.kb), "등불", "--max-bytes", "3000")
        self.assertEqual(code, 0, short)
        path = Path(re.search(r"`([^`\n]*part-1\.txt)`", short)[1])
        self.assertTrue(path.is_absolute(), path)
        self.assertLessEqual(size(short[short.index("# Gungye Wiki"):]), 3000)
        self.assertEqual(path.read_text(encoding="utf-8").split("\n## 2. ")[1].strip(), text.split("\n## 2. ")[1].strip())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_the_file_is_masked_like_the_output(self) -> None:
        text = whole(20).replace("글 0-1", "password = 'Violet7731Canary'")
        with mock.patch.object(answer, "render_answer_markdown", return_value=text):
            _, said = run(answer, "--kb", str(self.kb), "등불", "--max-bytes", "3000")
        kept = Path(re.search(r"`([^`\n]*part-1\.txt)`", said)[1]).read_text(encoding="utf-8")
        self.assertIn(MASK, kept)
        self.assertNotIn("Violet7731", kept + said)

    def test_the_answer_stands_whole_when_no_file_can_be_written(self) -> None:
        with mock.patch.object(answer, "write_parts", side_effect=PermissionError("no")):
            code, said = run(answer, "--kb", str(self.kb), "등불", "--max-bytes", "3000")
        self.assertEqual(code, 0)
        self.assertIn("could not be written", said)
        self.assertIn("## 5a. ", said)

    def test_what_makes_no_sense_is_refused(self) -> None:
        code, said = run(answer, "--kb", str(self.kb), "등불", "--max-bytes", "20")
        self.assertEqual(code, 2)
        self.assertIn("3000 bytes or more", said)
        self.assertNotIn("JSON is never shortened", said)
        self.assertNotIn("Traceback", said)
        code, said = run(answer, "--kb", str(self.kb), "등불", "--max-bytes", "3000", "--format", "json")
        self.assertEqual(code, 2)
        self.assertIn("JSON is never shortened", said)
        self.assertNotIn("3000 bytes or more", said)
        self.assertNotIn("Traceback", said)
        gone = self.kb.parent / "must-not-be-opened"
        code, said = run(answer, "--kb", str(gone), "등불", "--max-bytes", "1500")
        self.assertEqual(code, 2)
        self.assertIn("3000 bytes or more", said)


if __name__ == "__main__":
    unittest.main()
