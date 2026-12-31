"""Layer boundary tests (AST import check + empty layer failure)."""

from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.domain.layer_rules import (  # noqa: E402
    REQUIRED_LAYERS,
    check_all_layers,
    check_module_imports,
)


LONG = 100
# The functions that are still longer. A line leaves this list, or its number goes down; none is added.
LEFT_LONG: dict[str, int] = {}

# The calls that would read or write the whole knowledge base through the codec, outside the adapters. A file takes rows from
# `codec.look` and `codec.change` instead.
WHOLE_CALLS = ("read", "load", "write")

# What reads or writes single lines as the formats before `sqldump-6` have them, and who may take it from them outside the codec.
# A new one would not know the format of the wiki: it takes `codec/lines.row_of_line` or the reader of the format.
LINE_NAMES = ("parse_line", "_encoded", "_lines", "columns_of")
LINE_HOMES = {"gungye_wiki.adapters.codec.sqldump": "sqldump", "gungye_wiki.adapters.store.dump_lines": "dump_lines"}
LINE_READERS = {
    "gungye_wiki/adapters/git_merge.py": "writes the joined rows of the formats before sqldump-6; _lines only splits at a newline",
    "gungye_wiki/adapters/store/import_files.py": "lines of refused rows in the formats before sqldump-6, which never come here",
    "gungye_wiki/adapters/store/made_anew.py": "columns and deletion lines of the formats before sqldump-6; _lines only splits at a newline",
}


