"""A test that Windows cannot run says so itself, and that is seen on every system: only the source of the tests is read."""

from __future__ import annotations

import ast
import unittest
from collections.abc import Iterator
from pathlib import Path

import tests  # noqa: F401 - settings of its own

TESTS = Path(__file__).resolve().parent
_NOT_THERE = {"mkfifo", "fork", "getuid", "geteuid", "killpg", "getpgid", "setsid"}  # of os, on Windows
_ASKS = ("os.name", "sys.platform", "platform.system", "hasattr(os,", "os.getuid", "os.geteuid")
_Function = (ast.FunctionDef, ast.AsyncFunctionDef)


def _asks(node: ast.AST, marks: set[str]) -> bool:
    """Whether this condition or mark depends on the system."""
    text = ast.unparse(node)
    return any(word in text for word in _ASKS) or any(isinstance(one, ast.Name) and one.id in marks for one in ast.walk(node))


def _needs(call: ast.AST, given: set[str]) -> str:
    """What of this call Windows does not have. `given` are the parameters of the function around it: a mode from there may be any."""
    if not isinstance(call, ast.Call):
        return ""
    if isinstance(call.func, ast.Attribute) and call.func.attr in _NOT_THERE and ast.unparse(call.func.value) == "os":
        return f"os.{call.func.attr}"
    if not isinstance(call.func, ast.Attribute) or call.func.attr != "chmod" or not call.args:
        return ""
    mode = call.args[-1]
    if isinstance(mode, ast.Constant) and isinstance(mode.value, int) and not mode.value & 0o400 or isinstance(mode, ast.Name) and mode.id in given:
        return f"chmod({ast.unparse(mode)}), which closes nothing there"
    return ""


def _uses(node: ast.AST, marks: set[str]) -> Iterator[ast.AST]:
    """Every part that no question about the system stands before. A function inside is left to where its name is used."""
    if isinstance(node, ast.If | ast.IfExp) and _asks(node.test, marks) or isinstance(node, ast.BoolOp) and _asks(node.values[0], marks):
        return  # each side is written for its own system
    yield node
    for _, value in ast.iter_fields(node):
        for one in value if isinstance(value, list) else [value]:
            if not isinstance(one, ast.AST) or isinstance(one, _Function):
                continue
            yield from _uses(one, marks)
            if isinstance(one, ast.If) and _asks(one.test, marks) and any(isinstance(last, ast.Return | ast.Raise) or "skipTest(" in ast.unparse(last) for last in one.body):
                return  # nothing behind it is reached there


def _reached(function: ast.AST, own: dict[str, ast.AST], shared: dict[str, ast.AST], marks: set[str], seen: frozenset[str]) -> Iterator[str]:
    """What this function uses, by itself or through a helper of its class, its file or its own."""
    given = {one.arg for one in ast.walk(function.args) if isinstance(one, ast.arg)}
    near = shared | {one.name: one for one in ast.walk(function) if isinstance(one, _Function) and one is not function}
    for node in _uses(ast.Module(function.body, []), marks):
        if what := _needs(node, given):
            yield what
        helper = near.get(node.id) if isinstance(node, ast.Name) else own.get(node.attr) if isinstance(node, ast.Attribute) and ast.unparse(node.value) in ("self", "cls") else None
        if helper is not None and helper.name not in seen and not _marked(helper, marks):
            yield from _reached(helper, own, near, marks, seen | {helper.name})


def _marked(node: ast.AST, marks: set[str]) -> bool:
    return any(_asks(mark, marks) for mark in node.decorator_list)


