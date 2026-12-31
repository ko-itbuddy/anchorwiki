"""Asked by a name or a number, only the text that writes just that one is answered as certain. All texts are invented."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.answer_lines import result_warnings  # noqa: E402
from gungye_wiki.domain.found_rows import NOTHING, QueryOutcome  # noqa: E402
from gungye_wiki.domain.names import exact_names  # noqa: E402
from scripts import answer, build, fetch, query  # noqa: E402
from tests.test_log_write import LogThere  # noqa: E402
from tests.test_peers import run  # noqa: E402


class LongerNameTest(unittest.TestCase):
    def test_how_a_text_writes_it(self) -> None:
        for typed, text, written, other in (
            ("oven-api", "night-oven-api is fine", "night-oven-api", True),
            ("oven-api", "a new oven-api-proxy", "oven-api-proxy", True),
            ("oven-api", "night-oven-api and oven-api", "oven-api", False),
            ("oven-api", "see services/oven-api/run.py.", "oven-api", False),
            ("tram.sync", "shop.tram.sync is called", "tram.sync", False),
            ("tram.sync", "old-tram.sync is called", "old-tram.sync", True),
            ("refunds/policy.py", "moved old-refunds/policy.py", "old-refunds/policy.py", True),
            ("refunds/policy.py", "src/refunds/policy.py", "refunds/policy.py", False),
            ("BAKE-101", "branch fix/BAKE-101-oven", "BAKE-101", False),
            ("BAKE-101", "see BAKE-101-2", "BAKE-101-2", True),
            ("등불-터널", "큰등불-터널은", "등불-터널", False),
        ):
            (name,) = exact_names(typed)
            with self.subTest(typed=typed, text=text):
                self.assertEqual(name.in_text(text), written)
                self.assertEqual(name.is_other(written), other)

    def test_a_suggestion_that_ends_in_a_dot_gets_no_second_one(self) -> None:
        (line,) = result_warnings(QueryOutcome(ok=True, exit_code=0, question="q", result=NOTHING, near=["The oven stopped."]))
        self.assertNotIn("..", line)
        self.assertIn("The oven stopped. 이 말로", line)


class AskedTest(LogThere):
    LINES: tuple[str, ...] = ()

    def setUp(self) -> None:
        super().setUp()
        self.add("done", *self.LINES)
        self.run_as(0, "index")
        for command in (fetch, build):
            code, out = run(command, "--kb", str(self.kb))
            self.assertEqual(code, 0, out)

    def ask(self, question: str) -> tuple[str, list[str], list[str]]:
        """The whole answer, the rows and passages given as certain, and the marked ones."""
        code, out = run(query, question, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        items = [line for line in out.splitlines() if line.startswith("  - ")]
        return out, [line for line in items if "[weak" not in line], [line for line in items if "[weak" in line]


class NameTest(AskedTest):
    LINES = (
        "[oven] oven-api 서버가 멈춰서 다시 켰다.", "[oven] night-oven-api 는 정상이고 멈춘 적이 없다.",
        "[oven] oven-api-proxy 를 새로 띄웠다.", "[tram] shop.tram.sync 를 고쳤다.", "[tram] old-tram.sync 는 지웠다.",
    )

    def test_the_very_name_comes_first_and_a_longer_one_says_that_it_is_another(self) -> None:
        for question in ("oven-api 멈춘 적 있어?", "oven-api", "oven-api 서버"):
            with self.subTest(question):
                out, sound, marked = self.ask(question)
                rows = [line for line in out.splitlines() if line.startswith("  - [") and " (done): " in line]
                self.assertIn("oven-api 서버가", rows[0])
                self.assertEqual([line for line in sound if "night-oven-api" in line or "oven-api-proxy" in line], [])
                self.assertTrue(any("night-oven-api" in line and "not the one asked for" in line for line in marked), out)
        out, sound, _ = self.ask("tram.sync")
        self.assertTrue(any("shop.tram.sync" in line for line in sound), out)
        self.assertEqual([line for line in sound if "old-tram.sync" in line], [])

    def test_a_name_that_is_only_part_of_others_is_said_to_be_missing(self) -> None:
        out, sound, marked = self.ask("night-oven 멈춘 적 있어?")
        self.assertIn("not in this knowledge base: night-oven", out)
        self.assertEqual(sound, [])
        self.assertTrue(any("night-oven-api" in line and "not the one asked for" in line for line in marked), out)


class NumberTest(AskedTest):
    LINES = (
        "[bake] BAKE-101 반죽 온도를 낮췄다.", "[bake] BAKE-202 굽는 시간을 늘렸다.", "[bake] BAKE-1010 선반을 고쳤다.",
        "[bake] 티켓 4412 배포가 실패해서 되돌렸다.", "[bake] #77 문 손잡이를 바꿨다.",
    )

    def test_each_number_is_answered_by_its_own_text_only(self) -> None:
        for question, there, missing in (
            ("BAKE-101", ("BAKE-101",), ()),
            ("BAKE-101 BAKE-202 BAKE-1010", ("BAKE-101", "BAKE-202", "BAKE-1010"), ()),
            ("BAKE-101, BAKE-202 and BAKE-99999", ("BAKE-101", "BAKE-202"), ("BAKE-99999",)),
            ("BAKE-99999", (), ("BAKE-99999",)),
            ("BAKE-10", (), ("BAKE-10",)),
            ("BAKE-99999 반죽", (), ("BAKE-99999",)),
            ("#77", ("#77",), ()),
            ("티켓 4412", ("4412",), ()),
            ("#4411", (), ("4411",)),
            ("티켓 4411 배포 실패", (), ("4411",)),
            ("page 4411", (), ("4411",)),
        ):
            with self.subTest(question):
                out, sound, marked = self.ask(question)
                written = [line.partition("(done): ")[2] for line in sound if "(done): " in line]
                for number in there:
                    self.assertTrue(any(f"{number} " in line for line in written), out)
                self.assertEqual([line for line in written if not any(f"{number} " in line for number in there)], [], out)
                self.assertEqual("RESULT weak" in out or "RESULT nothing" in out, not there, out)
                if missing:
                    self.assertIn(f"not in this knowledge base: {', '.join(missing)}\n", out)

    def test_a_text_with_one_asked_number_is_not_another_number(self) -> None:
        out, _, marked = self.ask("BAKE-101 BAKE-202")
        self.assertEqual([line for line in marked if "not the one asked for: BAKE-101]" in line or "not the one asked for: BAKE-202]" in line], [], out)

    def test_a_number_that_is_nowhere_brings_no_text_of_another(self) -> None:
        for question in ("BAKE-99999", "BAKE-99999 있어?", "#4411"):
            with self.subTest(question):
                out, sound, marked = self.ask(question)
                self.assertEqual(sound + marked, [], out)
                self.assertIn("RESULT nothing", out)
                self.assertNotIn("left out:", out)
        out, _, marked = self.ask("BAKE-99999 반죽")  # what holds another word of the question is still shown, marked
        self.assertTrue(any("BAKE-101 " in line for line in marked), out)

    def test_no_text_of_another_number_is_suggested(self) -> None:
        for command in (query, answer):
            with self.subTest(command.__name__):
                code, out = run(command, "BAKE-99999", "--kb", str(self.kb))
                self.assertEqual(code, 0, out)
                self.assertEqual([word for word in ("BAKE-101", "BAKE-202", "BAKE-1010") if word in out], [], out)


if __name__ == "__main__":
    unittest.main()
