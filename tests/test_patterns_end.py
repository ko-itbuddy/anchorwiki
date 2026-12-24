"""No search pattern of the program runs without end on a long line of one sign, or of two signs in turn.

A repeat inside a repeat, such as `(#+)*`, tries every way to cut the line: 30 signs take minutes, and a comment
ruler in somebody's source is enough. The patterns run in a process of their own, which can be ended from outside.
"""

from __future__ import annotations

import ast
import importlib
import random
import re
import subprocess
import sys
import time
import unittest
from collections.abc import Iterator
from itertools import combinations, product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.domain import answer_schema, redaction  # noqa: E402
from tests.test_redaction import KEY, VALUE  # noqa: E402

LIMIT = 120  # seconds for all patterns together; they need a few
SIGNS = "#-=*+_/\\.,:;~^|<>()[]{}'\"`!?@$%& \ta0A가"
USES = {"compile", "search", "match", "fullmatch", "findall", "finditer", "split", "sub", "subn"}


def lines() -> Iterator[str]:
    """Short ones find a pattern that doubles its time with each sign, long ones a pattern that is merely much too slow."""
    for sign in SIGNS:
        yield sign * 500
    for one, two in combinations(SIGNS, 2):
        yield (one + two) * 30
        yield one * 30 + two * 30


