"""Angular templates: the calls written in them, and the component each one belongs to.

The Angular language server answers for a template only when the compiler accepts its
component. Libraries are not installed, so the copy the server gets keeps of each
decorator just the selector and the template; positions stay the same.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from dataclasses import dataclass

from kagkit.adapters.call_graph.sites import Site
from kagkit.adapters.route_map.syntax import Node, named, text, walk
from kagkit.adapters.route_map.syntax import field as child

_KEPT = ("selector", "template", "templateUrl")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_BINDING = re.compile(
    r"""(?<=[\s"'])(?:\[\(|\(|\[|\*)[\w.@:$-]+(?:\)\]|\)|\])?\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_SHOWN = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_BLOCK = re.compile(r"@(?:if|else\s+if|for|switch|case)\s*\(")
_LET = re.compile(r"@let\s+[\w$]+\s*=([^;]*);")
_TEXT = re.compile(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"")
_CALL = re.compile(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*\(")
_DECLARED = re.compile(r"(?:\blet[\s-]+|\bas\s+|[\s\"']#|@for\s*\(\s*|@let\s+)([\w$]+)")
_NOT_CALLS = frozenset("if for of let track typeof $any".split())


def _blank(found: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", found.group())


def _expressions(template: str) -> Iterator[tuple[int, str]]:
    for pattern in (_BINDING, _SHOWN, _LET):
        for found in pattern.finditer(template):
            group = found.lastindex or 1
            yield found.start(group), found.group(group)
    for found in _BLOCK.finditer(template):
        depth, end = 1, found.end()
        while end < len(template) and depth:
            depth += {"(": 1, ")": -1}.get(template[end], 0)
            end += 1
        yield found.end(), template[found.end():end - 1]


def template_sites(template: str, whole: str, start: int, caller: str) -> list[Site]:
    """Calls of a template that begins at `start` of the text `whole`."""
    clear = _COMMENT.sub(_blank, template)
    declared = set(_DECLARED.findall(clear))
    found: dict[int, Site] = {}
    for offset, expression in _expressions(clear):
        for call in _CALL.finditer(_TEXT.sub(_blank, expression)):
            name = call.group(1)
            if name in _NOT_CALLS:
                continue
            before = expression[: call.start()].rstrip()
            form = "bare" if not before.endswith(".") else "self" if re.search(r"(?<![\w$.])this\s*\.$", before) else "other"
            if form == "bare" and name in declared:
                form = "other"  # a variable of the template, not a member of the component
            at = start + offset + call.start(1)
            row = whole.count("\n", 0, at)
            column = len(whole[whole.rfind("\n", 0, at) + 1: at].encode("utf-8"))
            found[at] = Site(name, row, column, row + 1, row + 1, caller, "", form)
    return [found[at] for at in sorted(found)]


@dataclass(frozen=True)
class Component:
    file: str
    name: str
    template_file: str  # "" for a template written in the decorator
    template: str = ""
    start: int = 0  # character of `file` where that template begins


def _decorators(root: Node) -> Iterator[tuple[str, Node, Node | None]]:
    """(name, its object literal, class) of `@Component({..})` and `@NgModule({..})`."""
    for node in walk(root):
        if node.type != "decorator" or not named(node) or named(node)[0].type != "call_expression":
            continue
        call = named(node)[0]
        name = text(child(call, "function"))
        first = named(child(call, "arguments"))[:1]
        if name in ("Component", "NgModule") and first and first[0].type == "object":
            holder = node.parent
            cls = holder if "class" in holder.type else child(holder, "declaration")
            if cls is None:
                cls = next((n for n in named(holder) if "class" in n.type), None)
            yield name, first[0], cls


def components(file: str, source: str, root: Node) -> list[Component]:
    found = []
    for name, options, cls in _decorators(root):
        label = child(cls, "name") if cls is not None else None
        if name != "Component" or label is None:
            continue
        for pair in named(options):
            key, value = child(pair, "key"), child(pair, "value")
            if key is None or text(key) not in ("template", "templateUrl") or value.type not in (
                    "string", "template_string") or any(n.type == "template_substitution" for n in walk(value)):
                continue
            inner = text(value)[1:-1]
            if text(key) == "templateUrl":
                target = posixpath.normpath(posixpath.join(posixpath.dirname(file), inner))
                found.append(Component(file, text(label), target))
            elif "\\" not in inner:
                start = len(source.encode("utf-8")[: value.start_byte + 1].decode("utf-8"))
                found.append(Component(file, text(label), "", inner, start))
    return found


def for_server(source: str, root: Node) -> str:
    """The same text with everything but the template cut out of the decorators."""
    data = bytearray(source.encode("utf-8"))
    for _, options, _ in _decorators(root):
        for entry in options.named_children:
            key = child(entry, "key") if entry.type == "pair" else None
            if key is not None and text(key) in _KEPT:
                continue
            end = entry.end_byte
            after = entry.next_sibling
            if after is not None and after.type == ",":
                end = after.end_byte
            for at in range(entry.start_byte, end):
                if data[at] != 10:
                    data[at] = 32
    return data.decode("utf-8")
