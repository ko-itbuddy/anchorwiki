"""Regular expressions only become fewer: code is read by its language server, other formats by their parser.

`expressions.json` holds how many calls of `re` a file has. More than that fails; fewer has to be written down, so that it stays.
After taking some out: uv run tests/test_fewer_regular_expressions.py --write"""

from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own

KNOWN = Path(__file__).with_name("expressions.json")
# Here code and documents are read. A file that still calls `re` has its reason and how many calls beside it.
READING = tuple(f"gungye_wiki/adapters/{part}/" for part in ("route_map", "call_graph", "table_access", "ddl", "lsp", "evidence", "connectors"))
ALLOWED = {
    "gungye_wiki/adapters/ddl/mysql_lexer.py":
        (1, "the tokenizer: the one of sqlglot drops `/*!50100 .. */`, does not cut at `DELIMITER $$` and stops at a quote that never closes"),
    "gungye_wiki/adapters/ddl/postgres_lexer.py":
        (1, "the tokenizer: the one of sqlglot stops at the rows behind `COPY .. FROM stdin` and at a quote that never closes"),
    "gungye_wiki/adapters/table_access/mongoose_names.py":
        (1, "the endings of Mongoose itself, which it writes as expressions (lib/helpers/pluralize.js)"),
}
CALLS = frozenset({"compile", "sub", "subn", "match", "search", "findall", "finditer", "fullmatch", "split"})


def used_in(source: str) -> int:
    tree = ast.parse(source)
    names = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == "re"}
    plain = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "re" for a in n.names if a.name in CALLS}
    return sum(
        isinstance(n, ast.Call) and (
            isinstance(n.func, ast.Attribute) and n.func.attr in CALLS and isinstance(n.func.value, ast.Name) and n.func.value.id in names
            or isinstance(n.func, ast.Name) and n.func.id in plain)
        for n in ast.walk(tree))


def counted() -> dict[str, int]:
    files = sorted(p for part in ("gungye_wiki", "scripts", "agent-src") for p in (ROOT / part).rglob("*.py"))
    found = {p.relative_to(ROOT).as_posix(): used_in(p.read_text(encoding="utf-8")) for p in files}
    return {name: n for name, n in found.items() if n}


class FewerExpressionsTest(unittest.TestCase):
    def test_every_way_to_call_is_seen(self) -> None:
        source = "import re\nimport re as r\nfrom re import sub as s\nre.compile('a')\nr.match('a', 'b')\ns('a', 'b', 'c')\n'a'.split('b')\n"
        self.assertEqual(used_in(source), 3)

    def test_what_reads_code_and_documents_has_a_reason_for_each(self) -> None:
        self.assertEqual({name: n for name, n in counted().items() if name.startswith(READING)}, {name: n for name, (n, _) in ALLOWED.items()})

    def test_no_file_has_more_than_before(self) -> None:
        known, now = json.loads(KNOWN.read_text(encoding="utf-8")), counted()
        more = {name: f"{known.get(name, 0)} -> {n}" for name, n in now.items() if n > known.get(name, 0)}
        self.assertFalse(more, "new regular expressions: use the language server for code, a parser for other formats, or the methods of str")
        fewer = {name: f"{n} -> {now.get(name, 0)}" for name, n in known.items() if now.get(name, 0) < n}
        self.assertFalse(fewer, "good: write the smaller numbers down with uv run tests/test_fewer_regular_expressions.py --write")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        KNOWN.write_text(json.dumps(counted(), indent=1) + "\n", encoding="utf-8")
        print(f"ok {sum(counted().values())} in {len(counted())} files")
    else:
        unittest.main()