def modules() -> list[str]:
    files = [f for folder in ("kagkit", "scripts") for f in sorted((ROOT / folder).rglob("*.py"))]
    return [".".join(f.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__") for f in files]


def written(module: str) -> Iterator[tuple[str, re.Pattern[str]]]:
    """Patterns that stand as plain text in a call, also inside a function that no import runs."""
    path = ROOT.joinpath(*module.split("."))
    path = path / "__init__.py" if path.is_dir() else path.with_suffix(".py")
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in USES
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "re" and node.args):
            continue
        if isinstance(node.args[0], ast.Constant) and isinstance(text := node.args[0].value, str):
            named = [n.attr for a in (*node.args[1:], *(k.value for k in node.keywords)) for n in ast.walk(a)
                     if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "re"]
            flags = re.NOFLAG
            for name in named:
                flags |= getattr(re, name) if isinstance(getattr(re, name, None), re.RegexFlag) else re.NOFLAG
            yield f"{module}:{node.lineno}", re.compile(text, flags)


def patterns() -> dict[tuple[str | bytes, int], tuple[str, re.Pattern]]:
    """(text, flags) -> where it was first seen. Those put together from pieces are caught while the modules are loaded."""
    found: dict[tuple[str | bytes, int], tuple[str, re.Pattern]] = {}
    for name in [n for n in sys.modules if n.split(".")[0] in ("kagkit", "scripts")]:
        del sys.modules[name]  # this file has loaded some already, and a loaded module compiles nothing again
    compile_ = re.compile

    def seen(pattern, flags=0):
        made = compile_(pattern, flags)
        frame = sys._getframe(1)
        found.setdefault((made.pattern, made.flags), (f"{frame.f_globals.get('__name__')}:{frame.f_lineno}", made))
        return made

    re.compile = seen
    try:
        for module in modules():
            if not module.endswith("__main__"):
                importlib.import_module(module)
    finally:
        re.compile = compile_
    ours = {key: one for key, one in found.items() if one[0].startswith(("kagkit", "scripts"))}
    for module in modules():
        for where, made in written(module):
            ours.setdefault((made.pattern, made.flags), (where, made))
    return ours


def try_all() -> None:
    texts, found = list(lines()), patterns()
    if redaction._UNQUOTED_LINE.pattern not in {text for text, _ in found}:
        raise SystemExit("patterns that are put together from pieces are not seen")
    for where, pattern in found.values():
        print(where, flush=True)  # before the work: the last line names the one that does not end
        for text in texts:
            for line in (text, text + "\n"):
                line = line if isinstance(pattern.pattern, str) else line.encode()
                for _ in pattern.finditer(line):
                    pass
                pattern.fullmatch(line)
    print("all ended", flush=True)


def before_0_4_1() -> re.Pattern[str]:
    """The pattern for lines without quotes as it was: it finds the right values, and never ends on a line of many #."""
    return re.compile(
        r"(?im)^[ \t]*(?P<lead>(?:(?:[-*+>]|\#+|//)[ \t]*)*)(?:(?:export|set)[ \t]+)?" + redaction._KEY
        + r"""[ \t]*[:=][ \t]*(?P<value>[^\s"'`#]+)[ \t]*(?:[ \t]\#.*)?\r?$""")


def in_front() -> Iterator[str]:
    """What may stand before a value: every row of up to four signs, long rows, and mixed ones by chance."""
    pieces = ("-", "*", "+", ">", "#", "//", " ", "\t", "/", "=")
    for many in range(5):
        yield from map("".join, product(pieces, repeat=many))
    for piece in (*pieces[:8], "# ", "// ", "> ", "-*+>#//", "#\t//  "):
        yield piece * 3000
    chance = random.Random(75)
    for _ in range(5000):
        yield "".join(chance.choices((*pieces, "a", "export ", "\n"), k=chance.randint(5, 8)))


def compare() -> None:
    old, new, found = before_0_4_1(), redaction._UNQUOTED_LINE, 0
    for front in in_front():
        for line in (f"{front}{KEY}={VALUE}", f"x\n{front} export {KEY}: {VALUE} # note\r\ny"):
            was, now = ([(m.span("value"), m["lead"]) for m in p.finditer(line)] for p in (old, new))
            if was != now:
                print(f"not the same behind {front[:20]!r}, {len(front)} signs: {len(was)} before, {len(now)} now")
                return
            found += len(now)
            if len(front) >= 3000 and not now:
                print(f"nothing is found behind {len(front)} signs, {front[:20]!r}")
                return
    print("the same", found)


def run_apart(what: str) -> subprocess.CompletedProcess[str]:
    child = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from tests import test_patterns_end; test_patterns_end.{what}()"
    return subprocess.run([sys.executable, "-X", "utf8", "-c", child], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=LIMIT)


class PatternsEndTest(unittest.TestCase):
    def test_the_repaired_pattern_finds_what_the_old_one_found(self) -> None:
        done = run_apart("compare")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertRegex(done.stdout, r"\Athe same \d{4,}\n\Z")

    def test_no_pattern_runs_without_end_on_a_line_of_signs(self) -> None:
        try:
            done = run_apart("try_all")
        except subprocess.TimeoutExpired as late:
            said = late.stdout.decode("utf-8", "replace") if isinstance(late.stdout, bytes) else late.stdout or ""
            self.fail(f"this pattern does not end on a line of signs: {(said.split() or ['none was begun'])[-1]}")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        tried = done.stdout.splitlines()
        self.assertEqual(tried[-1], "all ended")
        self.assertGreater(len(tried), 300)  # the walk still finds the patterns
        self.assertTrue(any(one.startswith("kagkit.domain.redaction:") for one in tried))


class PlaceInAnAnswerTest(unittest.TestCase):
    def test_long_rows_of_signs_are_looked_through_at_once(self) -> None:
        for row in ("#" * 5000, "a" * 20_000, "a." * 10_000, "#a" * 5000, ":#" * 5000, "a:" * 10_000, "figma:" * 16_667, "figma:a" * 14_286):
            begun = time.perf_counter()
            self.assertIsNone(answer_schema._LOCATOR_RE.search(row), row[:4])
            self.assertLess(time.perf_counter() - begun, 0.1, row[:4])
            self.assertTrue(answer_schema._LOCATOR_RE.search(f"{row} src/a.py:3"), row[:4])

    def test_what_is_a_place(self) -> None:
        for text in ("src/a.py:12", "..py:1", "a.py#run:12", "a#b#c:1", "##x:1", ":#x:1", "`a#가:3`", "x:y#z:2", "figma:Key/1-2", "figma:figma:/1", "figma:afigma:/1",
                     "confluence:12", "jira:AB_1-7", "unit:pay-1", "제12조"):
            self.assertTrue(answer_schema._LOCATOR_RE.search(f"see {text} there"), text)
        for text in (".py:1", "a.py", "a.py:x", "#x:1", "a#:1", "a# x:1", "a#b", "figma:/1", "figma:Key/", "jira:ab-1", "jira:A-", "제조", "10:30"):
            self.assertIsNone(answer_schema._LOCATOR_RE.search(f"see {text} there"), text)


if __name__ == "__main__":
    unittest.main()
