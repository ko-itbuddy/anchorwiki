"""Receivers of PHP calls: typed parameters and properties, `new`, and `use` statements."""

from __future__ import annotations

from functools import cached_property

from gungye_wiki.adapters.call_graph.php_facades import Facades
from gungye_wiki.adapters.call_graph.receivers import (
    DEPTH, EXTERNAL, OUT, Classes, ClassInfo, Origin, Receivers, Target, Verdict, around, call_at, inside, outside,
)
from gungye_wiki.adapters.call_graph.sites import Site
from gungye_wiki.adapters.route_map.syntax import Node, named, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child

_CLASSES = ("class_declaration", "interface_declaration", "trait_declaration", "enum_declaration")
_FUNCTIONS = ("method_declaration", "function_definition", "anonymous_function", "arrow_function")
_CALLS = (
    "member_call_expression", "nullsafe_member_call_expression", "scoped_call_expression", "function_call_expression",
    "object_creation_expression",
)
_LITERALS = ("string", "encapsed_string", "integer", "float", "boolean", "null", "array_creation_expression")
_OWN = ("self", "static", "$this")
# Methods of Eloquent models that return a relation, a class of the framework.
_RELATIONS = frozenset(
    "hasOne hasMany belongsTo belongsToMany hasOneThrough hasManyThrough morphTo morphOne morphMany morphToMany "
    "morphedByMany".split())
# Methods of the framework's query builder that return the builder itself.
_BUILDER = frozenset("latest oldest where whereIn orderBy orderByDesc with limit take skip withTimestamps".split())

# Laravel's global helper `factory(X::class)` gives a builder; these of its methods give it back.
_FACTORY = "FactoryBuilder"
_FACTORY_STEPS = frozenset("times state states afterMaking afterCreating connection".split())


