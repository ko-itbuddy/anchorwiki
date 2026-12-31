"""The word a place gets, from code and errors alone. A guard no server can see must never leave a wrong word."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.lsp.value_tree import Unreadable, tree_of
from gungye_wiki.adapters.lsp.value_words import Fault, Reader
from tests.test_route_map import NEEDS_PARSERS


def words(language: str, file: str, code: str, name: str, errors: dict[str, str], getters: frozenset[str] | None = None) -> list[str]:
    """`errors`: marked text -> kind; each stands at every place where the text is."""
    line = code.encode("utf-8").decode("utf-8")
    faults = [Fault((0, at), (0, at + len(mark)), kind) for mark, kind in errors.items()
              for at in range(len(line)) if line.startswith(mark, at)]
    spots = [((0, at), (0, at + len(name))) for at in range(len(line)) if line.startswith(name, at)]
    return [f"{fate.word}/{fate.because}" for fate in Reader(tree_of(language, file, code), {name, *(getters or ())}, faults, getters).read(spots)]


@NEEDS_PARSERS
class TestTypeScriptWords(unittest.TestCase):
    def check(self, code: str, *expected: str, **errors: str) -> None:
        given = errors or {"o.nick": "null"}
        self.assertEqual(words("typescript", "a.ts", code, "nick", given), list(expected), code)

    def test_a_guard_the_server_cannot_see_leaves_it_unconfirmed(self) -> None:
        for code in (
            "function f(o: O) { check(o); return o.nick.trim(); }",
            "function f(o: O) { if (o.hasNick) { return o.nick.trim(); } }",
            "function f(o: O) { if (!o.hasNick) return; return o.nick.trim(); }",
            "function f(o: O) { o.fill(); return o.nick.trim(); }",
            "function f(o: O) { o = clean(o); return o.nick.trim(); }",
            "function f(all: O[]) { return all.filter(named).map(o => o.nick.trim()); }",
            "function f(all: O[]) { const some = all.filter(named); return some.map(o => o.nick.trim()); }",
            "function f(o: O) { try { return o.nick.trim(); } catch { return '-'; } }",
        ):
            self.assertTrue(all(word.startswith("unconfirmed/") for word in words("typescript", "a.ts", code, "nick", {"o.nick": "null"})), code)

    def test_a_helper_that_saw_the_value(self) -> None:
        self.check("function f(o: O) { if (blank(o.nick)) return '-'; return o.nick.trim(); }",
                   "unconfirmed/not-decided", "unconfirmed/object-used-before", **{"o.nick.trim": "null"})
        self.check("function f(o: O) { const g = () => o.nick.trim(); if (!o.nick) return ''; return g(); }",
                   "unconfirmed/object-used-before", "unconfirmed/looked-at-before")

    def test_undefined_is_not_null(self) -> None:
        self.check("function f(o: O) { if (o.nick === undefined) throw e; }", "unconfirmed/not-decided", nothing="null")
        self.check("function f(o: O) { if (o.nick == undefined) throw e; }", "refused/test", nothing="null")

    def test_a_test_counts_only_where_it_is_always_reached(self) -> None:
        self.check("function f(o: O, on: boolean) { if (on) { if (!o.nick) throw e; } }", "unconfirmed/test-not-always-reached", nothing="null")
        self.check("function f(o: O) { later(() => { if (!o.nick) throw e; }); }", "unconfirmed/test-not-always-reached", nothing="null")
        self.check("function f(all: O[]) { for (const o of all) { if (!o.nick) continue; } }", "row-left-out/test", nothing="null")
        self.check("function f(all: O[]) { all.forEach(o => { if (!o.nick) throw e; }); }", "refused/test", nothing="null")

    def test_a_condition_is_read_with_null_in_it(self) -> None:
        self.check("function f(o: O) { if (!o.nick || o.nick.length > 9) throw e; }", "refused/test", "refused/behind-a-test", nothing="null")
        self.check("function f(o: O) { if (!o.nick && o.old) throw e; }", "unconfirmed/not-decided", nothing="null")
        self.check("function f(all: O[]) { return all.filter(o => !o.nick); }", "unconfirmed/not-decided", nothing="null")
        self.check("function f(o: O) { return o.nick ? o.nick.trim() : '-'; }", "replaced/test", "replaced/behind-a-test", nothing="null")

    def test_after_a_test_a_new_value_is_not_covered(self) -> None:
        found = words("typescript", "a.ts", "function f(o: O) { if (!o.nick) throw e; o = next(); return o.nick; }", "nick", {})
        self.assertEqual((found[0], found[1].split("/")[0]), ("refused/test", "unconfirmed"))

    def test_a_local_name_carries_the_value(self) -> None:
        self.check("function f(o: O) { const n = o.nick; return n.trim(); }", "fails/null-error", **{"n.trim": "null"})
        self.check("function f(o: O) { const n = o.nick; if (n === null) return '-'; return n.trim(); }", "replaced/test", nothing="null")
        self.check("function f(o: O) { const n = o.nick; look(n); return n; }", "unconfirmed/carried-on", nothing="null")

    def test_null_in_a_calculation_is_no_failure(self) -> None:
        self.check("function f(o: O) { return o.nick * 2; }", "unconfirmed/null-in-a-calculation")

    def test_an_error_farther_on_is_kept(self) -> None:
        found = words("typescript", "a.ts", "function f(o: O) { const s = { a: o.nick }; return s.a.trim(); }", "nick", {"s.a": "null"})
        self.assertEqual(found, ["unconfirmed/not-decided", "unconfirmed/error-farther-on"])

    def test_the_same_name_in_a_function_inside_is_another_object(self) -> None:
        found = words("typescript", "a.ts", "function f(o: O, all: O[]) { if (!o.nick) throw e; return all.map(o => o.nick); }", "nick", {})
        self.assertEqual((found[0], found[1].split("/")[0]), ("refused/test", "unconfirmed"))

    def test_broken_code_is_not_read(self) -> None:
        with self.assertRaises(Unreadable):
            tree_of("typescript", "a.ts", "function f( {")
        with self.assertRaises(Unreadable):
            tree_of("typescript", "a.ts", "x = " + "(1 + " * 3000 + "1" + ")" * 3000)


@NEEDS_PARSERS
class TestPythonWords(unittest.TestCase):
    def check(self, code: str, *expected: str, **errors: str) -> None:
        """One line of code in a function; a new line is written as `;;`."""
        body = code.replace(";;", "\n    ")
        source = f"def f(o, every, e):\n    {body}\n"
        tree, found = tree_of("python", "a.py", source), []
        lines = source.split("\n")
        faults = [Fault((row, at), (row, at + len(mark)), kind) for mark, kind in errors.items()
                  for row, line in enumerate(lines) for at in range(len(line)) if line.startswith(mark, at)]
        spots = [((row, at), (row, at + 4)) for row, line in enumerate(lines) for at in range(len(line)) if line.startswith("nick", at)]
        found = [f"{fate.word}/{fate.because}" for fate in Reader(tree, {"nick"}, faults).read(spots)]
        self.assertEqual(found, list(expected), source)

    def test_direct_tests(self) -> None:
        self.check("if o.nick is None:;;    raise e;;return o.nick", "refused/test", "refused/behind-a-test")
        self.check("if not o.nick:;;    return;;return o.nick", "row-left-out/test", "row-left-out/behind-a-test")
        self.check("for o in every:;;    if o.nick == None:;;        continue;;    print(o.nick)", "row-left-out/test", "row-left-out/behind-a-test")
        self.check("return o.nick if o.nick is not None else '-'", "replaced/behind-a-test", "replaced/test")
        self.check("return o.nick or '-'", "replaced/default")

    def test_the_condition_of_a_list_runs_before_what_it_gives(self) -> None:
        self.check("return [o.nick for o in every if o.nick]", "row-left-out/behind-a-test", "row-left-out/test")
        self.check("return [o.nick.strip() for o in every if named(o)]", "unconfirmed/object-used-before", strip="null")
        self.check("return [o.nick for o in every]", "passed-on/handed-out")

    def test_a_guard_the_server_cannot_see(self) -> None:
        for code in ("check(o);;return o.nick.strip()", "with suppress(e):;;    return o.nick.strip()", "print(f'{fill(o)}');;return o.nick.strip()",
                     "if o.named:;;    return o.nick.strip()"):
            with self.assertRaises(AssertionError, msg=code):
                self.check(code, "fails/null-error", strip="null")
        self.check("return o.nick.strip()", "fails/null-error", strip="null")

    def test_a_name_given_twice_is_not_followed(self) -> None:
        self.check("n = o.nick;;n = clean(n);;return n.strip()", "unconfirmed/not-decided", "unconfirmed/error-farther-on", strip="null")
        self.check("n = o.nick;;return n.strip()", "fails/null-error", strip="null")
        self.check("if o.nick is None:;;    raise e;;o = every[0];;return o.nick", "refused/test", "unconfirmed/object-used-before")


@NEEDS_PARSERS
class TestJavaWords(unittest.TestCase):
    def check(self, method: str, *expected: str, getters: frozenset[str] = frozenset({"getNick"}), **errors: str) -> None:
        found = words("java", "A.java", f"class A {{ {method} }}", "getNick", errors or {"o.getNick()": "null"}, getters)
        self.assertEqual(found, list(expected), method)

    def test_the_false_warning_stays_unconfirmed(self) -> None:
        self.check("String f(O o) { if (o.getNick() == null) { throw e; } return o.getNick().trim(); }",
                   "refused/test", "unconfirmed/error-behind-a-test")

    def test_a_getter_that_does_more_says_nothing(self) -> None:
        self.check("String f(O o) { if (o.getNick() == null) { throw e; } return o.getNick().trim(); }",
                   "unconfirmed/getter-does-more", "unconfirmed/getter-does-more", getters=frozenset(), nothing="null")

    def test_an_optional_leaves_an_empty_value_out(self) -> None:
        self.check("Object f(Optional<O> all) { return all.map(o -> o.getNick()); }", "unconfirmed/not-decided", nothing="null")
        self.check("Object f(Stream<O> all) { return all.filter(o -> o.getNick() != null); }", "row-left-out/test", nothing="null")

    def test_a_check_of_the_object_itself(self) -> None:
        self.check("String f(O o) { check(o); return o.getNick().trim(); }", "unconfirmed/object-used-before")
        self.check("String f(O o) { return o.getNick().trim(); }", "fails/null-error")
        self.assertEqual(words("java", "A.java", "class A { String f() { check(); return nick.trim(); } }", "nick", {"nick": "null"}, frozenset()),
                         ["unconfirmed/object-used-before"])


if __name__ == "__main__":
    unittest.main()
