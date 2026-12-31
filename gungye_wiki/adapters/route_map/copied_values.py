"""Compare statically written value sets with the same explicit dataset name."""

from __future__ import annotations

import ast
import csv
import io
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from itertools import combinations
from pathlib import PurePosixPath

from gungye_wiki.adapters.route_map.syntax import field, parse_loosely, text, walk
from gungye_wiki.domain.code_jobs import terms


@dataclass(frozen=True)
class Values:
    name: tuple[str, ...]
    path: str
    line: int
    kind: str
    values: frozenset[str]


def _csv(path: str, data: str) -> Iterator[Values]:
    reader = csv.DictReader(io.StringIO(data), strict=True)
    if reader.fieldnames != ["value"]:
        return
    values = frozenset(row["value"] for row in reader if row["value"] and None not in row)
    if values:
        yield Values(terms(PurePosixPath(path).stem), path, 2, "csv", values)


def _python(path: str, data: str) -> Iterator[Values]:
    tree = ast.parse(data)
    enums = {item.asname or item.name for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "enum"
             for item in node.names if item.name in {"Enum", "StrEnum", "IntEnum"}}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and any(isinstance(b, ast.Name) and b.id in enums for b in node.bases):
            members = [item.value for item in node.body if isinstance(item, ast.Assign)
                       and any(isinstance(t, ast.Name) and not t.id.startswith("_") for t in item.targets)]
            name = node.name
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(target := node.targets[0], ast.Name):
            if not target.id.isupper() or not isinstance(node.value, (ast.List, ast.Tuple, ast.Set)):
                continue
            members, name = node.value.elts, target.id
        else:
            continue
        if members and all(isinstance(v, ast.Constant) and type(v.value) in {str, int} for v in members):
            yield Values(terms(name), path, node.lineno, "code", frozenset(str(v.value) for v in members if isinstance(v, ast.Constant)))


def _ts(path: str, data: str) -> Iterator[Values]:
    root = parse_loosely("typescript", data.encode())
    for node in walk(root):
        name = field(node, "name")
        if name is None:
            continue
        if node.type == "enum_declaration" and (body := field(node, "body")) is not None:
            parts = [field(member, "value") for member in body.named_children if member.type != "comment"]
        elif node.type == "variable_declarator" and text(name).isupper() and (body := field(node, "value")) is not None and body.type == "array":
            parts = [member for member in body.named_children if member.type != "comment"]
        else:
            continue
        values = []
        for part in parts:
            if part is None:
                break
            written = text(part)
            if part.type == "string" and "\\" not in written:
                values.append(written[1:-1])
            elif part.type == "number" and written.isdecimal():
                values.append(written)
            else:
                break
        else:
            if values:
                yield Values(terms(text(name)), path, node.start_point.row + 1, "code", frozenset(values))


def _sql(path: str, data: str) -> Iterator[Values]:
    try:
        import sqlglot
        from sqlglot import exp
        from sqlglot.errors import SqlglotError
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".", 1)[0] == "sqlglot":
            return
        raise

    try:
        statements = sqlglot.parse(data)
    except SqlglotError:
        return

    grouped: dict[str, tuple[int, set[str]]] = {}
    ambiguous: set[str] = set()
    for statement in statements:
        if not isinstance(statement, exp.Insert) or not isinstance(statement.this, exp.Schema):
            continue
        table, rows = statement.this.this, statement.expression
        if not isinstance(table, exp.Table) or table.db or not isinstance(rows, exp.Values):
            continue
        columns = [column.name for column in statement.this.expressions]
        if columns.count("value") != 1:
            ambiguous.add(table.name)
            continue
        at = columns.index("value")
        values = [row.expressions[at] for row in rows.expressions if len(row.expressions) == len(columns)]
        if len(values) != len(rows.expressions) or not all(isinstance(value, exp.Literal) for value in values):
            ambiguous.add(table.name)
            continue
        line = int(table.this.meta.get("line", 1))
        grouped.setdefault(table.name, (line, set()))[1].update(value.name for value in values)
    for name, (line, values_set) in grouped.items():
        if name not in ambiguous and values_set:
            yield Values(terms(name), path, line, "sql", frozenset(values_set))


def compare(files: Mapping[str, str]) -> list[tuple[Values, Values, bool]]:
    readers = {".csv": _csv, ".py": _python, ".ts": _ts, ".sql": _sql}
    groups: dict[tuple[str, ...], list[Values]] = defaultdict(list)
    for path, data in sorted(files.items()):
        if reader := readers.get(PurePosixPath(path).suffix):
            try:
                parsed = list(reader(path, data))
            except (csv.Error, SyntaxError, ValueError, RecursionError):
                continue
            for values in parsed:
                if values.name:
                    groups[values.name].append(values)
    result: list[tuple[Values, Values, bool]] = []
    for group in groups.values():
        if len({item.kind for item in group}) != len(group) or len(group) < 2:
            continue
        result.extend((left, right, left.values == right.values) for left, right in combinations(group, 2))
    return result


class ValueFiles:
    def language(self, path: str) -> str | None:
        return "value-config" if path.endswith((".csv", ".sql")) else None
