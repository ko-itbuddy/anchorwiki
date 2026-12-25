"""The word a place gets, from code and errors alone. A guard no server can see must never leave a wrong word."""

from __future__ import annotations

import unittest

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.lsp.value_tree import Unreadable, tree_of
from kagkit.adapters.lsp.value_words import Fault, Reader
from tests.test_route_map import NEEDS_PARSERS


def words(language: str, file: str, code: str, name: str, errors: dict[str, str]) -> list[str]:
    """`errors`: marked text -> kind; each stands at every place where the text is."""
    line = code.encode("utf-8").decode("utf-8")
    faults = [Fault((0, at), (0, at + len(mark)), kind) for mark, kind in errors.items()
              for at in range(len(line)) if line.startswith(mark, at)]
    spots = [((0, at), (0, at + len(name))) for at in range(len(line)) if line.startswith(name, at)]
    return [f"{fate.word}/{fate.because}" for fate in Reader(tree_of(language, file, code), name, faults).read(spots)]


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

    def test_broken_code_is_not_read(self) -> None:
        with self.assertRaises(Unreadable):
            tree_of("typescript", "a.ts", "function f( {")
        with self.assertRaises(Unreadable):
            tree_of("typescript", "a.ts", "x = " + "(1 + " * 3000 + "1" + ")" * 3000)


if __name__ == "__main__":
    unittest.main()
