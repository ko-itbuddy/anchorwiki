"""Items of a type written in TypeScript: interfaces, type aliases and classes with their decorators.

A type that this source does not declare, `any`, and every kind of type that is not followed here
become an open place.
"""

from __future__ import annotations

import posixpath
from collections.abc import Mapping
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.syntax import Node, lines, named, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.ts_calls import _CLASSES, _EXTENSIONS, _FUNCTIONS, Project, Ref, _arguments, _string
from gungye_wiki.domain.bodies import DIFFERS, EACH, LEFT_OUT, PASSED_ON, REFUSED, REQUEST, UNCONFIRMED, BodyField, OpenBody

_DECLARED = ("interface_declaration", "type_alias_declaration", "enum_declaration", *_CLASSES)
_SIMPLE = ("string", "number", "boolean", "bigint")
_NOTHING = ("null", "undefined")
_LISTS = ("Array", "ReadonlyArray")
_PASSING = ("Promise", "Observable", "Awaited")  # the value inside is what arrives
_MAPPED = ("@nestjs/mapped-types", "@nestjs/swagger", "@nestjs/graphql")
# Decorators of class-validator that a null does not pass, whatever their arguments but `groups` are.
_REFUSE_NULL = frozenset({
    "IsDefined", "IsNotEmpty", "IsString", "IsInt", "IsNumber", "IsBoolean", "IsEmail", "IsUUID", "IsDate", "IsDateString", "IsArray",
    "Length", "MinLength", "MaxLength", "Min", "Max", "IsPositive", "IsUrl"})
_DEPTH = 12


@dataclass(frozen=True)
class Type:
    ref: Ref
    given: Mapping[str, Type] = field(default_factory=dict)  # type parameter -> what stands for it here

    def at(self, node: Node) -> Type:
        return Type(self.ref.at(node), self.given)


@dataclass(frozen=True)
class Meaning:
    kind: str  # plain | list | items | void | open
    types: tuple[Type, ...] = ()  # member of a list, or the declarations that give the items
    null: bool = False
    missing: bool = False  # `undefined`


@dataclass(frozen=True)
class Rule:
    """What holds for all items of one body."""

    side: str
    sent: bool = False  # `JSON.stringify` of a client writes it
    checked: bool = False  # a `ValidationPipe` looks at its class
    transformed: bool = False  # class-transformer makes the names


@dataclass
class Out:
    fields: list[BodyField] = field(default_factory=list)
    open: list[OpenBody] = field(default_factory=list)

    def gap(self, ref: Ref, at: tuple[str, ...], detail: str) -> None:
        one = OpenBody(ref.file, *lines(ref.node), at, detail)
        if one not in self.open:
            self.open.append(one)


@dataclass(frozen=True)
class _Item:
    name: str
    symbol: str
    ref: Ref  # what declares it
    type: Type | None
    optional: bool = False
    starts: bool = False
    marks: tuple[Ref, ...] = ()  # calls of its decorators
    loose: bool = False  # `PartialType` lets every item be left out


def named_at(node: Node) -> tuple[int, int] | None:
    """Row and column of the name in a declaration of an item or a parameter."""
    name = child(node, "name") or child(node, "pattern")
    return (name.start_point[0], name.start_point[1]) if name is not None and name.type in ("identifier", "property_identifier") else None


def shown(node: Node) -> str:
    return " ".join(text(node).split())


def annotated(node: Node | None, name: str = "type") -> Node | None:
    """The type behind the colon."""
    holder = child(node, name) if node is not None else None
    return named(holder)[0] if holder is not None and holder.type == "type_annotation" and named(holder) else None


def imported(project: Project, at: Ref, name: str) -> tuple[str, str]:
    """(module, exported name) of a name that an import statement gives; ("", "") for any other."""
    found = project.lookup(name, at)
    return (found.source, found.name) if found is not None and found.kind == "import" else ("", "")


