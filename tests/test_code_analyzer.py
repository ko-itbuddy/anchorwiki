"""Contract for every `CodeAnalyzer`, plus what the Python and regex adapters confirm."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.analyzer.regex_rules import RegexRulesAnalyzer  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.domain.pack_schema import ExtractorRule, lint_warnings  # noqa: E402
from scripts._wiring import make_code_analyzers  # noqa: E402

STORE = """\
def purge():
    pass


class Cat:
    def save(self):
        self.check()
        cls_name = len("x")

    def check(
        self,
        strict=False,
    ):
        \"\"\"Look twice.\"\"\"


class Dog(Cat):
    def save(self):
        self.check()

    async def later(self):
        def inner():
            self.save()

        inner()
"""

MAIN = """\
import json
import pkg.store
import pkg.store as st
from pkg import store
from pkg.store import purge, Cat
from .local import helper
from lib.tool import run
from twin import both


def use(obj):
    purge()
    Cat()
    pkg.store.purge()
    st.purge()
    store.purge()
    helper()
    run()
    obj.save()
    json.dumps(obj)
    both()
    send_note()
    # purge()
    text = "purge()"


def shadowed(purge):
    purge()


def rebound():
    store = object()
    store.purge()
"""

FILES = {
    "app/__init__.py": "",
    "app/main.py": MAIN,
    "app/local.py": "def helper():\n    pass\n",
    "pkg/__init__.py": "",
    "pkg/store.py": STORE,
    "src/lib/__init__.py": "",
    "src/lib/tool.py": "def run():\n    pass\n",
    "twin.py": "def both():\n    pass\n",
    "other/twin.py": "def both():\n    pass\n",
    "other/user.py": "from twin import both\n\nboth()\n",
    "broken.py": "def oops(:\n",
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=str(repo), text=True).strip()


class _Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name).resolve()
        for name, text in FILES.items():
            (cls.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (cls.repo / name).write_text(text, encoding="utf-8", newline="\n")
        _git(cls.repo, "init", "-q", "-b", "main")
        _git(cls.repo, "config", "user.name", "tester")
        _git(cls.repo, "config", "user.email", "tester@example.invalid")
        _git(cls.repo, "add", "-A")
        _git(cls.repo, "commit", "-qm", "c1")
        cls.sha = _git(cls.repo, "rev-parse", "HEAD")
        cls.analyzers = make_code_analyzers(TomlPackLoader().load(str(ROOT / "packs" / "code-repo")))

    def analyze(self, name: str, files: list[str], **settings: object):
        src = Source("app", "code", str(self.repo), "main", json.dumps(settings))
        return self.analyzers[name].analyze(src, self.sha, files)


class CodeAnalyzerContract(_Repo):
    def test_every_analyzer_keeps_the_port_contract(self) -> None:
        files = [*sorted(FILES), "missing.py"]
        for name in self.analyzers:
            with self.subTest(analyzer=name):
                results = self.analyze(name, files)
                self.assertEqual([r.path for r in results], files)
                self.assertEqual(results, self.analyze(name, files))
                qualnames = {r.path: {s.qualname for s in r.symbols} | {""} for r in results}
                for facts in results:
                    if facts.error:
                        self.assertEqual((facts.symbols, facts.refs), ((), ()))
                        continue
                    length = len(FILES[facts.path].split("\n"))
                    for item in (*facts.symbols, *facts.refs):
                        self.assertTrue(1 <= item.line <= item.line_end <= length, item)
                    for ref in facts.refs:
                        self.assertIn(ref.from_qualname, qualnames[facts.path], ref)
                        self.assertEqual(ref.target is None, bool(ref.reason), ref)
                        if ref.target:
                            self.assertIn(ref.target[1], qualnames[ref.target[0]], ref)
                self.assertTrue(results[-1].error)


class PythonAstAnalyzerTest(_Repo):
    def calls(self, path: str, **settings: object) -> dict[int, object]:
        facts = self.analyze("python", [path], **settings)[0]
        return {r.line: r.target for r in facts.refs if r.rel == "calls"}

    def test_definitions_have_full_names_and_whole_ranges(self) -> None:
        facts = self.analyze("python", ["pkg/store.py"])[0]
        spans = {s.qualname: (s.kind, s.line, s.line_end) for s in facts.symbols}
        self.assertEqual(
            sorted(spans),
            ["Cat", "Cat.check", "Cat.save", "Dog", "Dog.later", "Dog.later.inner", "Dog.save", "purge"],
        )
        self.assertEqual(spans["Cat.check"], ("function", 10, 14))
        self.assertEqual({s.qualname: s.doc for s in facts.symbols}["Cat.check"], "Look twice.")

    def test_self_calls_need_a_method_of_the_class_itself(self) -> None:
        found = self.calls("pkg/store.py")
        self.assertEqual(found[7], ("pkg/store.py", "Cat.check"))
        self.assertIsNone(found[19])  # inherited
        self.assertEqual(found[23], ("pkg/store.py", "Dog.save"))
        self.assertEqual(found[25], ("pkg/store.py", "Dog.later.inner"))
        self.assertNotIn(8, found)  # builtin

    def test_calls_through_imports_are_confirmed_and_guesses_are_not(self) -> None:
        purge = ("pkg/store.py", "purge")
        expected = {
            12: purge,  # purge()
            13: ("pkg/store.py", "Cat"),  # Cat()
            14: purge,  # pkg.store.purge()
            15: purge,  # st.purge()
            16: purge,  # store.purge()
            17: ("app/local.py", "helper"),
            18: ("src/lib/tool.py", "run"),
            19: None,  # obj.save()
            20: None,  # json.dumps(obj): not a file of this source
            21: ("twin.py", "both"),
            22: None,  # send_note() is never imported
            28: None,  # a parameter shadows the import
            33: None,  # a local rebinds the module name
        }
        self.assertEqual(self.calls("app/main.py", import_roots=["src"]), expected)
        self.assertIsNone(self.calls("app/main.py")[18])  # src/ needs import_roots

    def test_an_import_with_two_candidate_files_is_not_confirmed(self) -> None:
        self.assertEqual(self.calls("other/user.py"), {3: None})

    def test_imports_target_files_and_a_syntax_error_is_reported(self) -> None:
        main, broken = self.analyze("python", ["app/main.py", "broken.py"], import_roots=["src"])
        targets = [(r.line, r.target and r.target[0]) for r in main.refs if r.rel == "imports"]
        self.assertEqual(
            targets,
            [
                (1, None),
                (2, "pkg/store.py"),
                (3, "pkg/store.py"),
                (4, "pkg/store.py"),
                (5, "pkg/store.py"),
                (6, "app/local.py"),
                (7, "src/lib/tool.py"),
                (8, "twin.py"),
            ],
        )
        self.assertIn("SyntaxError", broken.error)


class RegexRulesAnalyzerTest(_Repo):
    def test_definitions_are_nested_and_no_reference_gets_a_target(self) -> None:
        calls = ExtractorRule("call", "code", ("*.py",), "function", r"(\w+)\(", "call", "calls")
        pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
        analyzer = RegexRulesAnalyzer(self.analyzers["rules"].vcs, (*pack.extractors, calls))
        src = Source("app", "code", str(self.repo), "main", "{}")
        facts = analyzer.analyze(src, self.sha, ["pkg/store.py"])[0]
        self.assertIn("Dog.save", {s.qualname for s in facts.symbols})
        self.assertTrue(facts.refs)
        self.assertEqual({r.target for r in facts.refs}, {None})
        self.assertEqual(lint_warnings(pack), [])
        warned = lint_warnings(dataclasses.replace(pack, extractors=(calls,)))
        self.assertEqual(len(warned), 1)
        self.assertIn("makes no connections", warned[0])


if __name__ == "__main__":
    unittest.main()