class PhpReceivers(Receivers):
    @cached_property
    def _class_names(self) -> dict[str, ClassInfo]:
        return {f"{space}\\{info.qualname}" if (space := self._namespace(info.file)) else info.qualname: info
                for group in self.classes.by_name.values() for info in group}

    @cached_property
    def _facades(self) -> Facades:
        return Facades(self._class_names, self._full, self.tree, self.codes)

    def _facade_method(self, name: str, method: str) -> tuple[Target, ...]:
        for parent in self._facades.chain(name):
            if (info := self._class_names.get(parent)) is None:
                continue
            class_name = f"{info.qualname}."
            hits = tuple(t for t in self.members if t[0] == info.file and
                         t[1].lower() == (class_name + method).lower())
            if hits:
                return hits
        return ()

    def facade(self, file: str, site: Site) -> tuple[bool, Verdict] | None:
        if site.form != "other":
            return None
        call = call_at(self.tree(file), site, _CALLS)
        scope = child(call, "scope") if call is not None and call.type == "scoped_call_expression" else None
        if scope is None or scope.type not in ("name", "qualified_name", "relative_name"):
            return None
        written = text(scope)
        result = self._facades.forward(file, written, site.name)
        if result is None:
            return None
        if result.own:
            local = self._facade_method(self._full(file, written), site.name)
            return (True, Verdict(among=local)) if local else (False, EXTERNAL)
        choices = {t for owner in result.targets for t in self._facade_method(owner, site.name)}
        if result.documented_method:
            choices.update(t for t in self.members if t[1].lower().endswith("." + site.name.lower())
                           and t not in self._facade_method(self._full(file, written), site.name))
        return result.exact, Verdict(among=tuple(sorted(choices)))

    def _collect(self, file: str, classes: Classes) -> None:
        for node in walk(self.tree(file)):
            if node.type not in _CLASSES:
                continue
            supers = [n for part in node.named_children if part.type in ("base_clause", "class_interface_clause") for n in named(part)]
            body = child(node, "body")
            supers += [n for part in (named(body) if body is not None else []) if part.type == "use_declaration" for n in named(part)]
            names = tuple(self._full(file, text(n)).rpartition("\\")[2] for n in supers if n.type in ("name", "qualified_name"))
            classes.add(ClassInfo(file, text(child(node, "name")), node, names))

    def _namespace(self, file: str) -> str:
        found = next((n for n in named(self.tree(file)) if n.type == "namespace_definition"), None)
        name = child(found, "name") if found is not None else None
        return text(name) if name is not None else ""

    def _uses(self, file: str) -> dict[str, str]:
        found: dict[str, str] = {}
        for node in named(self.tree(file)):
            if node.type != "namespace_use_declaration":
                continue
            head = next((text(n) + "\\" for n in named(node) if n.type == "namespace_name"), "")
            for clause in (n for n in walk(node) if n.type == "namespace_use_clause"):
                full = head + text(named(clause)[0])
                alias = child(clause, "alias")
                found[text(alias) if alias is not None else full.rpartition("\\")[2]] = full.lstrip("\\")
        return found

    def _full(self, file: str, name: str) -> str:
        if name.startswith("\\"):
            return name[1:]
        first, _, rest = name.partition("\\")
        if (used := self._uses(file).get(first)) is not None:
            return f"{used}\\{rest}" if rest else used
        space = self._namespace(file)
        return f"{space}\\{name}" if space else name

    def _type_named(self, file: str, name: str) -> Origin:
        full = self._full(file, name)
        for info in self.classes.by_name.get(full.rpartition("\\")[2], ()):
            space = self._namespace(info.file)
            if full == (f"{space}\\{info.qualname}" if space else info.qualname):
                return inside(info.qualname)
        return outside(full.rpartition("\\")[2])

    def _typed(self, file: str, node: Node | None) -> Origin | None:
        if node is None:
            return None
        if node.type == "optional_type":
            node = named(node)[0]
        if node.type == "primitive_type":
            return OUT if text(node) not in ("object", "mixed", "iterable", "callable") else None
        if node.type != "named_type":
            return None  # a union says too little
        name = text(node)
        return self._own(node) if name in _OWN else self._type_named(file, name)

    def _own(self, node: Node) -> Origin | None:
        around_it = around(node, (*_CLASSES, "object_creation_expression", "anonymous_class"))
        return inside(text(child(around_it, "name"))) if around_it is not None and around_it.type in _CLASSES else None

    def _judge(self, file: str, site: Site) -> Origin | Verdict | None:
        call = call_at(self.tree(file), site, _CALLS)
        if call is None:
            return None
        if site.form == "new":
            found = self._type_named(file, text(next(n for n in named(call) if n.type in ("name", "qualified_name"))))
            if not found.names:
                return EXTERNAL
            return Verdict(among=tuple(sorted((c.file, c.qualname) for n in found.names for c in self.classes.by_name[n])))
        if call.type == "function_call_expression":
            return self._top_level(site.name)
        return self._origin(file, child(call, "object") or child(call, "scope"), 0)

    def _origin(self, file: str, node: Node | None, depth: int) -> Origin | None:
        if node is None or depth > DEPTH:
            return None
        kind = node.type
        if kind == "parenthesized_expression":
            return self._origin(file, named(node)[0], depth + 1)
        if kind in _LITERALS:
            return OUT
        if kind == "relative_scope" or text(node) in _OWN:
            if text(node) != "parent":
                return self._own(node)
            own = self._own(node)
            supers = [s for n in own.names for c in self.classes.by_name.get(n, ()) for s in c.supers] if own else []
            return Origin(frozenset(supers)) if supers else None
        if kind in ("name", "qualified_name"):
            return self._type_named(file, text(node))
        if kind == "object_creation_expression":
            made = next((n for n in named(node) if n.type in ("name", "qualified_name")), None)
            if made is None or text(made) in _OWN:
                return None
            found = self._type_named(file, text(made))
            return OUT if found == OUT else found
        if kind == "variable_name":
            return self._variable(file, node, depth)
        if kind in ("member_access_expression", "nullsafe_member_access_expression"):
            owner = self._origin(file, child(node, "object"), depth + 1)
            return self._property(owner, text(child(node, "name")), depth) if owner is not None and owner.names else None
        if kind == "function_call_expression":
            name = child(node, "function")
            if text(name).lstrip("\\") == "factory" and self._top_level("factory") == EXTERNAL:
                return outside(_FACTORY)
            plain = not any(n.type in ("class_constant_access_expression", "variable_name") for n in walk(child(node, "arguments")))
            known = name is None or name.type not in ("name", "qualified_name") or self._top_level(text(name).rpartition("\\")[2]) != EXTERNAL
            return OUT if plain and not known else None
        if kind in ("member_call_expression", "nullsafe_member_call_expression", "scoped_call_expression"):
            return self._result(file, node, depth)
        return None

    def _variable(self, file: str, node: Node, depth: int) -> Origin | None:
        function = around(node, _FUNCTIONS)
        while function is not None:
            for p in named(child(function, "parameters")) if child(function, "parameters") is not None else []:
                if child(p, "name") is not None and text(child(p, "name")) == text(node):
                    return self._typed(file, child(p, "type"))
            body = child(function, "body")
            given = [n for n in walk(body) if n.type == "assignment_expression" and text(child(n, "left")) == text(node)] if body else []
            loops = [n for n in walk(body) if n.type == "foreach_statement" and any(
                text(x) == text(node) for x in named(n)[1:-1])] if body else []
            if given or loops:
                return self._origin(file, child(given[0], "right"), depth + 1) if len(given) == 1 and not loops else None
            if function.type != "arrow_function":  # a closure sees only what `use` names, typed further out
                used = next((n for n in named(function) if n.type == "anonymous_function_use_clause"), None)
                if used is None or text(node) not in [text(n) for n in walk(used)]:
                    return None
            function = around(function, _FUNCTIONS)
        return None

    def _property(self, owner: Origin, name: str, depth: int) -> Origin | None:
        for info in self.classes.family(owner.names):
            body = child(info.node, "body")
            for part in named(body) if body is not None else []:
                if part.type == "property_declaration" and any(text(n).lstrip("$").split("=")[0].strip() == name
                                                               for n in named(part) if n.type == "property_element"):
                    if (found := self._typed(info.file, child(part, "type"))) is not None:
                        return found
                if part.type == "method_declaration" and text(child(part, "name")) == "__construct":
                    for p in named(child(part, "parameters")):
                        if p.type == "property_promotion_parameter" and text(child(p, "name")).lstrip("$") == name:
                            return self._typed(info.file, child(p, "type"))
            given = [n for n in walk(info.node) if n.type == "assignment_expression" and text(child(n, "left")) == f"$this->{name}"]
            if given:
                return self._origin(info.file, child(given[0], "right"), depth + 1) if len(given) == 1 else None
        return None

    def _result(self, file: str, call: Node, depth: int) -> Origin | None:
        name = text(child(call, "name"))
        owner = self._origin(file, child(call, "object") or child(call, "scope"), depth + 1)
        if owner is not None and owner.outer == _FACTORY and not owner.names:
            return owner if name in _FACTORY_STEPS else None
        if owner is None or not owner.names:  # a framework returns the models of the source too
            return OUT if owner == OUT and name in _BUILDER else None
        for info in self.classes.family(owner.names):
            for part in named(child(info.node, "body")):
                if part.type != "method_declaration" or text(child(part, "name")) != name:
                    continue
                if child(part, "return_type") is not None:
                    return self._typed(info.file, child(part, "return_type"))
                back = [n for n in walk(part) if n.type == "return_statement"]
                return self._origin(info.file, named(back[0])[0], depth + 1) if len(back) == 1 and named(back[0]) else None
        return OUT if name in _RELATIONS else None
