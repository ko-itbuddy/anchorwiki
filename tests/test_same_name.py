"""Several definitions of one name in a file are one item: the answer has to say so."""

from __future__ import annotations

import json
import shutil
import unittest
from importlib.util import find_spec
from unittest import mock

from gungye_wiki.adapters.call_graph import definitions
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
from gungye_wiki.adapters.route_map.syntax import MissingParsers
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.same_name import describe_definitions
from tests.test_fresh_read import GitKBCase, commit_push
from tests.hashes import read_of  # noqa: E402
from tests.effort import grows_with_the_size_only  # noqa: E402

POM = (
    "<project><artifactId>shop</artifactId><dependencies><dependency><groupId>org.springframework.boot</groupId>"
    "<artifactId>spring-boot-starter-web</artifactId></dependency></dependencies></project>"
)
PRICE = """package shop;
public class Price {
    public Price() { single(); }

    public Price(int start) { single(); }

    public int of(int amount) {
        return amount + half();
    }

    public int of(String code) {
        return single();
    }

    public int single() {
        return 1;
    }

    public int cut(int part) { return part; }

    public int cut(String code) { return 2; }

    public int half() { return 1; }
}
"""
CALLER = """package shop;
public class {name} {{
    public int run(Price price) {{
        return price.of({given}) + price.single();
    }}
}}
"""
TWICE = "def of(a):\n    return a\n\n\ndef of(b, c):\n    return b\n\n\ndef once():\n    return of(1, 2)\n"
TS = """export class Tax {
  of(amount: number): number;
  of(code: string): number;
  of(value: number | string): number {
    return one();
  }
}
export function rate(code: number): number;
export function rate(code: string): number;
export function rate(code: unknown): number {
  return one();
}
export function one(): number {
  return 1;
}
"""
PRICE_ID = "fn.app/src/main/java/shop/Price.java::Price"
SAYS = "2 definitions of this name in this file: lines 7, 11; callers of all of them are listed together"


class TestWords(unittest.TestCase):
    def test_only_a_name_with_several_is_described(self) -> None:
        self.assertEqual(describe_definitions([3]), "")
        self.assertEqual(describe_definitions([3, 3]), "")
        self.assertEqual(describe_definitions([11, 7]), SAYS)
        self.assertIn("13 definitions of this name in this file: lines 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 3 more;", describe_definitions(range(1, 14)))


