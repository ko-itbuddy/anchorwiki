"""Vue templates: the calls and event handlers written in them.

A template can name what `<script setup>` declares at its top, the `methods` of the component,
and what `setup()` returns. Each use is looked up where the script declares that name, so the
language server needs no knowledge of templates.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from kagkit.adapters.call_graph.sites import FileCode, Site
from kagkit.adapters.call_graph.templates import _CALL, _COMMENT, _TEXT, _blank
from kagkit.adapters.route_map.syntax import Node, named, text, walk
from kagkit.adapters.route_map.syntax import field as child

NOT_CERTAIN = "not certain what the template names"
_SCRIPTS = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
_TEMPLATE = re.compile(r"^<template\b([^>]*)>(.*)^</template\s*>", re.DOTALL | re.MULTILINE)
_SETUP = re.compile(r"<script\b[^>]*\ssetup\b", re.IGNORECASE)
_BINDING = re.compile(r"""(?<=[\s"'])((?:@|:|#|v-)[\w.:@\[\]-]*|slot-scope)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_SHOWN = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_NAME = re.compile(r"[A-Za-z_$][\w$]*")
_HANDLER = re.compile(r"\s*([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*)\s*;?\s*$")
# Each part starts once per word and takes no sign twice: a long line must not grow the time with its square.
_PARAMS = re.compile(
    r"\(([^()]*)\)\s*=>|(?<![\w$])([\w$]++)\s*+=>|\bfunction\b(?:(?!\bfunction\b)[^(])*+\(([^()]*)\)|\b(?:const|let|var)\s+([\w$]+)")
_NOT_CALLS = frozenset("if for while switch catch return typeof function in of new await void delete".split())
Known = dict[str, tuple[int, int, str, str]]  # name -> row, column, form, owner


def _object(node: Node | None) -> Node | None:
    """`{..}` itself, or the one handed to `defineComponent({..})`."""
    if node is not None and node.type == "call_expression" and text(child(node, "function")) in (
            "defineComponent", "Vue.extend"):
        node = next(iter(named(child(node, "arguments"))), None)
    return node if node is not None and node.type == "object" else None


def _member(holder: Node, name: str) -> Node | None:
    return next((n for n in named(holder) if text(child(n, "key") or child(n, "name")) == name), None)


def _known(source: str, root: Node, code: FileCode) -> Known:
    places = {(d.row, d.column): d for d in code.definitions}
    found: Known = {}
    if _SETUP.search(source):
        for node in named(root):
            if node.type == "import_statement":
                for part in walk(node):
                    if part.type == "identifier":
                        found[text(part)] = (*part.start_point, "bare", "")
            for one in named(node) if node.type in ("lexical_declaration", "variable_declaration") else [node]:
                label = child(one, "name")
                if label is not None and label.type == "identifier":
                    found[text(label)] = (*label.start_point, "bare", "")
    for node in named(root):
        options = _object(child(node, "value") or next(iter(named(node)), None)) if node.type == "export_statement" else None
        if options is None or not re.match(r"export\s+default\b", text(node)):
            continue
        methods, setup = _member(options, "methods"), _member(options, "setup")
        held = child(methods, "value") if methods is not None else None
        for one in named(held) if held is not None and held.type == "object" else ():
            label = child(one, "key") or child(one, "name")
            if label is not None and tuple(label.start_point) in places:
                found[text(label)] = (*label.start_point, "self", "methods")
        for name in _returned(setup) if setup is not None else ():
            own = [d for d in code.definitions if d.symbol.qualname == f"setup.{name}"]
            if len(own) == 1:
                found[name] = (own[0].row, own[0].column, "self", "setup")
    return found


def _returned(setup: Node) -> list[str]:
    """Names that the only `return {..}` of `setup()` hands over as they are."""
    body = child(setup, "body")
    ends = [n for n in named(body) if n.type == "return_statement"] if body is not None else []
    given = next(iter(named(ends[0])), None) if len(ends) == 1 else None
    return [text(n) for n in named(given) if n.type == "shorthand_property_identifier"] \
        if given is not None and given.type == "object" else []


def _expressions(template: str) -> Iterator[tuple[int, str, bool]]:
    """(where it starts, expression, it is an event handler)."""
    for found in _BINDING.finditer(template):
        name, group = found.group(1), 2 if found.group(2) is not None else 3
        value, start = found.group(group), found.start(group)
        if name.startswith(("#", "v-slot", "slot-scope")):
            continue
        if name == "v-for":
            split = re.search(r"\s(?:in|of)\s", value)
            if split is None:
                continue
            start, value = start + split.end(), value[split.end():]
        yield start, value, name.startswith(("@", "v-on"))
    for found in _SHOWN.finditer(template):
        yield found.start(1), found.group(1), False


def _declared(template: str) -> set[str]:
    """Names that the template itself gives a meaning somewhere: loop, slot and function variables."""
    found: set[str] = set()
    for one in _BINDING.finditer(template):
        name, value = one.group(1), one.group(2) or one.group(3) or ""
        if name == "v-for":
            found.update(_NAME.findall(re.split(r"\s(?:in|of)\s", value)[0]))
        elif name.startswith(("#", "v-slot", "slot-scope")):
            found.update(_NAME.findall(value))
        for params in _PARAMS.findall(value):
            found.update(_NAME.findall(" ".join(params)))
    return found


def vue_sites(source: str, root: Node, code: FileCode) -> list[Site]:
    clear = _COMMENT.sub(_blank, _SCRIPTS.sub(_blank, source))
    block = _TEMPLATE.search(clear)
    if block is None or "lang=" in block.group(1):
        return []
    known, template, start = _known(source, root, code), block.group(2), block.start(2)
    declared = _declared(template)
    sites: dict[int, Site] = {}

    def add(at: int, name: str, plain: bool) -> None:
        line = source.count("\n", 0, start + at) + 1
        if plain and name in known and name not in declared:
            row, column, form, owner = known[name]
            sites[at] = Site(name, row, column, line, line, "", owner, form)
        else:
            sites[at] = Site(name, line - 1, 0, line, line, "", "", "other", NOT_CERTAIN)

    for offset, expression, handler in _expressions(template):
        whole = _HANDLER.match(expression) if handler else None
        if whole is not None:
            path = [p.strip() for p in whole.group(1).split(".")]
            add(offset + whole.start(1), path[-1], len(path) == 1)
            continue
        for call in _CALL.finditer(_TEXT.sub(_blank, expression)):
            if call.group(1) not in _NOT_CALLS:
                add(offset + call.start(1), call.group(1), not expression[: call.start()].rstrip().endswith("."))
    return [sites[at] for at in sorted(sites)]