def not_for_windows(text: str, name: str) -> list[str]:
    tree = ast.parse(text)
    marks = {target.id for one in tree.body if isinstance(one, ast.Assign) and _asks(one.value, set()) for target in one.targets if isinstance(target, ast.Name)}
    shared = {one.name: one for one in tree.body if isinstance(one, _Function)}
    found = []
    for holder in ast.walk(tree):
        if not isinstance(holder, ast.ClassDef) or _marked(holder, marks):
            continue
        own = {one.name: one for one in holder.body if isinstance(one, _Function)}
        for test in own.values():
            if test.name.startswith(("test", "setUp")) and not _marked(test, marks):
                found += [f"{name}:{test.lineno} {holder.name}.{test.name} uses {what}"
                          for what in dict.fromkeys(_reached(test, own, shared, marks, frozenset({test.name})))]
    return found


FIFO = """
import os, unittest
class T(unittest.TestCase):
    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")
    def test_pipe(self):
        os.mkfifo("x")
    def test_beside(self):
        pass
"""


class RunsOnWindowsTest(unittest.TestCase):
    def test_every_test_here_can_run_there_or_says_so(self) -> None:
        found = [line for path in sorted(TESTS.glob("test_*.py")) for line in not_for_windows(path.read_text(encoding="utf-8"), path.name)]
        self.assertEqual(found, [], "ask for the system in a skipIf or skipUnless right above this test, or with self.skipTest before the use")

    def test_a_mark_that_is_away_or_on_the_test_beside(self) -> None:
        mark = '    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")\n'
        self.assertEqual(not_for_windows(FIFO, "x.py"), [])
        self.assertEqual(not_for_windows(FIFO.replace(mark, ""), "x.py"), ["x.py:4 T.test_pipe uses os.mkfifo"])
        moved = FIFO.replace(mark, "").replace("    def test_beside", mark + "    def test_beside")
        self.assertEqual(not_for_windows(moved, "x.py"), ["x.py:4 T.test_pipe uses os.mkfifo"])

    def test_the_marks_of_our_own_tests_are_needed(self) -> None:
        """Without its mark, or its question, each of these is found: the search sees how they are written here."""
        for file, mark, test in (
            ("test_missing_folder.py", '    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes here")\n', "test_a_pipe_in_the_place_of_the_folder_keeps_nobody_waiting uses os.mkfifo"),
            ("test_peer_reader.py", '    @unittest.skipIf(not hasattr(os, "getuid") or os.getuid() == 0, "no such rights here")\n', "test_a_file_that_may_not_be_read uses chmod(0)"),
            ("test_messages_name_the_cause.py", 'if not hasattr(os, "geteuid") or os.geteuid() == 0:', "test_a_folder_that_cannot_be_looked_at_is_asked_about uses chmod(0)"),
        ):
            with self.subTest(file):
                text = (TESTS / file).read_text(encoding="utf-8")
                self.assertIn(mark, text)
                found = not_for_windows(text.replace(mark, "if False:" if mark.startswith("if") else "", 1), file)
                self.assertTrue(any(test in line for line in found), found)

    def test_rights_through_a_helper_and_what_windows_can_do(self) -> None:
        def seen(body: str, helper: str = "pass") -> int:
            return len(not_for_windows(f"import os, unittest\nclass T(unittest.TestCase):\n    def close(self, mode=0):\n        {helper}\n    def test_it(self):\n        {body}\n", "x.py"))

        for body, helper in (("p.chmod(0)", "pass"), ("os.chmod(p, 0o000)", "pass"), ("p.chmod(0o100)", "pass"), ("self.close(0)", "p.chmod(mode)"), ("with self.close(): pass", "p.chmod(0)"),
                             ("def inner(): p.chmod(0)\n        inner()", "pass")):
            self.assertEqual(seen(body, helper), 1, (body, helper))
        for body, helper in (("p.chmod(0o444)", "pass"), ("p.chmod(0o755)", "pass"), ("mode = p.stat().st_mode\n        p.chmod(mode)", "pass"), ("os.name == 'nt' or p.chmod(0)", "pass"),
                             ("if os.name != 'nt': p.chmod(0)", "pass"), ("self.close()", "if os.name == 'nt': self.skipTest('rights')\n        p.chmod(0)")):
            self.assertEqual(seen(body, helper), 0, (body, helper))


if __name__ == "__main__":
    unittest.main()
