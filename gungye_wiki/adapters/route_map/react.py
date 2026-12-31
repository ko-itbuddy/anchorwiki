"""Components that React gets through `memo` or `forwardRef`: what runs is the function inside."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

_WRAPPERS = frozenset(("memo", "forwardRef"))
_CONTEXT = "createContext"
_NATIVE = ("react-native", "react-native-gesture-handler")  # what they export is drawn by the system, as `<button>` is
_AROUND = ("parenthesized_expression", "non_null_expression", "as_expression", "satisfies_expression")
FUNCTIONS = ("arrow_function", "function_expression", "generator_function")
_HOLDERS = ("variable_declarator", "public_field_definition", "field_definition", "pair")


@dataclass(frozen=True)
class ReactNames:
    """What one file calls the wrappers and React itself; only an import from "react" gives a name that meaning."""

    wrappers: Collection[str] = ()
    whole: Collection[str] = ()
    contexts: Collection[str] = ()  # names of `createContext`
    native: Collection[str] = ()  # names of what React Native itself gives: `Pressable`

    def __bool__(self) -> bool:
        return bool(self.wrappers or self.whole)


@dataclass(frozen=True)
class Wrapped:
    """`const Card = memo(...)`, or `export default memo(...)`."""

    name: Node | None  # what the component is called; None when only the function inside or nothing names it
    inside: Node  # the function itself, or an expression such as the name of another component


def react_names(root: Node) -> ReactNames:
    wrappers, whole, contexts, native = set(), set(), set(), set()
    for node in named(root):
        source = child(node, "source") if node.type == "import_statement" else None
        package = text(source).strip("'\"") if source is not None else ""
        if package in _NATIVE:
            native |= {text(child(n, "alias") or child(n, "name")) for n in walk(node) if n.type == "import_specifier"}
        if package != "react":
            continue
        for clause in (c for c in named(node) if c.type == "import_clause"):
            for part in named(clause):
                if part.type == "identifier":
                    whole.add(text(part))
                elif part.type == "namespace_import":
                    whole.update(text(n) for n in named(part))
                for item in named(part) if part.type == "named_imports" else ():
                    if text(child(item, "name")) in _WRAPPERS:
                        wrappers.add(text(child(item, "alias") or child(item, "name")))
                    elif text(child(item, "name")) == _CONTEXT:
                        contexts.add(text(child(item, "alias") or child(item, "name")))
    return ReactNames(frozenset(wrappers), frozenset(whole), frozenset(contexts), frozenset(native))


def names_around(node: Node) -> ReactNames:
    """The names that hold in the file of `node`."""
    while node.parent is not None:
        node = node.parent
    return react_names(node)


def _bare(node: Node) -> Node:
    while node.type in _AROUND and named(node):
        node = named(node)[0]
    return node


def within(value: Node, names: ReactNames) -> Node | None:
    """What `memo(...)`, `forwardRef(...)` or one inside the other is given; None when `value` is neither."""
    found = None
    node = _bare(value)
    while names and node.type == "call_expression":
        called = _bare(child(node, "function"))
        if called.type == "member_expression":
            known = text(child(called, "object")) in names.whole and text(child(called, "property")) in _WRAPPERS
        else:
            known = called.type == "identifier" and text(called) in names.wrappers
        given = [n for n in named(child(node, "arguments")) if n.type != "comment"]
        if not known or not given:
            break
        found = node = _bare(given[0])
    return found


def is_context(value: Node, names: ReactNames) -> bool:
    """`createContext(...)` of React: its `Provider` and `Consumer` are components of React."""
    node = _bare(value)
    if node.type != "call_expression":
        return False
    called = _bare(child(node, "function"))
    if called.type == "member_expression":
        return text(child(called, "object")) in names.whole and text(child(called, "property")) == _CONTEXT
    return called.type == "identifier" and text(called) in names.contexts


def wrapped(node: Node, names: ReactNames) -> Wrapped | None:
    """The component that a declaration, a field or a default export makes, when it goes through a wrapper."""
    if not names or node.type not in (*_HOLDERS, "export_statement"):
        return None
    value = child(node, "value")
    inside = within(value, names) if value is not None else None
    if inside is None:
        return None
    if node.type != "export_statement":
        return Wrapped(child(node, "name") or child(node, "key") or child(node, "property"), inside)
    return Wrapped(child(inside, "name") if inside.type in FUNCTIONS else None, inside)
