"""A code file is cut where the parser of its language finds a definition, and no line of it is lost."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import accept_places  # noqa: E402
from gungye_wiki.adapters.call_graph import definitions  # noqa: E402
from gungye_wiki.adapters.call_graph.definitions import defined_in, has_definitions  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import find, load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.definitions import ServerDefinitions, agreed  # noqa: E402
from gungye_wiki.adapters.lsp.installer import Installer  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.lsp.runtimes import unmet  # noqa: E402
from gungye_wiki.adapters.route_map.syntax import MissingParsers, require_parsers  # noqa: E402
from gungye_wiki.application import cut_files  # noqa: E402
from gungye_wiki.domain.chunking import RawChunk, chunk_code_symbols, stable_chunk_id  # noqa: E402
from gungye_wiki.domain.model import DriftStatus, Locator, Source  # noqa: E402
from gungye_wiki.ports.lsp import ServerFailed, ServerUse, Symbol  # noqa: E402
from scripts import build, fetch, ingest, init, promote, query, record, review  # noqa: E402
from tests.living_codec import rows_here  # noqa: E402

try:
    require_parsers()
    HAS_PARSERS = True
except MissingParsers:
    HAS_PARSERS = False


def cut(path: str, text: str) -> list[tuple[str | None, int, int]]:
    chunks = chunk_code_symbols("s", path, text, defined_in(path, text) or ())
    return [(c.locator["symbol"], c.locator["line"], c.locator["line_end"]) for c in chunks]


PYTHON = [
    ("import os\n\n\ndef a():\n    pass\n\n\nclass B:\n    def m(self):\n        pass\n", [(None, 1, 1), ("a", 4, 5), ("B", 8, 10)]),
    ('S = """\ndef not_code():\n"""\n\n\nasync def b():\n    pass\n', [(None, 1, 3), ("b", 6, 7)]),
    ("X = 1\n# why\n@cached\n@other(\n    1)\ndef c():\n    pass\nY = 2\n", [(None, 1, 1), ("c", 2, 8)]),
    ("def broken(:\n    pass\n\ndef d():\n    pass\n", [(None, 1, 5)]),
    ("\ufeffdef e():\r\n    pass\r\n", [("e", 1, 2)]),
    ("\n\n\n", []),
]
OTHERS = [
    ("A.java", "package p;\n\npublic class A {\n    int x;\n\n    /** Saves. */\n    @Deprecated\n    void save(String s) {\n    }\n\n"
              "    void save(int n) {}\n}\nclass B {}\n",
     [(None, 1, 1), ("A", 3, 4), ("A.save(String)", 6, 9), ("A.save(int)", 11, 12), ("B", 13, 13)]),
    ("a.ts", "import x from 'x';\nexport const f = () => 1;\nexport default class X {\n  m() {}\n}\nfunction g() {}\n",
     [(None, 1, 1), ("f", 2, 2), ("X", 3, 3), ("X.m", 4, 5), ("g", 6, 6)]),
    ("a.ts", "function g(a: string): void;\nfunction g(a: number): void;\nfunction g(a: any) {\n  const inner = () => a;\n}\n", [("g", 1, 5)]),
    ("a.php", "<?php\n// how\nfunction f() {}\n\nclass K {\n  #[Route('/')]\n  public function m() {}\n}\n",
     [(None, 1, 1), ("f", 2, 3), ("K", 5, 5), ("K.m", 6, 8)]),
    ("a.vue", "<template><b/></template>\n<script>\nfunction g() {}\n</script>\n", [(None, 1, 2), ("g", 3, 4)]),
    ("A.java", "class A {\n  void a( {\n}\n", [(None, 1, 3)]),
    ("a.go", "func a() {}\n\nfunc b() {}\n", [(None, 1, 3)]),
]


class Cut(unittest.TestCase):
    def test_python(self) -> None:
        for text, pieces in PYTHON:
            with self.subTest(text):
                self.assertEqual(cut("a.py", text), pieces)

    @unittest.skipUnless(HAS_PARSERS, "no parsers")
    def test_other_languages(self) -> None:
        for path, text, pieces in OTHERS:
            with self.subTest(path, text=text):
                self.assertEqual(cut(path, text), pieces)

    @unittest.skipUnless(HAS_PARSERS, "no parsers")
    def test_every_line_of_this_repository_and_its_fixtures_stands_in_one_piece(self) -> None:
        folders = [ROOT / name for name in ("gungye_wiki", "scripts", "examples", "tests/fixtures")]
        files = [f for folder in folders for f in folder.rglob("*") if f.is_file() and has_definitions(f.name)]
        self.assertGreater(len(files), 300)
        for file in files:
            text = file.read_text(encoding="utf-8")
            held = Counter(line for _, first, last in cut(file.name, text) for line in range(first, last + 1))
            lines = text.replace("\r\n", "\n").split("\n")
            wrong = [n for n, line in enumerate(lines, 1) if held[n] > 1 or line.strip() and held[n] != 1]
            self.assertEqual(wrong, [], file.relative_to(ROOT))


def servers_for(language: str) -> LocalServers | None:
    catalog, installer = load_catalog(), Installer()
    try:
        find(catalog[language], installer.home(catalog[language]))
    except ServerFailed:
        return None
    if unmet(catalog[language]):  # installed, but the Java, PHP or Node of this computer is too old to run it
        return None
    return LocalServers()


@unittest.skipUnless(HAS_PARSERS, "no parsers")
class Servers(unittest.TestCase):
    """The language server decides which definitions there are, and a computer without one cuts the same."""

    def test_server_and_parser_find_the_same(self) -> None:
        own = {f"{at}/{path}": text for at, (path, text, _) in enumerate(OTHERS)}
        fixtures = {f.relative_to(ROOT).as_posix(): f.read_text(encoding="utf-8")
                    for folder in ("tests/fixtures", "examples") for f in (ROOT / folder).rglob("*") if f.is_file() and has_definitions(f.name)}
        for language, suffixes in (("java", (".java",)), ("php", (".php",)), ("typescript", (".ts", ".tsx", ".js", ".vue"))):
            with self.subTest(language):
                if (servers := servers_for(language)) is None:
                    self.skipTest(f"the {language} server is not installed, or cannot run here")
                files = {path: text for path, text in {**own, **fixtures}.items() if path.endswith(suffixes)}
                read = {path: defined_in(path, text) for path, text in files.items()}
                with closing(servers):
                    found, told = ServerDefinitions(servers).check("s", files, read)
                    self.assertEqual([(u.state, u.asked) for u in servers.uses()], [("used", sum(d is not None for d in read.values()))])
                self.assertEqual((found, told), (read, []))

    def test_where_they_differ_the_server_counts_and_it_is_told(self) -> None:
        text = "class A {}\nfunction f() {}\nX.g = function () {};\nrun(() => 1);\n"
        symbols = (Symbol("A", 5, 0, 0), Symbol("g", 12, 2, 2), Symbol("run() callback", 12, 3, 3))
        found, refused, more = agreed("a.ts", text, defined_in("a.ts", text) or (), symbols)
        self.assertEqual([d.name for d in found if d.piece], ["A", "g"])
        self.assertEqual((refused, more), (["f"], ["g"]))

    def test_a_missing_or_failing_server_leaves_what_the_parser_read(self) -> None:
        files = {"a.ts": "function f() {}\n"}
        read = {"a.ts": defined_in("a.ts", files["a.ts"])}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict("os.environ", {"PATH": ""}), \
                closing(LocalServers(installer=Installer(Path(home)))) as servers:
            found, told = ServerDefinitions(servers).check("s", files, read)
        self.assertEqual(found, read)
        self.assertIn("read by the parser alone", " ".join(told))
        server = mock.Mock(**{"symbols.side_effect": ServerFailed("stopped")})
        servers = mock.Mock(**{"open.return_value": server, "left_out.return_value": {}, "uses.side_effect": [
            [], [ServerUse("s", "typescript", "typescript", "1", "failed", "stopped")]]})
        found, told = ServerDefinitions(servers).check("s", files, read)
        self.assertEqual((found, len(told)), (read, 1))
        servers.done.assert_called_once_with(server)

    def test_a_server_that_is_not_ready_and_names_nothing_takes_no_definition_away(self) -> None:
        files = {"a.ts": "function f() {}\n", "b.ts": "function g() {}\n", "empty.ts": "run();\n"}
        read = {path: defined_in(path, text) for path, text in files.items()}
        server = mock.Mock(**{"symbols.side_effect": lambda name: (Symbol("g", 12, 0, 0),) if name == "b.ts" else ()})
        servers = mock.Mock(**{"open.return_value": server, "left_out.return_value": {}, "uses.return_value": []})
        found, told = ServerDefinitions(servers).check("s", files, read)
        self.assertEqual(found, read)
        self.assertEqual(told, ["s: the typescript language server names nothing in 1 file(s) that declare something; read by the parser alone: a.ts"])


def git(folder: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    return subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True, text=True).stdout.strip()


class Drifts(unittest.TestCase):
    """The function around a cited line, asked of the parser."""

    def setUp(self) -> None:
        self.code = Path(self.enterContext(tempfile.TemporaryDirectory()))
        git(self.code, "init", "-qb", "main")
        self.source = Source(name="s", kind="code", location=str(self.code), main_branch="main", settings_json="{}")

    def commit(self, path: str, text: str) -> None:
        (self.code / path).write_text(text, encoding="utf-8")
        git(self.code, "add", ".")
        git(self.code, "commit", "-qm", "x")

    def drift(self, path: str, before: str, now: str, line: int, symbol: str = "") -> DriftStatus:
        self.commit(path, before)
        place = Locator("code", {"path": path, "line": line, "line_end": line, **({"symbol": symbol} if symbol else {})})
        anchor = CodeEvidenceAdapter().anchor(self.source, place)
        self.commit(path, now)
        self.last = CodeEvidenceAdapter().is_current(self.source, place, anchor)
        return self.last.status

    @unittest.skipUnless(HAS_PARSERS, "no parsers")
    def test_the_same_line_counts_in_the_same_function_only(self) -> None:
        java = "public class A {\n  int a() {\n    return 1;\n  }\n}\n"
        self.assertEqual(self.drift("A.java", java, "import x.Y;\n" + java, 3, "A.a()"), DriftStatus.MOVED)
        self.assertEqual(self.drift("A.java", java, java.replace(" a()", " b()"), 3), DriftStatus.CHANGED)
        self.assertEqual(self.drift("A.java", java, java.replace(" a()", " b()"), 3, "A.a()"), DriftStatus.GONE)

    def test_a_file_that_no_parser_reads_is_compared_by_what_stands_around_the_line(self) -> None:
        go = "func a() {\n\treturn 1\n}\n"
        self.assertEqual(self.drift("a.go", go, "// new\n" + go, 2), DriftStatus.MOVED)
        self.assertEqual(self.drift("a.go", go, go.replace("a()", "b()"), 2), DriftStatus.CHANGED)

    def test_a_name_in_a_string_is_no_function(self) -> None:
        self.assertEqual(self.drift("a.py", "def f():\n    return 1\n", 'S = """\ndef f():\n    return 1\n"""\n', 2, "f"), DriftStatus.GONE)

    def test_without_the_parsers_it_says_what_to_install(self) -> None:
        java = "class A {\n  int a() {\n    return 1;\n  }\n}\n"
        with mock.patch.object(definitions, "parse_code", side_effect=MissingParsers("run with `uv run --extra map`")):
            self.assertEqual(self.drift("A.java", java, java + "class B {}\n", 3, "A.a()"), DriftStatus.SAME)
            self.assertEqual(self.drift("A.java", java, "import x.Y;\n" + java, 3, "A.a()"), DriftStatus.UNCHECKED)
            self.assertIn("--extra map", self.last.detail)


SHOP = '''import os


def first():
    return 1


@cached
def second():
    return 2


async def third():
    return 3
'''
# What a wiki holds that was filled by cutting at each line that begins with `def` or `class`.
CUT_BEFORE = [("first", 4, 8), ("second", 9, 10), ("third", 13, 14)]


def _as_before(source: str, path: str, text: str, defined: object) -> list[RawChunk]:
    lines = text.split("\n")
    found = []
    for symbol, first, last in CUT_BEFORE:
        body = "\n".join(lines[first - 1 : last])
        place = {"path": path, "line": first, "line_end": last, "symbol": symbol}
        found.append(RawChunk(stable_chunk_id(source, f"{path}:{symbol}", body), place, None, body))
    return found


class FilledBefore(unittest.TestCase):
    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.code = home / "kb", home / "code"
        self.code.mkdir()
        git(self.code, "init", "-qb", "main")
        (self.code / "shop.py").write_text(SHOP, encoding="utf-8")
        git(self.code, "add", ".")
        git(self.code, "commit", "-qm", "x")
        accept_places(self, self.kb, self.code)
        self.run_ok(init, "--pack", "packs/code-repo")
        source = {"name": "shop", "kind": "code", "location": str(self.code), "main_branch": "main", "settings_json": "{}"}
        self.run_ok(record, "source", "--json", json.dumps(source))
        self.run_ok(fetch)
        with mock.patch.object(cut_files, "chunk_code_symbols", _as_before):
            self.run_ok(ingest)

    def run_ok(self, command, *args: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, (command.__name__, args, out.getvalue(), err.getvalue()))
        return out.getvalue()

    def rows(self):
        return rows_here(self.kb)

    def piece(self, symbol: str | None) -> dict:
        return next(c for c in self.rows().table("chunk") if json.loads(c["locator_json"])["symbol"] == symbol)

    def test_evidence_links_and_reviewed_passages_stay(self) -> None:
        old = self.piece("second")
        node = {"id": "shop:shop.py::second", "type": "function", "label": "second", "summary": "gives two", "origin": "owner",
                "attrs_json": json.dumps({"path": "shop.py", "symbol": "second"}), "confidence": "heuristic"}
        place = {"source": "shop", "kind": "code", "locator_json": old["locator_json"], "anchor_json": old["anchor_json"]}
        self.run_ok(record, "node", "--json", json.dumps(node), "--evidence", json.dumps(place))
        reviewed = self.piece("first")
        for piece in (old, reviewed):
            link = {"chunk_id": piece["chunk_id"], "node_id": node["id"], "origin": "agent", "confidence": "heuristic"}
            args = ("--evidence", json.dumps(place)) if piece is reviewed else ()
            self.run_ok(record, "chunk_node", "--json", json.dumps(link), *args)
        before = self.rows()
        self.run_ok(build)
        self.run_ok(ingest)
        after = self.rows()

        for table in ("node", "evidence", "review"):
            self.assertEqual(after.table(table), before.table(table), table)
        self.assertIn(reviewed["chunk_id"], {c["chunk_id"] for c in after.table("chunk")})
        self.assertNotIn(old["chunk_id"], {c["chunk_id"] for c in after.table("chunk")})
        self.assertIn("@cached\ndef second", self.piece("second")["text"])
        self.assertEqual({(cn["chunk_id"], cn["node_id"]) for cn in after.table("chunk_node")},
                         {(self.piece("second")["chunk_id"], node["id"]), (reviewed["chunk_id"], node["id"])})
        self.run_ok(build)
        said = self.run_ok(query, "second")
        self.assertIn("shop:shop.py::second (function)", said)
        self.assertIn("> def second():", said)

    def test_missing_parsers_keep_the_pieces_and_say_what_to_install(self) -> None:
        before = self.rows()
        out = io.StringIO()
        with mock.patch.object(definitions, "parse_code", side_effect=MissingParsers("run with `uv run --extra map`")), \
                redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(ingest.main(["--kb", str(self.kb)]), 1)
        self.assertIn("uv run --extra map", out.getvalue())
        self.assertEqual({c["chunk_id"] for c in self.rows().table("chunk")}, {c["chunk_id"] for c in before.table("chunk")})


if __name__ == "__main__":
    unittest.main()