def _takes_single_lines(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module in LINE_HOMES and any(a.name in LINE_NAMES for a in node.names):
            return True
        if isinstance(node, ast.Attribute) and node.attr in LINE_NAMES and isinstance(node.value, ast.Name) and node.value.id in LINE_HOMES.values():
            return True
    return False


# How a statement begins. The words of a statement stand in a string; a message that only names one does not begin with it, or stands below.
STATEMENTS = {
    "SELECT": None, "PRAGMA": None, "WITH": None, "SAVEPOINT": None, "UPDATE": None, "ATTACH": None,
    "INSERT": {"INTO", "OR"}, "REPLACE": {"INTO"}, "DELETE": {"FROM"}, "BEGIN": {"IMMEDIATE", "EXCLUSIVE", "DEFERRED"},
    "CREATE": {"TABLE", "INDEX", "UNIQUE", "VIEW", "TRIGGER", "VIRTUAL", "TEMP"}, "DROP": {"TABLE", "INDEX", "VIEW", "TRIGGER"}, "ALTER": {"TABLE"},
}
# Texts that show or name the SQL of others. None of them is run by us.
SQL_OF_OTHERS = {
    ("gungye_wiki/application/db_schema_uc.py", "CREATE TABLE"),  # a gap in a file of definitions is called by it
}


def _statements(source: str) -> list[str]:
    """The strings of a module that hold a statement at the start of a line, without its descriptions. `{}` stands for what is filled in."""
    tree = ast.parse(source)
    aside = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    aside |= {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in ast.walk(node) if part is not node}
    found = []
    for node in ast.walk(tree):
        if id(node) in aside or not isinstance(node, (ast.Constant, ast.JoinedStr)):
            continue
        parts = node.values if isinstance(node, ast.JoinedStr) else [node]
        text = "".join(str(part.value) if isinstance(part, ast.Constant) else "{}" for part in parts if not isinstance(part, ast.Constant) or isinstance(part.value, str))
        for line in text.splitlines():
            first, second = (*line.split(maxsplit=2), "", "")[:2]
            followers = STATEMENTS.get(first)
            if first in STATEMENTS and second and (followers is None or second in followers):
                found.append(" ".join(text.split()))
                break
    return found


def _long_functions() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted([*(ROOT / "gungye_wiki").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.end_lineno is None:
                continue
            length = node.end_lineno - node.lineno + 1
            if length > LONG:
                name = f"{path.relative_to(ROOT).as_posix()}:{node.name}"
                found[name] = max(found.get(name, 0), length)
    return found


def _whole_calls(source: str) -> int:
    """How often a codec is asked for all rows or given them: a call of one of WHOLE_CALLS on a name with `codec` in it."""
    return sum(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WHOLE_CALLS
               and "codec" in ast.unparse(node.func.value) for node in ast.walk(ast.parse(source)))


# What Peewee offers to write one row at a time, or to put a new row in the place of an old one, which loses its uid.
ROW_BY_ROW = frozenset({"save", "create", "get_or_create", "replace_many", "on_conflict_replace", "bulk_create", "bulk_update", "on_conflict_ignore"})


def _row_by_row(source: str) -> list[str]:
    """The calls of `ROW_BY_ROW` in a file that imports Peewee."""
    tree = ast.parse(source)
    names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    if not any(name.split(".")[0] in ("peewee", "playhouse") for name in names):
        return []
    return sorted(node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in ROW_BY_ROW)


class TestLayers(unittest.TestCase):
    def test_native_sources_have_no_io(self) -> None:
        sources = sorted((ROOT / "rust" / "gungye_wiki_rs" / "src").rglob("*.rs"))
        self.assertTrue(sources)
        forbidden = re.compile(r"\b(?:fs|net|process|env)\b")
        for source in sources:
            with self.subTest(source=source.name):
                self.assertIsNone(forbidden.search(source.read_text(encoding="utf-8")))

    def test_repo_layers_have_no_violations(self) -> None:
        fs = LocalFS(ROOT)
        sources = fs.load_layer_sources()
        violations = check_all_layers(sources)
        self.assertEqual(
            violations,
            [],
            msg="layer violations:\n" + "\n".join(v.format() for v in violations),
        )

    def test_only_accelerator_modules_import_rust_extension(self) -> None:
        cases = (
            ("domain", "_rust_accel.py", True),
            ("domain", "other.py", False),
            ("adapters", "codec/sqldump6_accel.py", True),
            ("adapters", "codec/other.py", False),
            ("adapters", "sqldump6_accel.py", False),
            ("ports", "other.py", False),
            ("application", "other.py", False),
            ("scripts", "other.py", False),
        )
        for layer, module, allowed in cases:
            with self.subTest(layer=layer, module=module):
                violations = check_module_imports(layer, module, "import gungye_wiki_rs\n")
                self.assertEqual([v.imported for v in violations], [] if allowed else ["gungye_wiki_rs"])

    def test_only_domain_imports_private_domain_modules(self) -> None:
        target = "gungye_wiki.domain._rust_accel"
        for layer in REQUIRED_LAYERS:
            for source in (
                f"import {target}\n",
                f"from {target} import sha256_text\n",
                "from gungye_wiki.domain import text_hash, _rust_accel as accel\n",
            ):
                with self.subTest(layer=layer, source=source):
                    violations = check_module_imports(layer, "foo.py", source)
                    self.assertEqual([v.imported for v in violations], [] if layer == "domain" else [target])

    def test_adapters_cannot_import_private_domain_modules_relatively(self) -> None:
        cases = (
            ("sample.py", "..domain"),
            ("codec/sample.py", "...domain"),
            ("codec/__init__.py", "...domain"),
        )
        for module, relative in cases:
            for source in (
                f"from {relative} import _rust_accel as accel",
                f"from {relative}._rust_accel import sha256_text",
            ):
                for code in (source, f"def f():\n    {source}\n"):
                    for prefix in ("", "# __import__\n"):
                        with self.subTest(module=module, source=prefix + code):
                            violations = check_module_imports("adapters", module, prefix + code)
                            self.assertEqual(
                                [(v.imported, v.reason) for v in violations],
                                [("gungye_wiki.domain._rust_accel", "only domain may import its internal modules")],
                            )

    def test_relative_import_rules_still_apply(self) -> None:
        for source in (
            "from . import _paths",
            "from ..domain import text_hash",
            "from ..domain.text_hash import sha256_text",
        ):
            with self.subTest(source=source):
                self.assertEqual(check_module_imports("adapters", "sample.py", source), [])

        violations = check_module_imports("domain", "sample.py", "from . import _rust_accel")
        self.assertEqual(
            [(v.imported, v.reason) for v in violations],
            [(".", "relative import not allowed in domain")],
        )

    def test_only_adapters_hold_sql(self) -> None:
        """Another store could not take the place of this one while a statement stood in the rules, the steps or the commands."""
        self.assertEqual(
            sorted(_statements('"""SELECT a FROM b"""\nx = f"DELETE FROM {t}"\ny = "UPDATE"\nz = ("CREATE TABLE a (", "holds CREATE TABLE")\nw = "\\n  SELECT 1"\n')),
            ["CREATE TABLE a (", "DELETE FROM {}", "SELECT 1"])
        folders = ("gungye_wiki/domain", "gungye_wiki/application", "gungye_wiki/ports", "scripts")
        found = {(path.relative_to(ROOT).as_posix(), text) for folder in folders for path in sorted((ROOT / folder).rglob("*.py"))
                 for text in _statements(path.read_text(encoding="utf-8"))}
        self.assertEqual(found - SQL_OF_OTHERS, set(), "move these to gungye_wiki/adapters/store")
        self.assertEqual(SQL_OF_OTHERS - found, set(), "these are gone: take them off SQL_OF_OTHERS")

    def test_no_name_is_defined_twice(self) -> None:
        """Python keeps the later one and says nothing, and whoever calls the first gets the other."""
        def twice(tree: ast.AST, name: str) -> list[str]:
            found = []
            for scope in (node for node in ast.walk(tree) if isinstance(node, (ast.Module, ast.ClassDef))):
                seen: set[str] = set()
                for one in scope.body:
                    if isinstance(one, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        again = {ast.unparse(d) for d in one.decorator_list}
                        if one.name in seen and not any(d.endswith((".setter", ".deleter", "overload")) for d in again):
                            found.append(f"{name}:{one.lineno} {one.name}")
                        seen.add(one.name)
            return found

        self.assertEqual(twice(ast.parse("class A:\n    def b(self): ...\n    def b(self, c): ...\n"), "x"), ["x:3 b"])
        paths = [path for folder in ("gungye_wiki", "scripts", "agent-src", "tests", "packs") for path in sorted((ROOT / folder).rglob("*.py"))]
        self.assertGreater(len(paths), 200)
        self.assertEqual([one for path in paths for one in twice(ast.parse(path.read_text(encoding="utf-8")), path.relative_to(ROOT).as_posix())], [])

    def test_no_function_becomes_long(self) -> None:
        found = _long_functions()
        grown = {name: size for name, size in found.items() if size > LEFT_LONG.get(name, LONG)}
        self.assertEqual(grown, {}, f"take these apart: a function has at most {LONG} lines")
        self.assertEqual(sorted(set(LEFT_LONG) - set(found)), [], "these are short now: take them off LEFT_LONG")

    def test_no_command_reads_or_writes_all_rows_over_the_codec(self) -> None:
        shown = "codec.read(d); ctx.codec.checked_by(x).write(d, r); self.codec.load(d); make_codec(n).read(d)"
        self.assertEqual(_whole_calls(shown + "; codec.look(d); loader.load(p); handle.write(b)"), 4)
        paths = (path for folder in ("gungye_wiki", "scripts") for path in sorted((ROOT / folder).rglob("*.py")))
        found = {path.relative_to(ROOT).as_posix(): count for path in paths
                 if not path.is_relative_to(ROOT / "gungye_wiki" / "adapters") and (count := _whole_calls(path.read_text(encoding="utf-8")))}
        self.assertEqual(found, {}, "a call takes `codec.look` or `codec.change`")

    def test_rows_are_written_many_at_once(self) -> None:
        self.assertEqual(_row_by_row("import peewee as pw\n\n\ndef keep(row):\n    row.save()\n    Item.create(a=1)\n"), ["create", "save"])
        self.assertEqual(_row_by_row("def keep(row):\n    row.save()\n"), [])
        for path in sorted((ROOT / "gungye_wiki").rglob("*.py")):
            with self.subTest(path.relative_to(ROOT).as_posix()):
                self.assertEqual(_row_by_row(path.read_text(encoding="utf-8")), [], "use insert_many in batches")

    def test_empty_layer_fails(self) -> None:
        valid_min = {layer: {"dummy.py": "x = 1\n"} for layer in REQUIRED_LAYERS}
        for empty_layer in REQUIRED_LAYERS:
            broken = dict(valid_min)
            broken[empty_layer] = {}
            violations = check_all_layers(broken)
            self.assertTrue(
                any(v.layer == empty_layer and v.reason == "empty input" for v in violations),
                msg=f"expected empty input failure for layer {empty_layer}",
            )

    def test_domain_rejects_io_and_other_layers(self) -> None:
        for bad in (
            "import os\n",
            "from pathlib import Path\n",
            "import sqlite3\n",
            "import subprocess\n",
            "import urllib.request\n",
            "import shutil\n",
            "import tempfile\n",
            "from gungye_wiki.ports.protocols import Clock\n",
            "from gungye_wiki.adapters.fs import LocalFS\n",
            "from .model import Node\n",
        ):
            v = check_module_imports("domain", "bad.py", bad)
            self.assertTrue(v, msg=f"domain must reject: {bad!r}")

    def test_ports_rejects_adapters_application_and_io(self) -> None:
        for bad in (
            "import sqlite3\n",
            "from gungye_wiki.adapters.fs import LocalFS\n",
            "from gungye_wiki.application.pack_service import lint_pack_at\n",
            "import json\n",
        ):
            v = check_module_imports("ports", "bad.py", bad)
            self.assertTrue(v, msg=f"ports must reject: {bad!r}")
        ok = check_module_imports(
            "ports",
            "ok.py",
            "from typing import Protocol\nfrom gungye_wiki.domain.model import Node\n",
        )
        self.assertEqual(ok, [])

    def test_only_named_modules_read_single_lines_of_the_old_formats(self) -> None:
        found = {
            path.relative_to(ROOT).as_posix()
            for folder in ("gungye_wiki", "scripts")
            for path in (ROOT / folder).rglob("*.py")
            if not path.is_relative_to(ROOT / "gungye_wiki" / "adapters" / "codec") and _takes_single_lines(path.read_text(encoding="utf-8"))
        }
        self.assertEqual(sorted(found), sorted(LINE_READERS))
        for source in ("from gungye_wiki.adapters.codec.sqldump import parse_line\n", "from gungye_wiki.adapters.store import dump_lines\ndump_lines.columns_of('node')\n"):
            self.assertTrue(_takes_single_lines(source), source)

    def test_application_rejects_adapters_and_io(self) -> None:
        for bad in (
            "import sqlite3\n",
            "import subprocess\n",
            "from gungye_wiki.adapters.fs import LocalFS\n",
            "import urllib.parse\n",
            "import os\n",
        ):
            v = check_module_imports("application", "bad.py", bad)
            self.assertTrue(v, msg=f"application must reject: {bad!r}")

    def test_adapters_rejects_application_and_scripts(self) -> None:
        for bad in (
            "from gungye_wiki.application.pack_service import lint_pack_at\n",
            "import scripts.pack\n",
        ):
            v = check_module_imports("adapters", "bad.py", bad)
            self.assertTrue(v, msg=f"adapters must reject: {bad!r}")
        # Adapters may import domain, ports, and stdlib I/O.
        ok = check_module_imports(
            "adapters",
            "ok.py",
            "import sqlite3\nfrom pathlib import Path\nfrom gungye_wiki.domain.model import Node\nfrom gungye_wiki.ports.protocols import Clock\n",
        )
        self.assertEqual(ok, [])


if __name__ == "__main__":
    unittest.main()
