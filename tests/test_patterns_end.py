"""No search pattern of the program runs without end on a long line of one sign, or of two signs in turn.

A repeat inside a repeat, such as `(#+)*`, tries every way to cut the line: 30 signs take minutes, and a comment
ruler in somebody's source is enough. One rule reads this from the form of every pattern. The patterns also run in a
process of their own, which can be ended from outside: the limit is for what hangs and says nothing about speed.
"""

from __future__ import annotations

import ast
import faulthandler
import functools
import importlib
import random
import re
import string
import subprocess
import sys
import unittest
from collections.abc import Callable, Iterator
from itertools import combinations, islice, product
from pathlib import Path
from re import _constants as sre  # type: ignore[attr-defined]
from re import _parser as sre_parse  # type: ignore[attr-defined]

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.domain import answer_schema, redaction  # noqa: E402
from tests.test_redaction import KEY, VALUE  # noqa: E402

LIMIT = 120  # seconds for all patterns together; they need a few
SIGNS = "#-=*+_/\\.,:;~^|<>()[]{}'\"`!?@$%& \ta0A가"
USES = {"compile", "search", "match", "fullmatch", "findall", "finditer", "split", "sub", "subn"}


def ends_itself(work: Callable[[], None]) -> Callable[[], None]:
    """For what runs in a process of its own: it ends a little after the limit, also when nobody waits for it any more.
    A timer or a signal of Python would not come through while a pattern runs; this watch does not need Python."""
    @functools.wraps(work)
    def watched() -> None:
        faulthandler.dump_traceback_later(LIMIT + 10, exit=True)
        work()
        faulthandler.cancel_dump_traceback_later()

    return watched


def lines() -> Iterator[str]:
    """Short ones find a pattern that doubles its time with each sign, long ones a pattern that is merely much too slow."""
    for sign in SIGNS:
        yield sign * 500
    for one, two in combinations(SIGNS, 2):
        yield (one + two) * 30
        yield one * 30 + two * 30


def own_lines(pattern: re.Pattern) -> Iterator[str]:
    """Rows of what the pattern itself names: a repeat of words is entered by those words only."""
    text = pattern.pattern if isinstance(pattern.pattern, str) else pattern.pattern.decode("latin-1")
    words = list(dict.fromkeys(re.findall(r"[A-Za-z가-힣]{1,12}", re.sub(r"\\.|\(\?[:=!<>P]\w*", " ", text))))[:60]
    for word in words:
        for unit in (word, word + " ", word + ".", word + "a", word + ","):
            yield unit * 30
    for one, two in islice(combinations(words, 2), 300):
        yield (one + two) * 30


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
        for name, loaded in [one for one in sys.modules.items() if one[0].split(".")[0] in ("kagkit", "scripts")]:
            for attr, make in list(vars(loaded).items()):
                if attr.startswith("_pattern_") and hasattr(make, "cache_info"):
                    make()  # compiled at first use: ask for it, so that it is tried as well
    finally:
        re.compile = compile_
    ours = {key: one for key, one in found.items() if one[0].startswith(("kagkit", "scripts"))}
    for module in modules():
        for where, made in written(module):
            ours.setdefault((made.pattern, made.flags), (where, made))
    return ours


def signs_taken(tree: object, flags: int) -> set[str]:
    """The signs that a piece of a parsed pattern may take, of those that a test line can hold."""
    every = set(string.printable + "가‐‑：é")
    found: set[str] = set()
    for op, av in tree:  # type: ignore[attr-defined]
        if op in (sre.LITERAL, sre.NOT_LITERAL):
            one = {chr(av), chr(av).swapcase()} if flags & re.IGNORECASE else {chr(av)}
            found |= one if op is sre.LITERAL else every - one
        elif op is sre.IN:
            negate = av[0][0] is sre.NEGATE
            members = set()
            for kind, what in av[negate:]:
                if kind is sre.LITERAL:
                    members |= {chr(what), chr(what).swapcase()} if flags & re.IGNORECASE else {chr(what)}
                elif kind is sre.RANGE:
                    members |= {c for c in every if any(what[0] <= ord(v) <= what[1] for v in ((c, c.swapcase()) if flags & re.IGNORECASE else (c,)) if len(v) == 1)}
                else:
                    shorthand = {"DIGIT": r"\d", "SPACE": r"\s", "WORD": r"\w"}[str(what).rsplit("_", 1)[-1]]
                    shorthand = shorthand.upper() if "_NOT_" in str(what) else shorthand
                    members |= {c for c in every if re.match(shorthand, c)}
            found |= every - members if negate else members
        elif op in (sre.MAX_REPEAT, sre.MIN_REPEAT, sre.POSSESSIVE_REPEAT):
            found |= signs_taken(av[2], flags)
        elif op is sre.SUBPATTERN:
            found |= signs_taken(av[3], flags)
        elif op is sre.BRANCH:
            found = found.union(*(signs_taken(one, flags) for one in av[1]))
        elif op is sre.ATOMIC_GROUP:
            found |= signs_taken(av, flags)
        elif op not in (sre.AT, sre.ASSERT, sre.ASSERT_NOT):
            found |= every  # any sign, a group named again: all may be taken
    return found