@unittest.skipUnless(find_spec("tree_sitter"), "needs the parsers of the map")
class TestAnswers(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        java = "code/src/main/java/shop/"
        commit_push(self.author, {
            "code/pom.xml": POM, java + "Price.java": PRICE, "code/twice.py": TWICE, "code/tax.ts": TS,
            "code/package.json": '{"name": "shop"}',
            java + "ByAmount.java": CALLER.format(name="ByAmount", given="3"),
            java + "ByCode.java": CALLER.format(name="ByCode", given='"spring"'),
        }, "shop")
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8") + '\n[fallback_ok]\napp = "trial"\n', encoding="utf-8")
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        self.ok("fetch")
        self.ok("extract")

    def draw(self) -> None:
        self.ok("map", "--servers", "off")
        self.ok("build")

    def dumps(self) -> dict[str, bytes]:
        return {f.name: f.read_bytes() for f in (self.kb / "dumps").iterdir()}

    def ask(self, name: str) -> dict[str, str]:
        """node id -> what the answer says about its definitions, at the item and at every relation that ends there."""
        question = f"who calls {name}"
        facts = json.loads(self.ok("answer", question, "--format", "json"))
        said = {n["id"]: n.get("several_definitions", "") for n in facts["facts"]}
        self.edges = [(e["src"], e["rel"], e["dst"], e.get("several_definitions", "")) for e in facts["edges"]]
        for _, _, dst, words in self.edges:
            self.assertEqual(said.setdefault(dst, words), words)
        self.text, self.found = self.ok("answer", question), self.ok("query", question)
        return said

    def overloads(self, name: str) -> dict[str, str]:
        """Parameters -> what is said, of every method of Price that `Price.<name>` finds."""
        head = f"{PRICE_ID}.{name}("
        return {"(" + k.removeprefix(head): words for k, words in self.ask(f"Price.{name}").items() if k.startswith(head)}

    def test_python_says_it_at_the_item_and_at_each_relation(self) -> None:
        self.ok("build")
        words = SAYS.replace("7, 11", "1, 5")
        said = self.ask("of in twice.py")
        self.assertEqual((said["fn.app/twice.py::of"], said["fn.app/twice.py::once"]), (words, ""))
        self.assertIn(("fn.app/twice.py::once", "calls", "fn.app/twice.py::of", words), self.edges)
        self.assertIn(words, next(x for x in self.text.splitlines() if "--`calls`--> `fn.app/twice.py::of`" in x))
        self.assertIn(words, next(x for x in self.text.splitlines() if x.startswith("| ") and "`fn.app/twice.py::of`" in x))
        self.assertIn(words, next(x for x in self.found.splitlines() if "fn.app/twice.py::of (" in x))
        self.assertNotIn("definitions of", next(x for x in self.found.splitlines() if "fn.app/twice.py::once (" in x))

    def test_java_methods_constructors_and_typescript(self) -> None:
        self.draw()
        price = PRICE_ID
        self.assertEqual(self.overloads("of"), {"(int)": "", "(String)": ""})  # a row each, named by its types
        self.assertEqual(self.ask("Price.single")[price + ".single()"], "")
        self.assertEqual(self.overloads("Price"), {"()": "", "(int)": ""})
        self.assertEqual(self.ask("Tax.of")["fn.app/tax.ts::Tax.of"], "")  # signatures and one body
        self.assertEqual(self.ask("rate in tax.ts")["fn.app/tax.ts::rate"], "")  # signatures and one body

    def test_a_file_of_a_commit_that_cannot_be_read_is_counted(self) -> None:
        src = Source("app", "code", str(self.user / "code"), "main")
        adapter = CodeEvidenceAdapter()
        head = adapter.vcs.head(src)
        self.assertEqual(adapter.definitions(src, head, ["gone.py", "a.txt"]), {"gone.py": {}, "a.txt": {}})
        self.assertEqual(adapter.definitions(src, "0" * 40, ["twice.py", "a.txt"]), {"twice.py": None, "a.txt": {}})

    def test_the_answer_counts_what_nobody_could_look_into(self) -> None:
        self.ok("build")
        shutil.move(self.user, self.tmp / "away")
        for script, words in (("answer", "파일 2개에서 확인하지 못했습니다"), ("query", "not checked in 2 file(s): whether a name has several definitions")):
            self.assertIn(words, self.ok(script, "who calls of in twice.py", "--include-stale"))

    def test_nothing_is_stored_and_reviewed_rows_stay(self) -> None:
        self.draw()
        for name, verdict in ((".of(int)", "pass"), (".Price(int)", "refuted")):
            self.ok("review", "add", "--row-key", f"node:{PRICE_ID}{name}", *read_of(self.kb, f"node:{PRICE_ID}{name}"), "--verdict", verdict, "--reason", "read")
        self.ok("promote", f"node:{PRICE_ID}.of(int)")
        before = self.dumps()
        self.draw()
        self.assertEqual(self.overloads("of"), {"(int)": "", "(String)": ""})
        self.assertEqual(self.overloads("Price"), {"()": ""})
        self.assertEqual(self.ask("of in twice.py")["fn.app/twice.py::of"], SAYS.replace("7, 11", "1, 5"))  # said, not stored
        self.ok("map", "--servers", "off", "--full")
        self.assertEqual(self.dumps(), before)
        self.assertFalse([n for n, data in before.items() if b"definitions of this name" in data])

    def test_a_definition_that_came_or_went(self) -> None:
        self.draw()
        for text, found in ((PRICE.replace("package shop;", "package shop;\n"), {"(int)": "", "(String)": ""}),
                            (PRICE.replace("int of(int", "int off(int"), {"(String)": ""})):
            commit_push(self.author, {"code/src/main/java/shop/Price.java": text}, "changed")
            self.ok("fetch")
            self.draw()
            self.assertEqual(self.overloads("of"), found)
        for text, words in (("\n" + TWICE, SAYS.replace("7, 11", "2, 6")), (TWICE.replace("def of(b, c)", "def other(b, c)"), "")):
            commit_push(self.author, {"code/twice.py": text}, "changed")
            self.ok("fetch")
            self.draw()
            self.assertEqual(self.ask("of in twice.py")["fn.app/twice.py::of"], words)


class TestReading(unittest.TestCase):
    def test_a_missing_parser_is_no_answer(self) -> None:
        with mock.patch.object(definitions, "parse_code", side_effect=MissingParsers("none")):
            self.assertIsNone(definitions.definitions_in("a/Price.java", PRICE))

    def test_a_file_that_would_take_long_is_not_read(self) -> None:
        for path, text in {
            "a.py": "if a: pass\n" + "elif a: pass\n" * 15_000, "b.py": "x=" + "-" * 9_000, "c.py": "a = 1\n" * 40_000, "d.py": "x=a" + ".b()" * 3_000,
            "A.java": "class A{" * 20_000 + "}" * 20_000, "B.java": "class A{" * 101 + "}" * 101,
            "a.vue": "<script>" * 20_000, "b.vue": "<SCRIPT " * 21,
        }.items():
            with self.subTest(path):
                self.assertIsNone(definitions.definitions_in(path, text))
        self.assertEqual(len(definitions.definitions_in("A.java", "class A{" * 90 + "}" * 90)), 90)

    def test_names_within_names_are_not_read_without_end_when_comments_and_strings_hide_the_brackets(self) -> None:
        for path, start, begin in (
            ("A.java", "class A{/*}*/", ""), ("A.java", "class A{//}\n", ""), ("A.java", 'class A{String s="}";', ""),
            ("a.ts", "function a(){/*}*/", ""), ("a.ts", "function a(){`}`;", ""), ("a.php", "function a(){#}\n", "<?php "),
        ):
            with self.subTest(path=path, start=start):
                grows_with_the_size_only(self, lambda size: definitions.definitions_in(path, begin + start * size + "}" * size), 9)
                self.assertIsNone(definitions.definitions_in(path, begin + start * 101 + "}" * 101))  # past the depth that is read
                self.assertEqual(len(definitions.definitions_in(path, begin + start * 90 + "}" * 90)), 90)

    def test_a_line_without_a_body(self) -> None:
        both = "abstract class Tax {\n  abstract int of(int a);\n  int of(String b) { return 1; }\n}\n"
        found = definitions.definitions_in("Tax.java", both)
        self.assertEqual({k: v for k, v in found.items() if k[0] == "function"},
                         {("function", "Tax.of(int)"): (2,), ("function", "Tax.of(String)"): (3,)})
        only = "export interface Tax {\n  of(a: number): number;\n  of(b: string): number;\n}\n"
        self.assertEqual(definitions.definitions_in("tax.ts", only)[("function", "Tax.of")], (2, 3))
        self.assertEqual(definitions.definitions_in("tax.vue", f"<script lang=\"ts\">\n{TS}</script>\n")[("function", "Tax.of")], (5,))

    def test_a_broken_file_and_an_unknown_kind_hold_nothing(self) -> None:
        self.assertEqual(definitions.definitions_in("a.py", "def ("), {})
        self.assertEqual([definitions.has_definitions(p) for p in ("a.py", "b.blade.php", "c.kt", "d.vue")], [True, False, False, True])

    def test_reasons_and_no_size_limit_option(self) -> None:
        large_py = "a = 1\n" * 40_000 + "def tail():\n    return 1\n"
        self.assertEqual(definitions.definitions_with_reason("big.py", large_py), (None, "too_large"))
        found, reason = definitions.definitions_with_reason("big.py", large_py, limit=False)
        self.assertEqual(reason, "")
        self.assertIn(("function", "tail"), found or {})
        self.assertEqual(definitions.definitions_with_reason("deep.java", "class A{" * 101 + "}" * 101), (None, "too_deep"))
        self.assertEqual(definitions.definitions_with_reason("many.vue", "<script>" * 21), (None, "too_many_scripts"))
        with mock.patch.object(definitions, "parse_code", side_effect=MissingParsers("none")):
            self.assertEqual(definitions.definitions_with_reason("a.java", PRICE), (None, "missing_parser"))

    def test_follow_renames_checks_duplicates_in_large_file(self) -> None:
        from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
        from gungye_wiki.application.follow_renames_uc import _several
        from gungye_wiki.domain.model import Source

        seen_limits: list[bool] = []

        class FakeAdapter(CodeEvidenceAdapter):
            def __init__(self) -> None:
                pass

            def definitions(self, src, commit: str, paths: list[str], *, limit: bool = True):
                seen_limits.append(limit)
                return {p: {("function", "dup"): (1, 200)} for p in paths}

        src = Source(name="app", kind="code", location="/tmp/app")
        ev = {"source": "app", "kind": "code", "locator_json": '{"path": "big.py"}', "anchor_json": '{"commit": "abc"}'}
        self.assertTrue(_several(FakeAdapter(), {"app": src}, ev, "dup"))
        self.assertEqual(seen_limits, [False])


if __name__ == "__main__":
    unittest.main()
