"""The signature of a Python definition, from its syntax tree. Both Python readers take it from here.

A default value is never looked at. What an annotation says beside the type, such as the arguments of a call, is left out too:
a default or a private value can stand there."""

from __future__ import annotations

import ast
import copy

from gungye_wiki.domain.signatures import encode, param

_ELLIPSIS = "…"


class _TypeOnly(ast.NodeTransformer):
    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        head = node.value.attr if isinstance(node.value, ast.Attribute) else getattr(node.value, "id", "")
        if head == "Annotated" and isinstance(node.slice, ast.Tuple) and node.slice.elts:
            return self.visit(node.slice.elts[0])
        return self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        """A type written as a text is read as the type it is."""
        said = node.value
        if not isinstance(said, str) or "Annotated" not in said and "(" not in said:
            return node
        try:
            return ast.Constant(_written(ast.parse(said, mode="eval").body))
        except (SyntaxError, ValueError):
            return ast.Constant(_ELLIPSIS)

    def visit_Call(self, node: ast.Call) -> ast.AST:
        return ast.Call(node.func, [ast.Name(_ELLIPSIS)] if node.args or node.keywords else [], [])


def _written(node: ast.expr | None) -> str:
    return "" if node is None else ast.unparse(_TypeOnly().visit(copy.deepcopy(node)))


def _decorated(node: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> bool:
    return any((d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", "")) == name for d in node.decorator_list)


def is_overload(node: ast.AST) -> bool:
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _decorated(node, "overload")


def python_signature(node: ast.AST) -> str:
    """"" for what is no function, or when it could not be read."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return ""
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    first_default = len(positional) - len(args.defaults)
    try:
        params = [param(a.arg, _written(a.annotation), optional=i >= first_default) for i, a in enumerate(positional)]
        if params and params[0]["name"] in ("self", "cls") and not _decorated(node, "staticmethod"):
            del params[0]
        if args.vararg:
            params.append(param(args.vararg.arg, _written(args.vararg.annotation), variadic=True))
        params += [param(a.arg, _written(a.annotation), optional=d is not None) for a, d in zip(args.kwonlyargs, args.kw_defaults)]
        if args.kwarg:
            params.append(param(args.kwarg.arg, _written(args.kwarg.annotation), variadic=True, keywords=True))
        return encode(params, _written(node.returns))
    except RecursionError:
        return ""
