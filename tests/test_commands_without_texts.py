"""Every command on a wiki whose texts are not on this computer: none stops, none shows a missing text as a word, and those
that read passages say how many they could not read."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from tests.in_program import start  # noqa: E402
from tests.wiki_without_texts import shop  # noqa: E402

NODE = "node:fn.shop-code/refunds.py::check_refund_window"
FOUND, NOTHING = "refund window", "zeppelin quux"
SAID = "16 passage(s) have no text on this computer"
IN_KOREAN = "이 컴퓨터에 원문이 없는 구절 16개는 찾지 못했습니다 (16 passages have no text here and were not searched)"
READING = (
    ("answer", FOUND), ("answer", "--format", "json", FOUND), ("answer", "--all-rows", "--all-warnings", "--include-stale", FOUND),
    ("answer", "--max-bytes", "3000", FOUND), ("answer", "--in-parts", FOUND), ("answer", "--in-parts", "--every-passage", "--source", "shop-docs"),
    ("query", FOUND), ("query", "--quick", FOUND))
LOOKING = (
    ("words", "--missing"), ("words", "--ask"), ("read_documents",), ("read_documents", "--next", "--show"), ("map", "--status"), ("map", "--gaps"), ("group", "--status"), ("eval",), ("link", "list"),
    ("review", "next"), ("review", "changed"), ("migrate",), ("migrate", "--ids"), ("delete", "--list"), ("sync", "plan"))
WRITING = (
    ("build",), ("refresh",), ("extract",), ("delete", "--reason", "x", "--apply", NODE), ("restore", "--apply", NODE), ("sync", "once"),
    ("ingest",))


class WithoutTextsTest(unittest.TestCase):
    home: Path
    kb: Path
    env: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        cls.home = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.kb = shop(cls.home / "first")
        cls.env = {"GUNGYE_WIKI_CACHE_DIR": str(cls.home / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(cls.home / "config"), "HOME": str(cls.home)}
        assert start("fetch", ["--kb", str(cls.kb)], cls.env).returncode == 0

    def run_on(self, kb: Path, command: tuple[str, ...], *, codes: tuple[int, ...] = (0,)) -> str:
        script, *args = command
        at = args[:1] if args and not args[0].startswith("-") and script in ("link", "review", "sync") else []
        done = start(script, [*at, "--kb", str(kb), *args[len(at):]], self.env)
        said = done.stdout + done.stderr
        self.assertIn(done.returncode, codes, said)
        self.assertNotIn("Traceback", said)
        self.assertNotRegex(" ".join(said.split()).replace("str | None = None", "").replace("str | None", ""), r"\bNone\b")  # the code of the shop has these
        return done.stdout if done.returncode == 0 and script in ("answer", "query") else said

    def test_no_command_that_reads_stops_or_says_none(self) -> None:
        for command in (*READING, *LOOKING):
            with self.subTest(command=command):
                self.run_on(self.kb, command)

    def test_no_command_that_writes_stops_or_says_none(self) -> None:
        kb = shop(self.home / "written")
        self.run_on(kb, ("fetch",))
        for command in WRITING:
            with self.subTest(command=command):
                self.run_on(kb, command)
        self.run_on(kb, ("update", "--no-map"), codes=(0, 1))  # 1: the check names what a person has to settle in this wiki

    def test_missing_text_is_said_with_and_without_results(self) -> None:
        for question in (FOUND, NOTHING):
            with self.subTest(question=question):
                self.assertIn(IN_KOREAN, self.run_on(self.kb, ("answer", question)))
                self.assertEqual(json.loads(self.run_on(self.kb, ("answer", "--format", "json", question)))["missing_text"]["passages"], 16)
                self.assertIn(SAID, self.run_on(self.kb, ("query", question)))
                self.assertIn(SAID, self.run_on(self.kb, ("query", "--quick", question)))

    def test_no_original_never_gives_a_silent_smaller_answer(self) -> None:
        """Said before all else, also where the folders of the originals are gone too."""
        kb = shop(self.home / "alone")
        self.run_on(kb, ("fetch",))
        for source in ("code", "docs"):
            if (kb.parent / source).is_dir():
                shutil.rmtree(kb.parent / source)
        first = [line for line in self.run_on(kb, ("answer", FOUND)).splitlines()[1:] if line][0]
        self.assertIn(IN_KOREAN, first)
        self.assertTrue(self.run_on(kb, ("answer", "--in-parts", FOUND)).startswith("answers may miss something: 16 passage(s)"))
        self.assertIn("answers may miss something: 16 passage(s)", self.run_on(kb, ("query", FOUND)).splitlines()[0])

    def test_check_and_build_say_it(self) -> None:
        self.assertIn(f"WARN answers may miss something: {SAID}", self.run_on(self.kb, ("check",), codes=(0, 1)))
        self.assertIn(f"WARN build answers may miss something: {SAID}", self.run_on(self.kb, ("build",)))

    def test_doctor_says_it_and_names_the_command(self) -> None:
        self.run_on(self.kb, ("query", FOUND))
        said = start("doctor", [], self.env, cwd=self.kb.parent, own_process=True).stdout
        self.assertIn(f"{SAID}, so nothing here searches or checks what they say: shop-code 10 (its repository on this computer does not hold", said)
        self.assertIn("shop-docs 6 (the text there is another one now)", said)
        self.assertIn(" ingest --kb ", said)

    def test_only_the_sources_that_are_asked_count(self) -> None:
        self.assertIn("6 passages have no text here", self.run_on(self.kb, ("answer", "--source", "shop-docs", FOUND)))


if __name__ == "__main__":
    unittest.main()
