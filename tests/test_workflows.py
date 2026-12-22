"""The checkout of a CI job holds no login and no setting that a plain clone does not have."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_WANTED = re.compile(r"(?m)^\s+persist-credentials: false\s*(?:#.*)?$")


def checkout_steps(text: str) -> list[str]:
    """Each step that uses actions/checkout, from its `- ` to the next line that is not deeper."""
    lines = text.splitlines()
    steps = []
    for number, line in enumerate(lines):
        if not re.match(r"\s*(?:- )?uses:\s*[\"']?actions/checkout@", line):
            continue
        start = number
        while not lines[start].lstrip().startswith("- "):
            start -= 1
        depth = len(lines[start]) - len(lines[start].lstrip())
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > depth):
            end += 1
        steps.append("\n".join(lines[start:end]))
    return steps


class TestWorkflows(unittest.TestCase):
    def test_no_checkout_leaves_its_login_in_the_settings_of_the_folder(self) -> None:
        """git_env.py does not start git in a folder with such settings, and rightly."""
        files = sorted(p for p in (ROOT / ".github").rglob("*.y*ml"))
        found = 0
        for path in files:
            text = path.read_text(encoding="utf-8")
            steps = checkout_steps(text)
            self.assertEqual(len(steps), len(re.findall(r"(?m)^[^#\n]*actions/checkout@", text)), path.name)
            for step in steps:
                found += 1
                self.assertRegex(step, _WANTED, f"{path.name}: a checkout step without `persist-credentials: false`")
        self.assertGreater(found, 0)

    def test_the_option_of_another_step_does_not_count(self) -> None:
        text = (
            "    steps:\n      - name: get it\n        uses: actions/checkout@v7\n        with:\n          fetch-depth: 0\n"
            "      - uses: actions/checkout@v7\n        with:\n          persist-credentials: false\n"
        )
        self.assertEqual([bool(_WANTED.search(step)) for step in checkout_steps(text)], [False, True])


if __name__ == "__main__":
    unittest.main()
