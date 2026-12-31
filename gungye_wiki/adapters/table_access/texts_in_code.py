"""The texts (strings) of a program, for the net of domain/table_named.py. Comments and names of variables are none."""

from __future__ import annotations

import ast
import warnings
from collections.abc import Iterator

from gungye_wiki.adapters.route_map.syntax import Node, field, lines, has_syntax_error, parse_loosely, text, walk
from gungye_wiki.adapters.table_access.sql import hole, is_statement, looks_like_sql
from gungye_wiki.domain.code_files import map_reads
from gungye_wiki.domain.table_named import CodeText

_GRAMMAR = {"java": "java", "php": "php", "ts": "typescript", "mts": "typescript", "cts": "typescript", **dict.fromkeys(("tsx", "js", "jsx", "mjs", "cjs"), "tsx")}
_TEXTS = frozenset("string string_literal template_string encapsed_string heredoc nowdoc".split())
_FUNCTIONS = frozenset("""method_declaration constructor_declaration method_definition function_declaration function_definition function_expression
    arrow_function lambda_expression anonymous_function""".split())
# `db.score.update(..)`: the libraries that have a table as a field of the connection call what writes it so.
_WRITES = frozenset("""insert insert_many insert_one insert_ignore bulk_insert insertmany insertone update update_many update_one updatemany updateone upsert upsert_many
    upsertmany create create_many createmany replace save merge write validate_and_insert update_or_insert""".split())
_CLASSES = frozenset("class_declaration abstract_class_declaration class interface_declaration record_declaration export_statement".split())


def texts_in(path: str, content: str) -> list[CodeText] | None:
    """None: no program, or one that cannot be read whole. Then every line counts."""
    kind = path.rpartition(".")[2].lower()
    read = map_reads(path)  # else no reader looked at its statements
    if kind == "py":
        return _of_python(content, read)
    if kind == "prisma":
        return []  # it defines models, and its reader takes it whole
    if kind == "vue":
        return _of_vue(content)
    return _of_tree(_GRAMMAR[kind], content.encode(), read) if kind in _GRAMMAR else None


def _of_python(content: str, read: bool) -> list[CodeText] | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(content)
    except (SyntaxError, ValueError, RecursionError):
        return None
    found: list[CodeText] = []
    stack: list[tuple[ast.AST, str]] = [(tree, "")]
    while stack:
        node, owner = stack.pop()
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue  # a description
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            owner = ""
        elif isinstance(node, ast.ClassDef):
            # `class Meta: db_table = ".."` says it of the class around it.
            owner = owner if node.name == "Meta" and owner else node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr.lower() in _WRITES and isinstance(node.func.value, ast.Attribute):
            found.append(CodeText(node.func.value.attr, (node.lineno, node.lineno)))
        parts = node.values if isinstance(node, ast.JoinedStr) else [node] if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) else []
        if parts:
            said = "".join(_said(p.value) if isinstance(p, ast.Constant) else hole(n) for n, p in enumerate(parts))
            found.append(CodeText(said, (node.lineno, node.end_lineno or node.lineno), owner, read and looks_like_sql(said)))  # type: ignore[attr-defined]
        stack += [(part, owner) for part in ast.iter_child_nodes(node) if not (isinstance(node, ast.JoinedStr) and isinstance(part, ast.Constant))]
    return found


def _said(value: object) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _of_vue(content: str) -> list[CodeText] | None:
    root = parse_loosely("html", content.encode())
    found: list[CodeText] = []
    for script in (n for n in walk(root) if n.type == "script_element"):
        for body in (c for c in script.children if c.type == "raw_text"):
            inside = _of_tree("typescript", b"\n" * body.start_point.row + text(body).encode(), False)
            if inside is None:
                return None
            found += inside
    return found


def _of_tree(grammar: str, data: bytes, read: bool) -> list[CodeText] | None:
    root = parse_loosely(grammar, data)
    if has_syntax_error(grammar, root):
        return None
    found = [CodeText(said := _inner(node), lines(node), _owner(node), read and looks_like_sql(said) and is_statement(said)) for node in _texts(root)]
    for node in walk(root):
        called = field(node, "function") if node.type == "call_expression" else node if node.type == "member_call_expression" else None
        holder = field(called, "object") if called is not None else None
        if called is not None and holder is not None and holder.type in ("member_expression", "member_access_expression"):
            verb, table = field(called, "property") or field(called, "name"), field(holder, "property") or field(holder, "name")
            if verb is not None and table is not None and text(verb).lower() in _WRITES:
                found.append(CodeText(text(table), (lines(table)[0], lines(table)[0])))
    return found


def _texts(root: Node) -> Iterator[Node]:
    for node in walk(root):
        if node.type in _TEXTS and not (node.parent is not None and node.parent.type in _TEXTS):
            yield node


def _inner(node: Node) -> str:
    said = "".join(hole(n) if "substitution" in c.type or "variable" in c.type or "expression" in c.type else text(c)
                   for n, c in enumerate(node.children) if c.type not in ('"', "'", "`", '"""')) if node.children else text(node)
    return said.replace("\\n", " ").replace("\\t", " ").strip("'\"`")


def _owner(node: Node) -> str:
    """`@Table(name = "t") class A`, `@Entity("t") export class A`, `protected $table = "t"`: A."""
    at = node.parent
    while at is not None and at.type not in _FUNCTIONS:
        if at.type in _CLASSES:
            named = field(at if at.type != "export_statement" else field(at, "declaration") or at, "name")
            if named is not None:
                return text(named)
        at = at.parent
    return ""


__all__ = ["texts_in"]