def decorators(at: Ref) -> tuple[Ref, ...]:
    """The calls `Name(...)` in the decorators inside a parameter, a property, a class or a method, or before it."""
    found = [c for c in at.node.children if c.type == "decorator"]
    before: list[Node] = []
    for one in at.node.parent.children if at.node.parent is not None and at.node.type in ("method_definition", *_CLASSES) else ():
        if one.start_byte == at.node.start_byte and one.type == at.node.type:
            break
        before = [*before, one] if one.type == "decorator" else [] if one.is_named and one.type != "comment" else before
    return tuple(at.at(named(d)[0]) for d in (*before, *found) if named(d) and named(d)[0].type == "call_expression")


def called(call: Ref) -> str:
    function = child(call.node, "function")
    return text(function) if function is not None and function.type == "identifier" else ""


class Types:
    def __init__(self, repo: str, project: Project) -> None:
        self.repo, self.project = repo, project

    # ---- where a type is declared -------------------------------------------

    @staticmethod
    def _beside(scope: Ref, name: str) -> list[Ref]:
        """Types of this name that stand directly in a file or a block."""
        found = []
        for one in named(scope.node):
            one = child(one, "declaration") or child(one, "value") or one if one.type == "export_statement" else one
            if one.type in _DECLARED and child(one, "name") is not None and text(child(one, "name")) == name:
                found.append(scope.at(one))
        return found

    def _file(self, importer: str, specifier: str) -> str | None:
        if (found := self.project.module_of(importer, specifier)) is not None:
            return found
        if not specifier.startswith("src/"):
            return None
        front = importer[: importer.index("src/")] if "src/" in importer else ""
        stem = posixpath.normpath(front + specifier)
        there = {c for c in (*(stem + e for e in _EXTENSIONS), *(f"{stem}/index{e}" for e in _EXTENSIONS)) if c in self.project.modules}
        return there.pop() if len(there) == 1 else None

    def _exported(self, file: str, name: str, depth: int = 0) -> list[Ref]:
        """The declarations that a file exports under a name, also those it takes from other files."""
        root = self.project.modules[file].root
        if depth > _DEPTH:
            return []
        whole: list[str] = []
        for one in named(root.node):
            if one.type != "export_statement":
                continue
            source, declaration = child(one, "source"), child(one, "declaration") or child(one, "value")
            clause = next((c for c in named(one) if c.type == "export_clause"), None)
            if name == "default" and declaration is not None and any(c.type == "default" for c in one.children):
                return [root.at(declaration)] if declaration.type in _DECLARED else self.declared(text(declaration), root.at(declaration), depth + 1)
            for item in named(clause) if clause is not None else ():
                if text(child(item, "alias") or child(item, "name")) != name:
                    continue
                inner = text(child(item, "name"))
                if source is None:
                    return self.declared(inner, root.at(one), depth + 1)
                there = self._file(file, _string(source))
                return self._exported(there, inner, depth + 1) if there is not None else []
            if source is not None and clause is None and not any(c.type == "namespace_export" for c in named(one)):
                whole.append(_string(source))
        if found := self._beside(root, name):
            return found
        several = [found for w in whole if (there := self._file(file, w)) is not None and (found := self._exported(there, name, depth + 1))]
        return several[0] if len(several) == 1 else []

    def declared(self, name: str, at: Ref, depth: int = 0) -> list[Ref]:
        """Every declaration of a type that a name means where it stands; [] when this source has none."""
        node = at.node
        while node is not None:
            if node.type in ("program", "statement_block") and (found := self._beside(at.at(node), name)):
                return found
            node = node.parent
        front, _, last = name.rpartition(".")
        module, original = imported(self.project, at, front or name)
        if module and (not front or original == "*"):
            there = self._file(at.file, module)
            if there is not None:
                return self._exported(there, last if front else original, depth + 1)
            return self._asked(at)
        return []

    def _asked(self, at: Ref) -> list[Ref]:
        """What the language server knows of a name whose import leads to no file by its text, as with an alias of paths."""
        site = next((n for n in reversed(list(walk(at.node))) if n.type in ("type_identifier", "identifier")), None)
        found = []
        for place in self.project._ask(at.at(site)) if site is not None else ():
            there = self.project._name_node(place) if place.file else None
            if there is not None and there.node.parent.type in _DECLARED:
                found.append(there.at(there.node.parent))
        return found

    # ---- what a type means --------------------------------------------------

    def meaning(self, at: Type, depth: int = 0) -> Meaning:
        node, kind = at.ref.node, at.ref.node.type
        if isinstance(at, _Bound):
            return Meaning("items", (at,))
        if depth > _DEPTH:
            return Meaning("open")
        if kind in ("parenthesized_type", "readonly_type"):
            return self.meaning(at.at(named(node)[0]), depth + 1)
        if kind == "predefined_type":
            return Meaning("plain" if text(node) in _SIMPLE else "void" if text(node) == "void" else "open")
        if kind == "literal_type":
            word = text(node)
            return Meaning("void", null=word == "null", missing=word == "undefined") if word in _NOTHING else Meaning("plain")
        if kind == "template_literal_type":
            return Meaning("plain")
        if kind == "array_type":
            return Meaning("list", (at.at(named(node)[0]),))
        if kind == "union_type":
            return self._union(at, depth)
        if kind == "intersection_type":
            parts = [self.meaning(at.at(n), depth + 1) for n in named(node)]
            whole = parts and all(p.kind == "items" for p in parts)
            return Meaning("items", tuple(t for p in parts for t in p.types)) if whole else Meaning("open")
        if kind == "object_type":
            return Meaning("items", (at,))
        if kind == "generic_type":
            holder = child(node, "type_arguments")
            return self._named(at, required(node, "name"), [at.at(n) for n in named(holder)] if holder is not None else [], depth)
        if kind in ("type_identifier", "nested_type_identifier", "identifier"):
            return self._named(at, node, [], depth)
        return Meaning("open")

    def _union(self, at: Type, depth: int) -> Meaning:
        parts = [self.meaning(at.at(n), depth + 1) for n in named(at.ref.node)]
        null, missing = any(p.null for p in parts), any(p.missing for p in parts)
        real = [p for p in parts if p.kind != "void"]
        if real and all(p.kind == "plain" for p in real):
            return Meaning("plain", (), null, missing)
        return Meaning(real[0].kind, real[0].types, null, missing) if len(real) == 1 else Meaning("open" if real else "void", (), null, missing)

    def _named(self, at: Type, name: Node, given: list[Type], depth: int) -> Meaning:
        word = shown(name)
        if word in at.given:
            return self.meaning(at.given[word], depth + 1)
        if self._is_parameter(at.ref, word):
            return Meaning("open")
        found = self.declared(word, at.ref.at(name))
        if not found:
            module, _ = imported(self.project, at.ref, word)
            if word in _LISTS and len(given) == 1:
                return Meaning("list", (given[0],))
            if word in _PASSING and len(given) == 1:
                return self.meaning(given[0], depth + 1)
            return Meaning("plain" if word == "Date" and not module else "open")
        if len(found) > 1:
            return Meaning("open")  # an interface written in several pieces
        one = found[0]
        if one.node.type == "enum_declaration":
            return Meaning("plain")
        holder = child(one.node, "type_parameters")
        parameters = named(holder) if holder is not None else []
        if len(given) > len(parameters):
            return Meaning("open")
        bound = {text(child(p, "name")): t for p, t in zip(parameters, given)}  # one that is not given stays unknown
        there = Type(one, bound)
        return self.meaning(there.at(required(one.node, "value")), depth + 1) if one.node.type == "type_alias_declaration" else Meaning("items", (there,))

    @staticmethod
    def _is_parameter(at: Ref, name: str) -> bool:
        node = at.node.parent
        while node is not None:
            holder = child(node, "type_parameters")
            if holder is not None and any(text(child(p, "name")) == name for p in named(holder) if child(p, "name") is not None):
                return True
            node = node.parent
        return False

    # ---- items ---------------------------------------------------------------

    def _owner(self, at: Ref) -> str:
        """The name a type is declared under; for one written in place, that of the function or alias around it."""
        names: list[str] = []
        node = at.node
        while node is not None:
            if node.type in (*_DECLARED, *_FUNCTIONS) and child(node, "name") is not None:
                names.append(text(child(node, "name")))
            elif node.type in ("variable_declarator", "property_signature", "public_field_definition") and required(node, "name").type != "object_pattern":
                names.append(text(child(node, "name")))
            node = node.parent
        return ".".join(reversed(names)) or at.file.rpartition("/")[2]

    def _family(self, at: Type, path: tuple[str, ...], out: Out, depth: int = 0) -> dict[str, _Item]:
        """The items of one declaration, with those of what it extends."""
        found: dict[str, _Item] = {}
        node, owner = at.ref.node, self._owner(at.ref)
        for parent, loose in self._above(at):
            meant = self.meaning(parent) if parent is not None and depth < _DEPTH else Meaning("open")
            if meant.kind != "items":
                out.gap(at.ref, path, f"what {owner} extends is not in this source")
                continue
            for one in meant.types:
                for name, item in self._family(one, path, out, depth + 1).items():
                    found[name] = _Item(item.name, item.symbol, item.ref, item.type, item.optional or loose, item.starts, item.marks, item.loose or loose)
        for one in named(node if node.type == "object_type" else required(node, "body")):
            ref = at.ref.at(one)
            if one.type in ("property_signature", "public_field_definition"):
                signs = {c.type for c in one.children}
                label = required(one, "name")
                if signs & {"static", "declare"} and "static" in signs or label.type == "private_property_identifier":
                    continue
                if label.type not in ("property_identifier", "string"):
                    out.gap(ref, path, f"{owner}: a computed name")
                    continue
                name, kind = _string(label) if label.type == "string" else text(label), annotated(one)
                found[name] = _Item(name, f"{owner}.{name}", ref, at.at(kind) if kind is not None else None, "?" in signs,
                                    child(one, "value") is not None, decorators(ref))
            elif one.type in ("index_signature", "call_signature", "construct_signature"):
                out.gap(ref, path, f"{owner}: names that are not listed")
            elif one.type == "method_definition" and text(required(one, "name")) == "constructor":
                for parameter in named(child(one, "parameters")):
                    if any(c.type in ("accessibility_modifier", "readonly") for c in parameter.children):
                        name, kind = text(child(parameter, "pattern")), annotated(parameter)
                        found[name] = _Item(name, f"{owner}.{name}", at.ref.at(parameter), at.at(kind) if kind is not None else None,
                                            parameter.type == "optional_parameter", child(parameter, "value") is not None)
        return found

    def _above(self, at: Type) -> list[tuple[Type | None, bool]]:
        """(what it extends, None when that is not a plain name; whether every item may be left out)"""
        node = at.ref.node
        if node.type == "interface_declaration":
            return [(at.at(n), False) for c in named(node) if c.type == "extends_type_clause" for n in named(c)]
        clause = next((c for h in named(node) if h.type == "class_heritage" for c in named(h) if c.type == "extends_clause"), None)
        if clause is None:
            return []
        value, holder = required(clause, "value"), child(clause, "type_arguments")
        if value.type == "call_expression":
            given = _arguments(value)
            partial = called(at.ref.at(value)) == "PartialType" and imported(self.project, at.ref, "PartialType")[0] in _MAPPED
            return [(at.at(given[0]) if partial and len(given) == 1 and given[0].type == "identifier" else None, partial)]
        if value.type != "identifier":
            return [(None, False)]
        if holder is None:
            return [(at.at(value), False)]
        found = self.declared(text(value), at.ref.at(value))
        parameters = child(found[0].node, "type_parameters") if len(found) == 1 else None
        if parameters is None:
            return [(None, False)]
        bound = {text(child(p, "name")): at.at(n) for p, n in zip(named(parameters), named(holder))}
        return [(_Bound(found[0], bound), False)]

    def items(self, at: Type, path: tuple[str, ...], rule: Rule, out: Out, seen: tuple[tuple[str, int, int], ...] = ()) -> Meaning:
        """Add everything below a type."""
        meant = self.meaning(at)
        if meant.kind == "open":
            out.gap(at.ref, path, shown(at.ref.node))
        elif meant.kind == "list":
            self.items(meant.types[0], (*path, EACH), rule, out, seen)
        elif meant.kind == "items":
            keys = tuple(t.ref.ident for t in meant.types)
            if any(k in seen for k in keys):
                return meant  # it holds itself: its items are listed already
            found: dict[str, _Item] = {}
            for one in meant.types:
                found.update(self._family(one, path, out))
            for item in found.values():
                self._item(item, path, rule, out, (*seen, *keys))
        return meant

    def _marks(self, item: _Item, module: str) -> dict[str, Ref]:
        return {n: m for m in item.marks if (n := called(m)) and imported(self.project, m, n)[0] == module}

    def _name(self, item: _Item, rule: Rule) -> str | None:
        """Its name in JSON; "" for one that is not in the body, None when it is not certain."""
        marks = self._marks(item, "class-transformer")
        if "Exclude" in marks:
            return "" if rule.transformed and not _arguments(marks["Exclude"].node) else None
        if (told := marks.get("Expose")) is None or not (given := _arguments(told.node)):
            return item.name
        literal = self.project.object_literal(told.at(given[0]))
        entries, spreads = self.project.entries(literal) if literal is not None else ({}, [told])
        if spreads or not entries.keys() <= {"name"}:
            return None
        if (name := entries.get("name")) is None:
            return item.name
        return _string(name.node) if rule.transformed and name.node.type == "string" else None

    def _item(self, item: _Item, path: tuple[str, ...], rule: Rule, out: Out, seen: tuple[tuple[str, int, int], ...]) -> None:
        name = self._name(item, rule)
        if name == "":
            return
        if name is None:
            out.gap(item.ref, path, f"{item.symbol}: its name in JSON is not certain")
            return
        here = (*path, name)
        if item.type is None:
            out.fields.append(BodyField(self.repo, item.ref.file, *lines(item.ref.node), item.symbol, here, "", None, named_at=named_at(item.ref.node)))
            out.gap(item.ref, here, item.symbol)
            return
        meant = self.meaning(item.type)
        missing = item.optional or meant.missing
        nullable = None if meant.kind == "open" else missing or meant.null
        checks = self._marks(item, "class-validator")
        inner = Rule(rule.side, rule.sent, rule.checked and "ValidateNested" in checks and "Type" in self._marks(item, "class-transformer"), rule.transformed)
        out.fields.append(BodyField(self.repo, item.ref.file, *lines(item.ref.node), item.symbol, here, shown(item.type.ref.node), nullable,
                                    self._if_empty(item, rule, checks, missing, meant.null), named_at(item.ref.node)))
        self.items(item.type, here, inner, out, seen)

    def _if_empty(self, item: _Item, rule: Rule, checks: dict[str, Ref], missing: bool, null: bool) -> str:
        if rule.sent:
            return DIFFERS if missing and null else LEFT_OUT if missing else PASSED_ON if null else UNCONFIRMED
        if rule.side != REQUEST or not rule.checked or item.loose or checks.keys() & {"IsOptional", "ValidateIf"}:
            return UNCONFIRMED
        if self._marks(item, "class-transformer").keys() & {"Transform"}:
            return UNCONFIRMED  # it may put something in place of an empty value
        sure = any(n in _REFUSE_NULL and not any(text(w) in ("groups", "always") for w in walk(m.node)) for n, m in checks.items())
        return (DIFFERS if item.starts else REFUSED) if sure else UNCONFIRMED


@dataclass(frozen=True)
class _Bound(Type):
    """A class that is extended with its type arguments: they are bound already."""
