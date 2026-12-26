"""What the READMEs show as output of the tool is what the command beside it prints today."""

from __future__ import annotations

import contextlib
import io
import re
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import answer

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("README.md", "docs/i18n/README.en.md")
LEFT_OUT = "…"  # alone on a line: any lines; within a line: any text of that line


def is_shown(example: str, output: str) -> bool:
    pattern = ""
    for line in example.splitlines():
        pattern += r"(?:[^\n]*\n)*?" if line == LEFT_OUT else "[^\n]*".join(map(re.escape, line.split(LEFT_OUT))) + "\n"
    return re.search(rf"^{pattern}", output, re.M) is not None


class ReadmeExampleTest(unittest.TestCase):
    def test_the_example_is_what_the_command_prints(self) -> None:
        outputs: dict[tuple[str, str], str] = {}
        for page in PAGES:
            text = (ROOT / page).read_text(encoding="utf-8")
            (asked,) = set(re.findall(r'^uv run scripts/answer\.py --kb (\S+) "([^"]+)"$', text, re.M))
            (example,) = re.findall(r"^````text\n(.*?)^````$", text, re.M | re.S)
            if asked not in outputs:
                with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(answer.main(["--kb", str(ROOT / asked[0]), asked[1]]), 0)
                lines = out.getvalue().splitlines(keepends=True)
                outputs[asked] = "".join(line for line in lines if "behind its upstream" not in line)  # true of an older clone, and of a run during which somebody pushes
            with self.subTest(page):
                self.assertEqual([line[:5] for line in example.splitlines() if line.startswith("## ")], [f"## {n}." for n in range(1, 6)])
                self.assertTrue(is_shown(example, outputs[asked]), f"{page} shows something else than:\n{outputs[asked]}")

    def test_an_example_that_grew_old_is_seen(self) -> None:
        output = "## 1. a\nx\ny\n| `one` | 3 |\n  > code\n"
        for example, right in (("## 1. a\n…\n| `one` | … |\n  > code\n", True), ("## 1. a\nx\n", True), ("## 1. a\ny\n", False), ("| `two` | … |\n", False), ("…\n  > other\n", False)):
            with self.subTest(example):
                self.assertEqual(is_shown(example, output), right)


if __name__ == "__main__":
    unittest.main()