def repeats(tree: object) -> Iterator[object]:
    """The repeats of a piece that can give a sign back: not the possessive ones, and none inside an atomic group."""
    for op, av in tree:  # type: ignore[attr-defined]
        if op in (sre.MAX_REPEAT, sre.MIN_REPEAT):
            if av[0] != av[1]:
                yield av[2]
            yield from repeats(av[2])
        elif op is sre.SUBPATTERN:
            yield from repeats(av[3])
        elif op is sre.BRANCH:
            for one in av[1]:
                yield from repeats(one)


def turns(parts: object) -> list[list]:
    """Each way through the piece, with its groups and its choices written out."""
    ways: list[list] = [[]]
    for part in parts:  # type: ignore[attr-defined]
        more = turns(part[1][3]) if part[0] is sre.SUBPATTERN else [w for one in part[1][1] for w in turns(one)] if part[0] is sre.BRANCH else [[part]]
        ways = [before + after for before in ways for after in more]
    return ways


def told_apart(parts: list, flags: int) -> bool:
    """Whether a turn that goes this way holds a sign that no other repeat in it can take: there one turn ends."""
    if not any(True for _ in repeats(parts)):
        return True
    needed = [i for i, part in enumerate(parts) if sre_parse.SubPattern(sre_parse.State(), [part]).getwidth()[0] > 0]
    for i in needed:
        mine = signs_taken([parts[i]], flags)
        others = [inner for j, part in enumerate(parts) if j != i for inner in repeats([part])]
        inside = len(list(repeats([parts[i]])))  # none: a fixed sign. One, being itself a repeat: then another part must stand by it
        repeated = parts[i][0] in (sre.MAX_REPEAT, sre.MIN_REPEAT) and inside == 1 and len(needed) > 1 and bool(others)
        if (not inside or repeated) and all(not mine & signs_taken(inner, flags) for inner in others):
            return True
    return False


def cuts_two_ways(tree: object, flags: int) -> bool:
    """A repeat without end (or of more than ten turns) whose turns can share the same signs in more than one way."""
    for op, av in tree:  # type: ignore[attr-defined]
        if op in (sre.MAX_REPEAT, sre.MIN_REPEAT) and av[1] > 10 and not all(told_apart(way, flags) for way in turns(av[2])):
            return True
        inner = ([av[2]] if op in (sre.MAX_REPEAT, sre.MIN_REPEAT, sre.POSSESSIVE_REPEAT) else [av[3]] if op is sre.SUBPATTERN
                 else av[1] if op is sre.BRANCH else [av[1]] if op in (sre.ASSERT, sre.ASSERT_NOT) else [av] if op is sre.ATOMIC_GROUP else [])
        if any(cuts_two_ways(one, flags) for one in inner):
            return True
    return False


def runs_away(pattern: str | bytes, flags: int = 0) -> bool:
    tree = sre_parse.parse(pattern, flags)
    return cuts_two_ways(tree, tree.state.flags)


@ends_itself
def by_form() -> None:
    found = patterns()
    for where, pattern in found.values():
        if runs_away(pattern.pattern, pattern.flags):
            print(where, repr(pattern.pattern[:80]))
    print("read", len(found))


@ends_itself
def try_all() -> None:
    texts, found = list(lines()), patterns()
    if redaction._UNQUOTED_LINE.pattern not in {text for text, _ in found}:
        raise SystemExit("patterns that are put together from pieces are not seen")
    for where, pattern in found.values():
        print(where, flush=True)  # before the work: the last line names the one that does not end
        for text in (*texts, *own_lines(pattern)):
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


@ends_itself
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


@ends_itself
def long_rows() -> None:
    """The patterns that go over a whole answer or a whole statement, on one line of 20,000 signs."""
    from kagkit.domain.answer_schema import _LOCATOR_RE
    from kagkit.domain.names import _JOINED

    for pattern in (_LOCATOR_RE, _JOINED):
        for unit in (*SIGNS, "a.", "a#", "#:", "a:", "a/", "as ", "제"):
            for front in ("", "제"):
                line = front + (unit * 20_000)[:20_000] + "!"
                print(pattern.pattern[:40], ascii(front + unit), flush=True)
                for _ in pattern.finditer(line):
                    pass
    print("all ended", flush=True)


