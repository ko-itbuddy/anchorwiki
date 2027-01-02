"""A command run inside the test program answers as a process of its own, and starts as empty as one."""

from __future__ import annotations

import ast
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
import in_program  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402

_CHANGES = {"add", "append", "appendleft", "clear", "discard", "extend", "insert", "pop", "popitem", "popleft", "remove",
            "setdefault", "update"}
_READ_AT_START = {"argv", "environ", "getenv", "getcwd", "cwd", "home", "expanduser", "gettempdir"}


def _called(node: ast.expr) -> str:
    return ast.unparse(node.func).rpartition(".")[2] if isinstance(node, ast.Call) else ""


def kept_by(source: str) -> set[str]:
    """The names of a module under which something stays from one command to the next."""
    tree = ast.parse(source)
    made: dict[str, ast.expr | None] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    made[target.id] = node.value
    kept = {name for name, value in made.items() if _called(value) in ("ContextVar", "local")}
    for function in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
        for node in ast.walk(function):
            if isinstance(node, ast.Global):
                kept.update(node.names)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _CHANGES:
                if isinstance(node.func.value, ast.Name) and node.func.value.id in made:
                    kept.add(node.func.value.id)
            elif isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
                if isinstance(node.value, ast.Name) and node.value.id in made:
                    kept.add(node.value.id)
    return kept


def reads_at_start(source: str) -> bool:
    """True when reading the module already looks at the arguments, the environment or a folder."""
    later = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)
    return any(
        isinstance(node, ast.Attribute) and node.attr in _READ_AT_START
        for statement in ast.parse(source).body if not isinstance(statement, later)
        for node in ast.walk(statement)
    )


def _modules() -> list[tuple[str, str]]:
    found = [path for folder in ("gungye_wiki", "scripts") for path in sorted((ROOT / folder).rglob("*.py"))]
    return [(".".join(path.relative_to(ROOT).with_suffix("").parts), path.read_text(encoding="utf-8")) for path in found]


class NothingIsKeptTest(unittest.TestCase):
    def test_all_that_a_program_keeps_is_emptied_for_each_command(self) -> None:
        kept = {f"{module}.{name}" for module, source in _modules() for name in kept_by(source)}
        named = {*in_program.CONTAINERS, *in_program.VALUES, *in_program.THREAD_LOCALS, *in_program.CONTEXT_VARS}
        self.assertEqual(sorted(kept - named - in_program.GIVEN_ONCE), [], "add it to tests/in_program.py")
        self.assertEqual(sorted(named - kept), [], "no longer kept: take it out of tests/in_program.py")

    def test_a_new_cache_is_found(self) -> None:
        for source in (
            "_SEEN = set()\ndef f(a):\n    _SEEN.add(a)\n", "_BY = {}\ndef f(a):\n    _BY[a] = 1\n",
            "_ONE = None\ndef f():\n    global _ONE\n    _ONE = 1\n", "_NOW = ContextVar('now')\n",
        ):
            self.assertEqual(len(kept_by(source)), 1, source)

    def test_a_script_that_reads_at_its_start_gets_a_process_of_its_own(self) -> None:
        early = {module.rpartition(".")[2] for module, source in _modules() if reads_at_start(source)}
        self.assertEqual(sorted(early - in_program.ALWAYS_OWN_PROCESS), [])


class BothWaysTest(GitKBCase):
    def setUp(self) -> None:
        # An answer tells how old a commit is. With a date of long ago both ways tell the same, however long the first one takes.
        long_ago = "2001-02-03T04:05:06+00:00"
        self.enterContext(mock.patch.dict(os.environ, GIT_AUTHOR_DATE=long_ago, GIT_COMMITTER_DATE=long_ago))
        super().setUp()

    def _both(self, script: str, *args: str) -> None:
        with mock.patch.dict(os.environ, {in_program.OWN_PROCESS: ""}):
            here = self.cli(script, *args)
        with mock.patch.dict(os.environ, {in_program.OWN_PROCESS: "1"}):
            own = self.cli(script, *args)
        said = [(cp.returncode, *(re.sub(r"\d\d:\d\d:\d\d\.\d+", "TIME", text) for text in (cp.stdout, cp.stderr))) for cp in (here, own)]
        self.assertEqual(said[0], said[1], script)

    def test_output_and_exit_code_are_those_of_a_process(self) -> None:
        self.register()
        self._both("answer", "apply_refund")
        self._both("check")
        self._both("answer", "--no-such-option")
        self._both("answer", "--help")
        self._both("promote", "node:no.such.row")

    def test_the_test_program_is_left_as_it_was(self) -> None:
        self.register()

        def state() -> tuple:
            return dict(os.environ), os.getcwd(), sys.argv, list(sys.path), sys.stdout, sys.stderr, sys.excepthook

        with mock.patch.dict(os.environ, {in_program.OWN_PROCESS: ""}):
            before = state()
            self.ok("answer", "apply_refund")
            self.assertEqual(state(), before)


if __name__ == "__main__":
    unittest.main()
