"""`answer.py --validate-file --against` finds a name in Korean text, where a particle stands right behind it."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.domain.names import is_written_in
from scripts import answer
from tests.test_peers import run

OPEN, OLD, NEW = "decision.refund-days", "decision.fee_v1", "decision.fee_v2"
HANGUL = "decision.환불"
AWAY = "module.cart"
PACKET = {
    "facts": [
        {"id": OPEN, "decision": {"state": "open"}},
        {"id": HANGUL, "decision": {"state": "open"}},
        {"id": OLD, "decision": {"state": "replaced", "replaced_by": NEW}},
        {"id": NEW, "decision": {"state": "valid"}},
    ],
    "links": [{"item": AWAY, "kb": "shop", "status": "gone", "usable": False}],
}
BEHIND = ["", " 에", *"은는이가을를의에로다", "에서는", "입니다", "으로", "까지", "**에", "`에", ", ", ". ", "(7일)"]


class NamesBeforeAParticleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.top / "packet.json").write_text(json.dumps(PACKET, ensure_ascii=False), encoding="utf-8")

    def check(self, line: str) -> str:
        """What the command says about an answer that has everything but this line in order."""
        reply = self.top / "reply.md"
        reply.write_text(f"미확인 `a.md:1` @v1\n{line}\n", encoding="utf-8")
        code, *said = run(answer, "--validate-file", str(reply), "--against", str(self.top / "packet.json"))
        text = "".join(map(str, said))
        self.assertEqual(code == 0, text.startswith("ok "), text)
        return text

    def test_a_particle_hides_no_name(self) -> None:
        for name, says in ((OPEN, f"{OPEN!r} is not taken yet"), (HANGUL, f"{HANGUL!r} is not taken yet"), (OLD, f"{OLD!r} was replaced"), (AWAY, f"{AWAY!r} of shop is 'gone'")):
            for behind in BEHIND:
                with self.subTest(name=name, behind=behind):
                    self.assertIn(says, self.check(f"{name}{behind} 따라 7일입니다"))

    def test_a_longer_name_is_another_one(self) -> None:
        for other in (f"{OPEN}2", f"{OPEN}_old", f"{OPEN}-old", f"{OPEN}.old", f"my.{OPEN}", f"{HANGUL}기간", f"{HANGUL}이자", f"{HANGUL}2", f"{HANGUL}기간2", f"{OPEN}에2", f"{OLD}2", f"{AWAY}s", f"{AWAY}.item"):
            for behind in ("", "에"):
                with self.subTest(other=other, behind=behind):
                    self.check_is_silent(f"{other}{behind} 따라 7일입니다")

    def test_the_endings_of_a_sentence_behind_a_korean_name(self) -> None:
        for behind in ("이므로", "인데", "이었습니다", "이었다", "이지만", "마다", "하고", "인", "임"):
            with self.subTest(behind=behind):
                self.assertIn(f"{HANGUL!r} is not taken yet", self.check(f"{HANGUL}{behind} 7일"))
        for more in ("기간", "이력", "도구", "의뢰", "만료", "이자", "인증", "하고객"):
            with self.subTest(more=more):
                self.check_is_silent(f"{HANGUL}{more} 7일")

    def test_a_long_run_of_endings_ends(self) -> None:
        """In a process of its own, which can be ended from outside: a pattern that runs without end takes no signal in time."""
        code = """if True:
            import time
            from kagkit.domain.names import is_written_in
            for ending in ("이다", "이라는"):
                for times in (24, 5000):
                    for last in ("힣", ""):
                        begun = time.perf_counter()
                        said = is_written_in("decision.환불", "decision.환불" + ending * times + last)
                        print(said is (last == ""), time.perf_counter() - begun < 1)
        """
        ran = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=120)
        self.assertEqual((ran.returncode, ran.stdout.split()), (0, ["True"] * 16), ran.stderr)

    def test_endings_one_behind_the_other(self) -> None:
        for joined, found in (("에서는", True), ("까지도", True), ("으로부터는", True), ("에서부터까지는", True), ("에서만", True), ("정책", False), ("에서정책", False), ("정책은", False)):
            with self.subTest(joined=joined):
                self.assertIs(is_written_in("decision.환불", f"decision.환불{joined} 7일"), found)

    def test_a_line_that_says_so_is_in_order(self) -> None:
        for line in (f"{OPEN}는 아직 미정입니다", f"{OPEN}는 open입니다", f"{OPEN} is open", f"{OLD}은 예전 결정입니다", f"{AWAY}는 이제 없습니다. 미확인", f"{NEW}에 따라 7일입니다"):
            with self.subTest(line=line):
                self.check_is_silent(line)
        self.assertIn("not taken yet", self.check(f"{OPEN}에 따라 문을 opened"))

    def test_a_ticket_needs_its_link_with_a_particle_too(self) -> None:
        for behind in (" 에", "에", "에서는", ""):
            with self.subTest(behind=behind):
                self.assertIn("jira:AB-12 citation missing", self.check(f"jira:AB-12{behind} 있습니다 https://example.com/browse/AB-1"))

    def check_is_silent(self, line: str) -> None:
        said = self.check(line)
        for word in ("not taken yet", "was replaced", "is 'gone'"):
            self.assertNotIn(word, said)


if __name__ == "__main__":
    unittest.main()