@ends_itself
def same_places() -> None:
    """Each fast pattern says the same as the plain way to write it, on short texts mixed by chance."""
    from kagkit.adapters.table_access.php import _without_alias
    from kagkit.domain import names
    from kagkit.domain.answer_schema import _LOCATOR_RE

    pieces = ("#", ":", ".", "/", "1", "a", "B", "`", " ", "\t", "as", "가", "제3조", "->", "::", "{id}", ":id", "x" * 90, "-", "\n", "figma:", "jira:")
    chance, found = random.Random(43), 0
    slow = re.compile(r"[A-Za-z0-9_./-]+\.[A-Za-z0-9]+:\d+|[^\s`]+#[^\s`:]+:\d+|" + _LOCATOR_RE.pattern[_LOCATOR_RE.pattern.index("figma:") : -1])
    joined, alias = re.compile(names._JOINED.pattern.replace(names._WHOLE, names._WORD).replace("]++", "]+")), re.compile(r"\s+(?:as\s+)?\w+\s*$", re.IGNORECASE)
    for _ in range(25_000):
        text = "".join(chance.choices(pieces, k=chance.randint(1, 9)))
        rows = [(bool(p.search(text)) for p in (slow, _LOCATOR_RE)), ([m.span() for m in p.finditer(text)] for p in (joined, names._JOINED)),
                (" ".join(name.split()) for name in (alias.sub("", text.strip()), _without_alias(text.strip())))]
        for plain, fast in rows:
            if plain != fast:
                print("not the same:", ascii(text), plain, fast)
                return
            found += bool(plain)
    print("the same", found)


def run_apart(what: str) -> subprocess.CompletedProcess[str]:
    child = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from tests import test_patterns_end; test_patterns_end.{what}()"
    return subprocess.run([sys.executable, "-X", "utf8", "-c", child], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=LIMIT)


@ends_itself
def run_without_end() -> None:
    print("begun", flush=True)
    re.match(r"(a|a)*b", "a" * 60)


class PatternsEndTest(unittest.TestCase):
    def test_what_nobody_waits_for_ends_itself(self) -> None:
        child = f"import sys; sys.path.insert(0, {str(ROOT)!r}); from tests import test_patterns_end as t; t.LIMIT = -9; t.run_without_end()"
        done = subprocess.run([sys.executable, "-X", "utf8", "-c", child], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=120)
        self.assertEqual((done.returncode, done.stdout), (1, "begun\n"), done.stderr[-2000:])
        self.assertIn("Timeout", done.stderr)

    def test_the_repaired_pattern_finds_what_the_old_one_found(self) -> None:
        done = run_apart("compare")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertRegex(done.stdout, r"\Athe same \d{4,}\n\Z")

    def test_fast_patterns_find_what_the_plain_ones_find(self) -> None:
        done = run_apart("same_places")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertRegex(done.stdout, r"\Athe same \d{4,}\n\Z")

    def test_no_repeat_inside_a_repeat_can_cut_a_line_two_ways(self) -> None:
        done = run_apart("by_form")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertRegex(done.stdout, r"\Aread \d{3,}\n\Z")

    def test_the_rule_sees_what_runs_away(self) -> None:
        for pattern in (r"(a+)+$", r"(#+)*x", r"(?:\s*a?)*", before_0_4_1().pattern, r"(?:\w+\d)*"):
            self.assertTrue(runs_away(pattern), pattern[:40])
        for pattern in (r"(?:-[a-z]+)*", r"(?:\S+\s+)*", r"(?:a++)*", r"(?>a+)*", r"(?:[^\]]|\\.)*", r"(?:\s|\d+[.)]\s)*"):
            self.assertFalse(runs_away(pattern), pattern)

    def test_a_long_line_is_gone_over_to_its_end(self) -> None:
        try:
            done = run_apart("long_rows")
        except subprocess.TimeoutExpired as late:
            said = late.stdout.decode("utf-8", "replace") if isinstance(late.stdout, bytes) else late.stdout or ""
            self.fail(f"hung on a long line: {(said.splitlines() or ['none was begun'])[-1]}")
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertEqual(done.stdout.splitlines()[-1], "all ended")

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
    def test_a_place_is_found_behind_a_long_row(self) -> None:
        for row in ("#" * 5000, "a" * 20_000, "a." * 10_000, "#a" * 5000, ":#" * 5000, "a:" * 10_000, "figma:" * 16_667, "figma:a" * 14_286):
            self.assertIsNone(answer_schema._LOCATOR_RE.search(row), row[:4])
            self.assertTrue(answer_schema._LOCATOR_RE.search(f"{row} src/a.py:3"), row[:4])

    def test_what_is_a_place(self) -> None:
        for text in ("src/a.py:12", "..py:1", "a.py#run:12", "a#b#c:1", "##x:1", ":#x:1", "`a#가:3`", "x:y#z:2", "figma:Key/1-2", "figma:figma:/1", "figma:afigma:/1",
                     "confluence:12", "jira:AB_1-7", "unit:pay-1", "제12조"):
            self.assertTrue(answer_schema._LOCATOR_RE.search(f"see {text} there"), text)
        for text in (".py:1", "a.py", "a.py:x", "#x:1", "a#:1", "a# x:1", "a#b", "figma:/1", "figma:Key/", "jira:ab-1", "jira:A-", "제조", "10:30"):
            self.assertIsNone(answer_schema._LOCATOR_RE.search(f"see {text} there"), text)


if __name__ == "__main__":
    unittest.main()
