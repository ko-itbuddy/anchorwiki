"""How many of the twenty questions of `screen_questions` lead to the code right after adding (issue 111)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)
import tests  # noqa: E402, F401 - settings of its own

from screen_questions import FILES, QUESTIONS  # noqa: E402
from scripts import add_source, answer, init  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from test_map_kb import run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402

# Missed, by their number from 1: a translation key (8), a label of a field (14), and everyday words that
# only an AI can attach to the code (15 to 18). No request is linked yet: nobody has said which server `/` is.
MISSED = [8, 14, 15, 16, 17, 18]


@NEEDS_PARSERS
class TestTwentyQuestions(unittest.TestCase):
    def test_how_many_lead_to_the_code_with_no_step_of_an_ai(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        repo, kb = root / "studio", root / "kb"
        repo.mkdir()
        git(repo, "init", "-b", "main")
        commit(repo, FILES)
        for command, args in (
            (init.main, ("--pack", str(ROOT / "packs" / "code-repo"))),
            (add_source.main, ("studio", "../studio", "--kind", "code", "--branch", "main")),
        ):
            done = run(command, *args, "--kb", str(kb))
            self.assertEqual(done[0], 0, done)
        with (kb / "kb.toml").open("a", encoding="utf-8") as config:
            config.write('\n[fallback_ok]\nstudio = "no language server in this test"\n')
        done = run(map_cli.main, "--kb", str(kb), "--servers", "off")
        self.assertEqual(done[0], 0, done)

        missed = []
        for number, (question, right) in enumerate(QUESTIONS, 1):
            code, said, err = run(answer.main, "--kb", str(kb), "--max-bytes", "3800", question)
            self.assertEqual(code, 0, err)
            named = sorted((said.find(file), file) for file in FILES if file in said)
            if not {file for _, file in named[:3]} & set(right):
                missed.append(number)
        self.assertEqual(missed, MISSED, f"{len(QUESTIONS) - len(missed)} of {len(QUESTIONS)} lead to the code")


if __name__ == "__main__":
    unittest.main()
