"""Receivers of Java calls: declared types, imports and return types."""

from __future__ import annotations

from collections.abc import Iterator

from kagkit.adapters.call_graph.receivers import (
    DEPTH, EXTERNAL, LOOSE, OUT, Classes, ClassInfo, Origin, Receivers, Verdict, around, call_at,
    has_type_parameter, inside, outside,
)
from kagkit.adapters.call_graph.sites import Definition, Site
from kagkit.adapters.route_map.syntax import Node, named, text, walk
from kagkit.adapters.route_map.syntax import field as child

_CLASSES = ("class_declaration", "interface_declaration", "record_declaration", "enum_declaration")
_CALLS = ("method_invocation", "object_creation_expression", "method_reference")
_LITERALS = ("string_literal", "class_literal", "decimal_integer_literal", "character_literal", "true", "false", "null_literal")


def _simple(node: Node) -> Node | None:
    """The name node of a type, without its arguments and its package."""
    while node is not None and node.type in ("generic_type", "scoped_type_identifier", "annotated_type"):
        parts = [n for n in named(node) if n.type != "type_arguments" and "annotation" not in n.type]
        node = parts[0] if parts and node.type == "generic_type" else parts[-1] if parts else None
    return node


def _arity(method: Node, count: int) -> bool:
    params = [p for p in named(child(method, "parameters")) if p.type in ("formal_parameter", "spread_parameter")]
    return count == len(params) or bool(params and params[-1].type == "spread_parameter" and count >= len(params) - 1)


def _arguments(call: Node) -> list[Node]:
    return [n for n in named(child(call, "arguments")) if n.type not in ("line_comment", "block_comment")]


