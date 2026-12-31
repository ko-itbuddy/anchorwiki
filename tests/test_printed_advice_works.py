"""What the skills and the messages tell somebody to run is there, and the advice for a new wiki begins with its source."""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib
import io
import sys
import unittest
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.application.update_uc import not_begun  # noqa: E402
from gungye_wiki.domain.checks import C6, CheckResult  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

RUN = "uv run scripts/"
ENDS = ("`", ";", "\n", " (", ", ", " | ", " && ", " uv run ", ". ", ": ")  # what stands behind a command in a sentence


def texts() -> Iterator[tuple[str, str]]:
    """Every text of the skills and agents, and every string of the program that names a command."""
    for path in (ROOT / "agent-src").rglob("*.md"):
        yield path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")
    for path in (*(ROOT / "gungye_wiki").rglob("*.py"), *(ROOT / "scripts").glob("*.py")):
        if RUN not in (code := path.read_text(encoding="utf-8")):
            continue
        for node in ast.walk(ast.parse(code)):
            parts = node.values if isinstance(node, ast.JoinedStr) else [node]
            text = "".join(str(part.value) if isinstance(part, ast.Constant) else " X" for part in parts if isinstance(part, (ast.Constant, ast.FormattedValue)))
            if RUN in text:
                yield path.relative_to(ROOT).as_posix(), text


def commands(text: str) -> Iterator[tuple[str, list[str]]]:
    """The script and the options of each command in a text."""
    for piece in text.split(RUN)[1:]:
        name, found, rest = piece.partition(".py")
        if not found or not name.isidentifier() or name == "NAME":
            continue  # it stands for any script
        for end in ENDS:
            rest = rest.partition(end)[0]
        words = (word.strip("[]'\".,)") for word in rest.split())
        yield name, [word.partition("=")[0] for word in words if word.startswith("--") and word != "--"]


def options(name: str) -> set[str]:
    """Every option that the parser of a script knows, those of its parts too."""
    known: set[str] = set()

    def look(parser: argparse.ArgumentParser, *_args: object, **_more: object) -> None:
        waiting = [parser]
        for one in waiting:
            for action in one._actions:
                known.update(action.option_strings)
                if isinstance(action, argparse._SubParsersAction):
                    waiting.extend(action.choices.values())
        raise SystemExit

    script = importlib.import_module(f"scripts.{name}")
    with mock.patch.object(argparse.ArgumentParser, "parse_args", look), mock.patch.object(argparse.ArgumentParser, "parse_known_args", look), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.suppress(SystemExit):
        script.main([])
    return known


class TestEveryCommandIsThere(unittest.TestCase):
    def test_script_and_options(self) -> None:
        asked: dict[str, dict[str, str]] = {}
        for place, text in texts():
            for name, used in commands(text):
                asked.setdefault(name, {}).update(dict.fromkeys(used, place))
        self.assertGreater(len(asked), 20)
        for name, used in asked.items():
            with self.subTest(script=name):
                self.assertTrue((ROOT / "scripts" / f"{name}.py").is_file(), used)
                if name == "gye":
                    continue  # it reads its line itself
                known = options(name) | ({"--json", *options("answer")} if name == "ask" else set())  # it hands its line on
                self.assertEqual({option: place for option, place in used.items() if option not in known}, {})


class TestTheAdviceOfANewWiki(unittest.TestCase):
    def test_a_source_is_named_before_it_is_read(self) -> None:
        # Recording first is refused: a fact cites a registered source. test_start_a_wiki goes this way to a cited answer.
        records = mock.Mock(**{"started.return_value": False})
        advice = not_begun(Rows(), [CheckResult(C6, False, "", empty=True)], records)[C6]
        self.assertEqual([name for name, _ in commands(advice)], ["add_source", "update"])


if __name__ == "__main__":
    unittest.main()
