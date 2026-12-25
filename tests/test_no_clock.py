"""No test passes or fails by how long something takes, and none is ended for it: a busy machine turns a sound one red.

What to check instead is the cause: the steps (`tests/effort.py`), the calls, the statements, the waiting time that is
set, or the form of a pattern (`test_patterns_end.py`). How fast the program is, a test does not say.
"""

from __future__ import annotations

import ast
import sys
import textwrap
import unittest
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tests  # noqa: E402, F401 - settings of its own

TESTS = Path(__file__).resolve().parent
CLOCKS = {name + unit for name in ("monotonic", "perf_counter", "process_time", "thread_time", "time") for unit in ("", "_ns")}
STARTS_OR_WAITS = {"run", "Popen", "communicate", "check_output", "check_call", "call", "wait", "join", "urlopen", "Barrier", "result"}
TOOLS = {"bench.py", "check_release.py"}  # a person starts them; they are no tests
EXCEPT: dict[str, str] = {}  # file -> why it may; empty, and it should stay so


def reads_clock(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    called = node.func
    if isinstance(called, ast.Attribute):
        return called.attr in CLOCKS and isinstance(called.value, ast.Name) and called.value.id == "time"
    return isinstance(called, ast.Name) and called.id in CLOCKS - {"time"}


class Spans:
    """Where the difference of two readings of a clock goes: into names, out of functions, into what fails a test."""

    def __init__(self, tree: ast.Module) -> None:
        self.functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        self.gives: dict[str, set[int | None]] = {}  # function -> the places of its answer that hold a span; None: all of it
        for _ in range(3):  # a function may hand on what another one gave
            for function in self.functions:
                names = self.names_of(function)
                for node in ast.walk(function):
                    if isinstance(node, ast.Return) and node.value is not None:
                        if isinstance(node.value, ast.Tuple):
                            places = {i for i, one in enumerate(node.value.elts) if self.holds_span(one, names)}
                        else:
                            places = {None} if self.holds_span(node.value, names) else set()
                        if places:
                            self.gives.setdefault(function.name, set()).update(places)

    def given(self, node: ast.AST) -> set[int | None]:
        if not isinstance(node, ast.Call):
            return set()
        return self.gives.get(getattr(node.func, "attr", getattr(node.func, "id", "")), set())

    def holds_span(self, node: ast.AST, names: tuple[set[str], set[str]]) -> bool:
        clocks, spans = names
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
            if any(reads_clock(n) or isinstance(n, ast.Name) and n.id in clocks for n in ast.walk(node)):
                return True
        if isinstance(node, ast.Name) and node.id in spans or None in self.given(node):
            return True
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value in self.given(node.value):
            return True
        return any(self.holds_span(child, names) for child in ast.iter_child_nodes(node))

    def names_of(self, scope: ast.AST) -> tuple[set[str], set[str]]:
        """The names that hold a reading of a clock, and those that hold a span."""
        clocks: set[str] = set()
        spans: set[str] = set()
        assigned = sorted((n for n in ast.walk(scope) if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value), key=lambda n: n.lineno)
        for node in assigned:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                pairs = [(target, node.value)]
                if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    pairs = list(zip(target.elts, node.value.elts))
                elif isinstance(target, ast.Tuple) and (places := self.given(node.value)):
                    spans.update(one.id for i, one in enumerate(target.elts) if i in places and isinstance(one, ast.Name))
                    continue
                for name, value in pairs:
                    if not isinstance(name, ast.Name):
                        continue
                    if self.holds_span(value, (clocks, spans)):
                        spans.add(name.id)
                    elif any(reads_clock(n) for n in ast.walk(value)):
                        clocks.add(name.id)
        return clocks, spans

    def judged(self) -> list[int]:
        """The lines where a span decides whether a test fails."""
        found = set()
        for function in self.functions:
            names = self.names_of(function)
            for node in ast.walk(function):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr.startswith(("assert", "fail")):
                    judged = [*node.args, *(k.value for k in node.keywords)]
                elif isinstance(node, ast.Assert):
                    judged = [node.test]
                elif isinstance(node, ast.If):
                    judged = [node.test]
                else:
                    continue
                if any(self.holds_span(one, names) for one in judged):
                    found.add(node.lineno)
        return sorted(found)


def by_the_clock(source: str) -> list[int]:
    return Spans(ast.parse(source)).judged()


def limits(source: str) -> list[int]:
    """Lines that end a program or stop waiting after some seconds. Under five seconds a test looks whether something waits at all."""
    def long(value: ast.expr) -> bool:
        return not isinstance(value, ast.Constant) or isinstance(value.value, (int, float)) and value.value >= 5

    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            given = {k.arg: k.value for k in node.keywords}
            if name in STARTS_OR_WAITS and "timeout" in given and long(given["timeout"]):
                found.add(node.lineno)
            if name in {"wait", "join"} and len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and long(node.args[0]) \
                    and isinstance(node.args[0].value, (int, float)):
                found.add(node.lineno)
            if name == "alarm" or name == "dump_traceback_later" and "exit" in given:
                found.add(node.lineno)
    return sorted(found)


class NoClockTest(unittest.TestCase):
    def test_no_test_is_ended_after_some_time(self) -> None:
        found = {file.name: lines for file in sorted(TESTS.glob("*.py")) if file.name not in TOOLS and (lines := limits(file.read_text(encoding="utf-8")))}
        self.assertEqual(found, {}, "take the limit out: a test that runs long tells where it stands (tests/__init__.py)")

    def test_the_usual_limits_are_found(self) -> None:
        for line in ("subprocess.run(a, timeout=120)", "child.communicate(timeout=LONG)", "thread.join(30)", "event.wait(60)", "Barrier(2, timeout=9)",
                     "signal.alarm(5)", "faulthandler.dump_traceback_later(9, exit=True)"):
            self.assertEqual(limits(line), [1], line)
        for line in ("thread.join(0.3)", "', '.join(names)", "client.request('x', timeout=0.5)", "child.wait()", "faulthandler.dump_traceback_later(9, repeat=True)"):
            self.assertEqual(limits(line), [], line)

    def test_no_test_is_judged_by_a_clock(self) -> None:
        files = sorted(TESTS.rglob("test_*.py"))
        self.assertGreater(len(files), 200)
        found = {file.name: lines for file in files if (lines := by_the_clock(file.read_text(encoding="utf-8"))) and file.name not in EXCEPT}
        self.assertEqual(found, {}, "count the work or read the waiting time that is set: tests/effort.py")

    def test_the_usual_ways_to_time_something_are_found(self) -> None:
        for body in (
            "began = time.monotonic()\nwork()\nself.assertLess(time.monotonic() - began, 2)",
            "began = perf_counter()\ntook = perf_counter() - began\nassert took < 1",
            "began = time.time()\nif (took := time.time() - began) > 1:\n    slow.append(took)",
            "def took():\n    began = time.process_time()\n    return time.process_time() - began\nfirst = took()\nself.assertLess(first, 3)",
            "def ask():\n    began = time.monotonic()\n    return 0, time.monotonic() - began\ncode, spent = ask()\nself.assertLess(spent, 8)",
        ):
            with self.subTest(body):
                self.assertTrue(by_the_clock("def test_x(self):\n" + textwrap.indent(body, "    ")))

    def test_a_clock_that_only_waits_or_dates_is_let_be(self) -> None:
        for body in (
            "until = time.monotonic() + 120\nwhile time.monotonic() < until:\n    look()",
            "os.utime(folder, (time.time() - 86_400,) * 2)\nself.assertTrue(folder)",
            "def ask():\n    began = time.monotonic()\n    return 0, time.monotonic() - began\ncode, spent = ask()\nself.assertEqual(code, 0)\nprint(spent)",
        ):
            with self.subTest(body):
                self.assertEqual(by_the_clock("def test_x(self):\n" + textwrap.indent(body, "    ")), [])


if __name__ == "__main__":
    unittest.main()
