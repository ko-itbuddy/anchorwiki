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