class JavaReceivers(Receivers):
    def _collect(self, file: str, classes: Classes) -> None:
        def visit(node: Node, names: tuple[str, ...]) -> None:
            for part in named(node):
                inner = names
                if part.type in _CLASSES:
                    inner = (*names, text(child(part, "name")))
                    heads = [n for n in part.named_children if n.type in ("superclass", "super_interfaces", "extends_interfaces")]
                    supers = [s for head in heads for n in named(head) for s in (named(n) if n.type == "type_list" else [n])]
                    classes.add(ClassInfo(
                        file, ".".join(inner), part, tuple(text(n) for s in supers if (n := _simple(s)) is not None)))
                visit(part, inner)

        visit(self.tree(file), ())

    def _imports(self, file: str) -> tuple[dict[str, str], dict[str, str], list[str]]:
        """(simple name -> full name, the same for static members, packages imported whole)."""
        single: dict[str, str] = {}
        static: dict[str, str] = {}
        wild: list[str] = []
        for node in named(self.tree(file)):
            if node.type != "import_declaration":
                continue
            full = text(next(n for n in named(node) if n.type in ("scoped_identifier", "identifier")))
            is_static = "static" in [c.type for c in node.children]
            if any(c.type == "asterisk" for c in node.children):
                wild.append(f"static {full}" if is_static else full)
            else:
                (static if is_static else single)[full.rpartition(".")[2]] = full
        return single, static, wild

    def _package(self, file: str) -> str:
        found = next((n for n in named(self.tree(file)) if n.type == "package_declaration"), None)
        return text(named(found)[-1]) if found is not None else ""

    def _type_named(self, file: str, name: str) -> Origin | None:
        if name not in self.classes.by_name:
            return outside(name)
        full = self._imports(file)[0].get(name)
        if full is not None:
            packages = {self._package(c.file) for c in self.classes.by_name[name]}
            if not any(full == f"{p}.{name}" or full.startswith(f"{p}.") and p for p in packages):
                return OUT  # a library's class with the name of one here
        return inside(name)

    def _typed(self, file: str, node: Node | None) -> Origin | None:
        """What a declared type stands for; None for `var` and type parameters."""
        if node is None:
            return None
        if node.type == "array_type":
            return LOOSE
        name = _simple(node)
        if name is None or name.type != "type_identifier":
            return OUT  # a primitive type
        if text(name) == "var" or has_type_parameter(node, text(name)):
            return None
        found = self._type_named(file, text(name))
        if found == OUT and node.type == "generic_type":
            own = [text(n) for n in walk(node) if n.type == "type_identifier" and n != name]
            if any(n in self.classes.by_name or has_type_parameter(node, n) for n in own):
                return outside(text(name), loose=True)
        return found

    def _judge(self, file: str, site: Site) -> Origin | Verdict | None:
        call = call_at(self.tree(file), site, _CALLS)
        if call is None:
            return None
        if site.form == "new":
            if site.method_reference:
                found = self._type_named(file, site.name)
                if found is None or not found.names:
                    return None
                constructors = []
                for info in self.classes.by_name[site.name]:
                    constructor = (info.file, f"{info.qualname}.{site.name}")
                    constructors.append(constructor if constructor in self.members else (info.file, info.qualname))
                return Verdict(among=tuple(constructors))
            made = child(call, "type")
            found = self._typed(file, made)
            if found is None or not found.names:
                return EXTERNAL if found is not None else None
            return Verdict(among=tuple(sorted((c.file, c.qualname) for n in found.names for c in self.classes.by_name[n])))
        holder = named(call)[0] if site.method_reference else child(call, "object")
        if holder is None:
            if site.name in (static := self._imports(file)[1]):
                owner = static[site.name].split(".")[-2]
                return self._type_named(file, owner)
            names = self._enclosing(call)
            members = self._members(names, site.name)
            static_all = any(w.startswith("static ") for w in self._imports(file)[2])
            return None if not members.among and static_all else members
        if holder.type == "super":
            own = around(call, _CLASSES)
            return next((Origin(frozenset(c.supers)) if c.supers else None
                         for infos in self.classes.by_name.values() for c in infos if own is not None and c.node == own), None)
        return self._origin(file, holder, 0)

    @staticmethod
    def _enclosing(node: Node) -> list[str]:
        names = []
        while (node := around(node, _CLASSES)) is not None:
            names.append(text(child(node, "name")))
        return names

    def _origin(self, file: str, node: Node, depth: int) -> Origin | None:
        if depth > DEPTH:
            return None
        kind = node.type
        if kind == "parenthesized_expression":
            return self._origin(file, named(node)[0], depth + 1)
        if kind in _LITERALS:
            return OUT
        if kind == "this":
            names = self._enclosing(node)
            anonymous = around(node, ("object_creation_expression", *_CLASSES))
            return inside(names[0]) if names and anonymous is not None and anonymous.type in _CLASSES else None
        if kind == "cast_expression":
            return self._typed(file, child(node, "type"))
        if kind == "object_creation_expression":
            if any(n.type == "class_body" for n in named(node)):
                return None  # an anonymous class with members of its own
            made = self._typed(file, child(node, "type"))
            return OUT if made == OUT else made
        if kind == "identifier":
            return self._variable(file, node, depth)
        if kind == "field_access":
            holder, name = child(node, "object"), text(child(node, "field"))
            owner = self._origin(file, holder, depth + 1)
            if owner is None or not owner.names:
                # `a.b.Type.call()`: a full name is no variable
                return OUT if owner is not None and not owner.loose and name[:1].isupper() else None
            return self._field(owner, name, depth)
        if kind == "method_invocation":
            return self._result(file, node, depth)
        return None

    def _declared(self, node: Node, name: str) -> Iterator[tuple[Node | None, Node | None]]:
        """(type, value) of the nearest variable `name` around `node`."""
        inner, scope = node, node.parent
        while scope is not None:
            kind = scope.type
            if kind == "lambda_expression":
                given = child(scope, "parameters")
                if given is not None and any(n.type == "identifier" and text(n) == name for n in walk(given)):
                    typed = next((p for p in walk(given) if p.type == "formal_parameter" and text(child(p, "name")) == name), None)
                    yield (child(typed, "type") if typed is not None else None), None
                    return
            for part in (p for p in named(scope) if p.type == "local_variable_declaration" and p.start_byte < node.start_byte):
                for item in named(part):
                    if item.type == "variable_declarator" and text(child(item, "name")) == name:
                        yield child(part, "type"), child(item, "value")
                        return
            if kind == "enhanced_for_statement" and text(child(scope, "name")) == name and inner == child(scope, "body"):
                yield child(scope, "type"), None
                return
            if kind == "catch_clause" and any(n.type == "identifier" and text(n) == name for n in named(named(scope)[0])):
                yield None, None
                return
            for holder in [child(scope, "parameters")] if kind != "lambda_expression" else []:
                for p in named(holder) if holder is not None else []:
                    label = child(p, "name") or next((child(v, "name") for v in named(p) if v.type == "variable_declarator"), None)
                    if label is not None and text(label) == name:
                        typed = child(p, "type") if p.type == "formal_parameter" else None
                        yield typed, None
                        return
            for n in walk(scope) if kind in ("method_declaration", "constructor_declaration") else ():
                if n.type == "instanceof_expression" and (label := child(n, "name")) is not None and text(label) == name:
                    yield child(n, "right"), None
                    return
                if n.type == "resource" and (label := child(n, "name")) is not None and text(label) == name:
                    yield child(n, "type"), child(n, "value")
                    return
            inner, scope = scope, scope.parent

    def _variable(self, file: str, node: Node, depth: int) -> Origin | None:
        name = text(node)
        for typed, value in self._declared(node, name):
            if typed is not None and text(typed) != "var":
                return self._typed(file, typed)
            return self._origin(file, value, depth + 1) if value is not None else None
        for owner in self._enclosing(node):
            if (found := self._field_type(owner, name)) is not None:
                where, typed = found
                return self._typed(where, typed)
        if name[:1].isupper():
            return self._type_named(file, name) if not has_type_parameter(node, name) else None
        return None

    def _field_type(self, owner: str, name: str) -> tuple[str, Node] | None:
        for info in self.classes.family([owner]):
            for part in named(child(info.node, "body") or info.node):
                if part.type in ("field_declaration", "constant_declaration") and any(
                        n.type == "variable_declarator" and text(child(n, "name")) == name for n in named(part)):
                    return info.file, child(part, "type")
            if info.node.type == "record_declaration":
                for part in named(child(info.node, "parameters")):
                    if part.type == "formal_parameter" and text(child(part, "name")) == name:
                        return info.file, child(part, "type")
        return None

    def _field(self, owner: Origin, name: str, depth: int) -> Origin | None:
        found = [f for n in owner.names if (f := self._field_type(n, name)) is not None]
        return self._typed(*found[0]) if len(found) == 1 else None

    def uncertain_overloads(
        self, file: str, site: Site, target_file: str, siblings: list[Definition],
    ) -> list[tuple[str, str]]:
        """Only a choice among arity-compatible methods needs argument evidence."""
        call = call_at(self.tree(file), site, _CALLS)
        if call is None or call.type != "method_invocation":
            return []
        args = _arguments(call)
        root: Node = self.tree(target_file)
        choices = []
        for item in siblings:
            pos = (item.row, item.column)
            label = root.descendant_for_point_range(pos, pos)
            method = label.parent if label is not None else None
            if method is not None and method.type == "method_declaration" and _arity(method, len(args)):
                choices.append((target_file, item.symbol.qualname))
        if len(choices) < 2 or all(self._known(file, arg, 0) for arg in args):
            return []
        return choices

    def _known(self, file: str, node: Node, depth: int) -> bool:
        if depth > DEPTH:
            return False
        kind = node.type
        if kind in ("string_literal", "character_literal", "true", "false", "this"):
            return True
        if kind.endswith(("_integer_literal", "_floating_point_literal")):
            return True
        if kind in ("parenthesized_expression", "unary_expression"):
            return self._known(file, named(node)[-1], depth + 1)
        if kind in ("cast_expression", "object_creation_expression", "array_creation_expression"):
            return child(node, "type") is not None
        if kind == "identifier":
            for typed, value in self._declared(node, text(node)):
                if typed is not None and text(typed) != "var":
                    return True
                return value is not None and self._known(file, value, depth + 1)
            return any(self._field_type(owner, text(node)) is not None for owner in self._enclosing(node))
        if kind not in ("field_access", "method_invocation"):
            return False
        holder = child(node, "object")
        origin = self._origin(file, holder, depth + 1) if holder is not None else None
        owners = self._enclosing(node)[:1] if holder is None else list(origin.names) if origin else []
        if kind == "field_access":
            return any(self._field_type(owner, text(child(node, "field"))) is not None for owner in owners)
        # A generated accessor and an external method have no declared return type here.
        name, count = text(child(node, "name")), len(_arguments(node))
        returns = {
            text(child(part, "type"))
            for info in self.classes.family(owners)
            for part in named(child(info.node, "body") or info.node)
            if part.type == "method_declaration" and text(child(part, "name")) == name and _arity(part, count)
        }
        return len(returns) == 1

    def _result(self, file: str, call: Node, depth: int) -> Origin | None:
        """The type a call returns."""
        name, holder = text(child(call, "name")), child(call, "object")
        owner = inside(self._enclosing(call)[0]) if holder is None and self._enclosing(call) else (
            self._origin(file, holder, depth + 1) if holder is not None else None)
        if owner is None:
            return None
        if not owner.names:
            plain = all(a.type in _LITERALS and a.type != "class_literal" for a in named(child(call, "arguments")))
            return OUT if plain and not owner.loose else None
        results: list[Origin | None] = []
        for info in self.classes.family(owner.names):
            for part in named(child(info.node, "body") or info.node):
                if part.type == "method_declaration" and text(child(part, "name")) == name:
                    results.append(self._typed(info.file, child(part, "type")))
            if results:
                break
        if results:
            return results[0] if len(set(results)) == 1 else None
        for prefix in ("get", "is", ""):  # an accessor that is generated from the field
            field_name = name[len(prefix):]
            if name.startswith(prefix) and field_name:
                field_name = field_name[:1].lower() + field_name[1:]
                if (found := self._field(owner, field_name, depth)) is not None:
                    return found
        return None
