"""Layer boundary tests (AST import check + empty layer failure)."""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.domain.layer_rules import (  # noqa: E402
    REQUIRED_LAYERS,
    check_all_layers,
    check_module_imports,
)


LONG = 100
# The functions that are still longer. A line leaves this list, or its number goes down; none is added.
LEFT_LONG = {
    "kagkit/application/check_uc.py:run_checks": 469,
    "kagkit/application/db_kb_uc.py:draw_tables": 124,
    "kagkit/application/extract_uc.py:extract_sources": 403,
    "kagkit/application/gateway.py:record_row": 122,
    "kagkit/application/ingest_uc.py:chunk_rows": 360,
    "kagkit/application/map_uc.py:build_route_map": 120,
    "kagkit/application/map_write_uc.py:write_map": 121,
    "kagkit/application/migrate_uc.py:migrate_ids": 181,
    "kagkit/application/refresh_uc.py:refresh_evidence": 174,
    "kagkit/application/relations_uc.py:_collected": 122,
    "kagkit/application/sync_uc.py:sync_kb": 126,
    "kagkit/application/unit_uc.py:save_unit": 119,
    "kagkit/application/view_uc.py:open_view": 126,
    "kagkit/application/view_uc.py:build_view": 150,
    "kagkit/domain/answer_schema.py:build_answer_packet": 274,
    "kagkit/domain/answer_schema.py:render_answer_markdown": 258,
    "scripts/add_source.py:main": 110,
    "scripts/answer.py:_answer": 168,
    "scripts/design_unit.py:_cmd_import_dir": 149,
    "scripts/log.py:main": 102,
    "scripts/map.py:draw_into_kb": 112,
    "scripts/query.py:main": 164,
    "scripts/record.py:_write": 124,
    "scripts/review.py:main": 120,
    "scripts/sync.py:main": 130,
}

# How a statement begins. The words of a statement stand in a string; a message that only names one does not begin with it, or stands below.
STATEMENTS = {
    "SELECT": None, "PRAGMA": None, "WITH": None, "SAVEPOINT": None, "UPDATE": None, "ATTACH": None,
    "INSERT": {"INTO", "OR"}, "REPLACE": {"INTO"}, "DELETE": {"FROM"}, "BEGIN": {"IMMEDIATE", "EXCLUSIVE", "DEFERRED"},
    "CREATE": {"TABLE", "INDEX", "UNIQUE", "VIEW", "TRIGGER", "VIRTUAL", "TEMP"}, "DROP": {"TABLE", "INDEX", "VIEW", "TRIGGER"}, "ALTER": {"TABLE"},
}
# Texts that show or name the SQL of others. None of them is run by us.
SQL_OF_OTHERS = {
    ("kagkit/application/db_schema_uc.py", "CREATE TABLE"),  # a gap in a file of definitions is called by it
    ("scripts/ddl.py", "CREATE TABLE read {}, in the text {}"),  # how many statements of a file were read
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
            if first in STATEMENTS and second and (STATEMENTS[first] is None or second in STATEMENTS[first]):
                found.append(" ".join(text.split()))
                break
    return found


def _long_functions() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted([*(ROOT / "kagkit").rglob("*.py"), *(ROOT / "scripts").rglob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno - node.lineno + 1 > LONG:
                name = f"{path.relative_to(ROOT).as_posix()}:{node.name}"
                found[name] = max(found.get(name, 0), node.end_lineno - node.lineno + 1)
    return found


class TestLayers(unittest.TestCase):
    def test_repo_layers_have_no_violations(self) -> None:
        fs = LocalFS(ROOT)
        sources = fs.load_layer_sources()
        violations = check_all_layers(sources)
        self.assertEqual(
            violations,
            [],
            msg="layer violations:\n" + "\n".join(v.format() for v in violations),
        )

    def test_only_adapters_hold_sql(self) -> None:
        """Another store could not take the place of this one while a statement stood in the rules, the steps or the commands."""
        self.assertEqual(
            sorted(_statements('"""SELECT a FROM b"""\nx = f"DELETE FROM {t}"\ny = "UPDATE"\nz = ("CREATE TABLE a (", "holds CREATE TABLE")\nw = "\\n  SELECT 1"\n')),
            ["CREATE TABLE a (", "DELETE FROM {}", "SELECT 1"])
        folders = ("kagkit/domain", "kagkit/application", "kagkit/ports", "scripts")
        found = {(path.relative_to(ROOT).as_posix(), text) for folder in folders for path in sorted((ROOT / folder).rglob("*.py"))
                 for text in _statements(path.read_text(encoding="utf-8"))}
        self.assertEqual(found - SQL_OF_OTHERS, set(), "move these to kagkit/adapters/store")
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
        paths = [path for folder in ("kagkit", "scripts", "agent-src", "tests", "packs") for path in sorted((ROOT / folder).rglob("*.py"))]
        self.assertGreater(len(paths), 200)
        self.assertEqual([one for path in paths for one in twice(ast.parse(path.read_text(encoding="utf-8")), path.relative_to(ROOT).as_posix())], [])

    def test_no_function_becomes_long(self) -> None:
        found = _long_functions()
        grown = {name: size for name, size in found.items() if size > LEFT_LONG.get(name, LONG)}
        self.assertEqual(grown, {}, f"take these apart: a function has at most {LONG} lines")
        self.assertEqual(sorted(set(LEFT_LONG) - set(found)), [], "these are short now: take them off LEFT_LONG")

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
            "from kagkit.ports.protocols import Clock\n",
            "from kagkit.adapters.fs import LocalFS\n",
            "from .model import Node\n",
        ):
            v = check_module_imports("domain", "bad.py", bad)
            self.assertTrue(v, msg=f"domain must reject: {bad!r}")

    def test_ports_rejects_adapters_application_and_io(self) -> None:
        for bad in (
            "import sqlite3\n",
            "from kagkit.adapters.fs import LocalFS\n",
            "from kagkit.application.pack_service import lint_pack_at\n",
            "import json\n",
        ):
            v = check_module_imports("ports", "bad.py", bad)
            self.assertTrue(v, msg=f"ports must reject: {bad!r}")
        ok = check_module_imports(
            "ports",
            "ok.py",
            "from typing import Protocol\nfrom kagkit.domain.model import Node\n",
        )
        self.assertEqual(ok, [])

    def test_application_rejects_adapters_and_io(self) -> None:
        for bad in (
            "import sqlite3\n",
            "import subprocess\n",
            "from kagkit.adapters.fs import LocalFS\n",
            "import urllib.parse\n",
            "import os\n",
        ):
            v = check_module_imports("application", "bad.py", bad)
            self.assertTrue(v, msg=f"application must reject: {bad!r}")

    def test_adapters_rejects_application_and_scripts(self) -> None:
        for bad in (
            "from kagkit.application.pack_service import lint_pack_at\n",
            "import scripts.pack\n",
        ):
            v = check_module_imports("adapters", "bad.py", bad)
            self.assertTrue(v, msg=f"adapters must reject: {bad!r}")
        # Adapters may import domain, ports, and stdlib I/O.
        ok = check_module_imports(
            "adapters",
            "ok.py",
            "import sqlite3\nfrom pathlib import Path\nfrom kagkit.domain.model import Node\nfrom kagkit.ports.protocols import Clock\n",
        )
        self.assertEqual(ok, [])


if __name__ == "__main__":
    unittest.main()
