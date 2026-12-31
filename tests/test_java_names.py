"""A Java method carries the types of its parameters in its name, and every name is cut at the right places."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.call_graph.java_parameters import java_types  # noqa: E402
from gungye_wiki.adapters.route_map.syntax import parse, walk  # noqa: E402
from gungye_wiki.domain.qualified_name import around, id_without_types, last, meant, parts, types_of, without_types  # noqa: E402

METHODS = ("method_declaration", "constructor_declaration", "compact_constructor_declaration")


def types(inside: str, head: str = "class A") -> list[str]:
    return [java_types(n) for n in walk(parse("java", f"{head} {{ {inside} }}")) if n.type in METHODS]


class Types(unittest.TestCase):
    def test_what_is_written_and_what_stands_in_the_name(self) -> None:
        for written, wanted in {
            "": "()", "String text": "(String)", "final String t": "(String)", "@NotNull String t": "(String)", "java.lang.String t": "(String)",
            "List<Order> a": "(List)", "java.util.List<? extends Row> a": "(List)", "int[] a": "(int[])", "int a[]": "(int[])", "int... a": "(int[])",
            "int[][] a": "(int[][])", "Map.Entry<K,V> e": "(Entry)", "int a, String b": "(int,String)", "java.sql.Date d, Date e": "(java.sql.Date,Date)",
            "Map<String, List<int[]>> m": "(Map)", "String... a": "(String[])",
        }.items():
            with self.subTest(written):
                self.assertEqual(types(f"void f({written}) {{}}"), [wanted])

    def test_a_letter_for_a_type_is_what_it_is_bound_to(self) -> None:
        self.assertEqual(types("<T> void f(T a) {} <T extends Coin> void g(T a) {} <T extends a.Coin & B> void h(T[] a) {}"), ["(Object)", "(Coin)", "(Coin[])"])
        self.assertEqual(types("void f(T a) {} class B { void g(T a) {} <T> void h(T a) {} }", "class A<T extends Coin>"), ["(Coin)", "(Coin)", "(Object)"])

    def test_constructors(self) -> None:
        self.assertEqual(types("A(int a) {}"), ["(int)"])
        self.assertEqual(types("Price { }", "record Price(int cents, String of)"), ["(int,String)"])

    def test_a_long_list_is_cut_and_stays_apart(self) -> None:
        long = ", ".join(f"VeryLongTypeName{n} a{n}" for n in range(9))
        one, two = types(f"void f({long}) {{}} void f({long}, int z) {{}}")
        self.assertRegex(one, r"^\(VeryLongTypeName0,.*,\+\d~[0-9a-f]{8}\)$")
        self.assertNotEqual(one, two)
        self.assertLessEqual(len(one), 82)


class Names(unittest.TestCase):
    def test_a_name_is_cut_outside_the_brackets_only(self) -> None:
        name = "Shop.of(java.sql.Date,int[]).inner"
        self.assertEqual(parts(name), ["Shop", "of(java.sql.Date,int[])", "inner"])
        self.assertEqual((without_types(name), around(name), last(name), types_of(name)), ("Shop.of.inner", "Shop.of(java.sql.Date,int[])", "inner", None))
        self.assertEqual((last("Shop.of(int)"), types_of("Shop.of(int)"), types_of("Shop.of()"), around("of(int)")), ("of", "(int)", "()", ""))
        self.assertEqual((parts(""), without_types("f"), last("a.b")), ([""], "f", "b"))

    def test_brackets_in_a_path_stay(self) -> None:
        self.assertEqual(id_without_types("fn.web/app/(shop)/page.tsx::Page"), "fn.web/app/(shop)/page.tsx::Page")
        self.assertEqual(id_without_types("fn.s/app/(shop)/P.java::P.of(int)"), "fn.s/app/(shop)/P.java::P.of")
        self.assertEqual(id_without_types("mod.web/app/(shop)/page.tsx"), "mod.web/app/(shop)/page.tsx")

    def test_what_a_person_can_mean(self) -> None:
        known = ["fn.s/P.java::P.of(int)", "fn.s/P.java::P.of(String)", "fn.s/P.java::P.to(int)", "fn.s/p.py::to"]
        self.assertEqual(meant("fn.s/P.java::P.to", known), ["fn.s/P.java::P.to(int)"])
        self.assertEqual(meant("fn.s/P.java::P.of", known), ["fn.s/P.java::P.of(String)", "fn.s/P.java::P.of(int)"])
        self.assertEqual(meant("fn.s/P.java::P.of(int)", known), ["fn.s/P.java::P.of(int)"])
        self.assertEqual(meant("fn.s/P.java::P.of(long)", known), [], "other types mean another function")
        self.assertEqual(meant("fn.s/p.py::to", known), ["fn.s/p.py::to"])


if __name__ == "__main__":
    unittest.main()
