"""Which function reads or changes a MongoDB collection, through Mongoose.

A collection is named only where the code proves its name: the argument of `model`, the option of the
schema, or the rule of Mongoose for the name of the model. What the code does not prove is a gap.
Models are followed through files that load Mongoose with `import`; nothing is run.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, lines, named, parse, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.ts_calls import Project, Ref, Symbol, _arguments, _string, _unwrap, enclosing_function
from kagkit.adapters.table_access.mongoose_names import IMPORTS, REQUIRES, collection_of
from kagkit.adapters.table_access.typescript import _value
from kagkit.domain.db_schema import TableName
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.table_access import (
    CALL,
    CREATE,
    DELETE,
    EITHER,
    MONGO_BASE,
    READ,
    UPDATE,
    WRITE,
    Access,
    NamedAt,
    NamedTable,
    Spot,
    TableUse,
    Unsure,
    mark,
)

_CODE = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")

# What a call of a model, or of a query of it, does: tried word by word against Mongoose 9.13.6
# (lib/model.js, lib/query.js). `count`, `remove`, `update` and `..AndRemove` are words of older releases.
_READS = frozenset("""find findOne findById exists count countDocuments estimatedDocumentCount distinct aggregate
    findAndCount""".split())
_EFFECTS = {
    **dict.fromkeys("create insertMany insertOne".split(), CREATE),
    **dict.fromkeys("updateOne updateMany replaceOne findOneAndUpdate findByIdAndUpdate findOneAndReplace update".split(), UPDATE),
    **dict.fromkeys("deleteOne deleteMany findOneAndDelete findByIdAndDelete remove findOneAndRemove findByIdAndRemove".split(), DELETE),
}
_WORDS = _READS | frozenset(_EFFECTS) | {"bulkWrite", "bulkSave"}
_BULK = {"insertOne": CREATE, "updateOne": UPDATE, "updateMany": UPDATE, "replaceOne": UPDATE, "deleteOne": DELETE, "deleteMany": DELETE}
_STAGE_CALLS = frozenset("lookup graphLookup unionWith out merge facet append pipeline".split())  # of an Aggregate
_ENDS = frozenset("exec then catch finally cursor toArray".split())  # what comes after them is no query
_SAME_SCHEMA = frozenset("set plugin pre post index add clone".split())  # give the schema they are called on

_WRAPPERS = ("parenthesized_expression", "non_null_expression", "as_expression", "satisfies_expression", "type_assertion")
_FUNCTIONS = ("function_expression", "function_declaration", "arrow_function", "method_definition", "generator_function")
_NOTHING = ("null", "undefined")
Connection = tuple[str, int, int]
_DEFAULT: Connection = ("", 0, 0)  # the connection of `mongoose` itself
_OPEN = "open"  # an option that may be set: nobody can say from the code

_SITES = re.compile(rf"\.\s*(?:{'|'.join(sorted(_WORDS))})\s*(?:<[^<>()]*>)?\(")
_PIPELINE = "aggregate(): the pipeline is no literal"
_NAMELESS = "model name from a variable"
_OUTSIDE = "model given from outside"
_UPSERT = "options from a variable: it may also create"
_BULK_WHY = "the list of operations is not in the code"


@dataclass(frozen=True)
class SchemaAt:
    ident: tuple[str, int, int]
    definition: Ref | None
    options: Ref | None = None
    made: bool = False  # `new Schema(..)`; else a plain object


@dataclass(frozen=True)
class Model:
    name: str
    connection: Connection | None = _DEFAULT  # None: the code does not say which
    collection: str = ""  # empty: not proven, `why` says so
    named: NamedAt | None = None
    schema: SchemaAt | None = None
    why: str = ""
    missing: bool = False  # asked for by a name that no `model` call of this source gives


@dataclass(frozen=True)
class Use:
    """A use of a collection, before it is known whether two connections have one of its name."""

    spot: Spot
    rel: str
    collection: str
    named: NamedAt | None
    said: str = ""
    why: str = ""


def _plain(node: Node) -> Node:
    """Without brackets and casts. An `await` stays: what comes out of one is no query."""
    while node.type in _WRAPPERS and named(node):
        node = named(node)[-1 if node.type == "type_assertion" else 0]
    return node


class MongooseReader:
    name = "mongoose"
    version = f"1+{grammar_version('tree-sitter-typescript')}"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith((".d.ts", ".min.js")) or not rel_path.endswith(_CODE):
            return None
        return "typescript" if rel_path.endswith((".ts", ".tsx", ".mts", ".cts")) else "javascript"

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(len(_SITES.findall(source)) for source in files.values() if "mongoose" in source)

    def read(self, files: dict[str, str]) -> TableUse:
        use = TableUse()
        if not any("mongoose" in source for source in files.values()):
            return use
        old = {name for name, source in files.items() if REQUIRES.search(source) and not IMPORTS.search(source)}
        _Reader({name: source for name, source in files.items() if name not in old}, use).run()
        # With nothing else found, the note that nothing was read says it: see `count_sites`.
        if use.accesses or use.unsure:
            for name in sorted(old):
                if self.count_sites({name: files[name]}):
                    spot = Spot(name, "", "function", (1, 1), 1, 1)
                    use.unsure.append(Unsure(spot, EITHER, "mongoose is loaded with require: the file is not read"))
        use.accesses, use.unsure = list(dict.fromkeys(use.accesses)), list(dict.fromkeys(use.unsure))
        return use


class _Reader:
    def __init__(self, files: dict[str, str], use: TableUse) -> None:
        self.use = use
        self.project = Project()
        for name, source in one_by_one(sorted(files.items())):
            try:
                self.project.load(name, parse("typescript" if name.endswith((".ts", ".mts", ".cts")) else "tsx", source))
                use.files += 1
            except ParseFailed as error:
                use.unread[name] = f"parse_error: {error}"
        self.definitions: dict[tuple[str, int, int], tuple[Model, Ref]] = {}
        self.uses: list[Use] = []
        self.targets: list[tuple[Connection | None, str, NamedAt]] = []  # collections that pipelines name
        self.sets: dict[tuple, list[tuple[str | None, NamedAt]]] = {}  # schema -> each `collection` set on it
        self.virtuals: dict[tuple, dict[str, Ref]] = {}  # schema -> path -> ref
        self.methods: dict[tuple[str, int, int], bool] = {}  # function of a schema -> it is a middleware
        self.rules: set[bool] = set()  # `pluralize(..)`: True switches the rule off, False replaces it
        self.gapped: set[str] = set()  # reasons of unnamed models that a use has said

    def run(self) -> None:
        nodes = [m.root.at(n) for m in self.project.modules.values() for n in walk(m.root.node)]
        calls = [at for at in nodes if at.node.type == "call_expression"]
        for at in calls:
            self._pluralize(at)
        for at in nodes:
            if at.node.type == "call_expression":
                self._schema_call(at)
            elif at.node.type == "assignment_expression":
                self._schema_assignment(at)
            elif at.node.type == "new_expression":
                self._schema_options(at)
        for at in calls:
            if (made := self._model_call(at)) is not None and len(made[1]) > 1:
                self._define(at)
        for at in calls:
            self._call(at)
        self._finish()

    def _finish(self) -> None:
        connections: dict[str, set[Connection]] = {}
        for model, _ in self.definitions.values():
            if model.collection and model.connection is not None:
                connections.setdefault(model.collection, set()).add(model.connection)
        for connection, collection, _ in self.targets:
            connections.setdefault(collection, set()).add(connection or _DEFAULT)
        two = {collection for collection, found in connections.items() if len(found) > 1}
        for model, _ in self.definitions.values():
            if model.collection and not model.why and model.collection not in two and model.named:
                self.use.named.append(NamedTable(TableName("", model.collection), model.named, base=MONGO_BASE))
        for _, collection, named_at in self.targets:
            if collection not in two:
                self.use.named.append(NamedTable(TableName("", collection), named_at, base=MONGO_BASE))
        for one in self.uses:
            if one.collection in two:
                self.use.unsure.append(Unsure(one.spot, one.rel, f"two connections have a collection {one.collection}"))
            else:
                self.use.accesses.append(Access(
                    one.spot, one.rel, TableName("", one.collection), MONGO_BASE, one.named, one.said, one.why))
        for model, at in self.definitions.values():
            if model.why and model.why not in self.gapped:
                self.use.unsure.append(Unsure(self._spot(at), EITHER, model.why))

    # results

    def _spot(self, at: Ref) -> Spot:
        name, where = enclosing_function(at)
        return Spot(at.file, name, "function", where if name else (1, 1), *lines(at.node))

    def _gap(self, at: Ref, rel: str, raw: str) -> None:
        self.gapped.add(raw)
        self.use.unsure.append(Unsure(self._spot(at), rel, raw))

    def _emit(self, at: Ref, rel: str, model: Model, said: str = "", why: str = "") -> None:
        if model.why:
            return self._gap(at, rel, model.why)
        self.uses.append(Use(self._spot(at), rel, model.collection, model.named, "" if rel == READ else said, why))

    # names

    def _follow(self, importer: str, name: str, specifier: str, seen: set[tuple[str, str]]) -> Symbol | None:
        """The declaration behind an import from a file of this source, also through files that only pass it on."""
        target = self.project.module_of(importer, specifier)
        if target is None or (target, name) in seen:
            return None
        seen.add((target, name))
        root = self.project.modules[target].root
        exported = self.project.exports(target).get(name)
        if isinstance(exported, Ref):
            kind = "func" if exported.node.type in _FUNCTIONS else "class" if exported.node.type == "class" else "var"
            return Symbol(kind, exported, owner=root if kind == "var" else None)
        if isinstance(exported, str) and (found := self.project.table(root).get(exported)) is not None:
            return found if found.kind != "import" or found.name == "*" or found.source == "mongoose" \
                else self._follow(target, found.name, found.source, seen) or found
        passed: list[Symbol] = []
        for statement in named(root.node):
            source = child(statement, "source") if statement.type == "export_statement" else None
            if source is None:
                continue
            clause = next((c for c in named(statement) if c.type == "export_clause"), None)
            if clause is None:
                if any(c.type == "*" for c in statement.children):
                    passed.append(self._follow(target, name, _string(source), seen))
                continue
            for item in named(clause):
                local = child(item, "name")
                if text(child(item, "alias") or local) == name:
                    passed.append(self._follow(target, text(local), _string(source), seen))
        found_all = [one for one in passed if one is not None]
        return found_all[0] if len(found_all) == 1 else None

    def _resolve(self, name: str, at: Ref) -> Symbol | None:
        found = self.project.lookup(name, at)
        if found is None or found.kind != "import" or found.name == "*" or found.source == "mongoose":
            return found
        return self._follow(at.file, found.name, found.source, set()) or found

    def _values(self, symbol: Symbol, name: str) -> list[Ref]:
        """Every value that a variable gets."""
        if symbol.kind != "var":
            return []
        values = [symbol.ref] if symbol.ref is not None else []
        if symbol.ref is not None:
            declared = symbol.ref.node.parent
            if declared is None or declared.type != "variable_declarator":
                return values  # the value of `export default`
            name = text(child(declared, "name"))
        if symbol.owner is not None:
            values += [symbol.owner.at(child(n, "right")) for n in self.project.assignments(symbol.owner, name)]
        return [v for v in values if v.node.type not in _NOTHING]

    def _value_of(self, at: Ref) -> Ref | None:
        """The one value of the variable named here."""
        symbol = self._resolve(text(at.node), at)
        values = self._values(symbol, text(at.node)) if symbol is not None else []
        return values[0] if len(values) == 1 else None

    def _taken(self, name: str, at: Ref) -> tuple[str, Ref] | None:
        """(property, value) for `const { property: name } = value`."""
        node = at.node
        while node is not None:
            if node.type in ("program", "statement_block"):
                for statement in named(node):
                    declaration = child(statement, "declaration") if statement.type == "export_statement" else statement
                    if declaration is None or declaration.type not in ("lexical_declaration", "variable_declaration"):
                        continue
                    for item in named(declaration):
                        pattern, value = child(item, "name"), child(item, "value")
                        if pattern is None or value is None or pattern.type != "object_pattern":
                            continue
                        for part in named(pattern):
                            if part.type == "shorthand_property_identifier_pattern" and text(part) == name:
                                return name, at.at(value)
                            if part.type == "pair_pattern" and text(child(part, "value")) == name:
                                return text(child(part, "key")), at.at(value)
            node = node.parent
        return None

    def _member(self, at: Ref) -> tuple[str, Ref] | None:
        """What `a.name` is: ("value" | "type", node)."""
        holder, name = child(at.node, "object"), child(at.node, "property")
        if name is None or holder is None:
            return None
        if holder.type == "identifier":
            symbol = self.project.lookup(text(holder), at)
            if symbol is not None and symbol.kind == "import" and symbol.name == "*":
                found = self._follow(at.file, text(name), symbol.source, set())
                values = self._values(found, text(name)) if found is not None else []
                return ("value", values[0]) if len(values) == 1 else None
        if holder.type == "this":
            held = self.project.member(at)
            return held if held is not None and held[0] in ("value", "type") else None
        literal = self.project.object_literal(at.at(holder))
        entry = self.project.entries(literal)[0].get(text(name)) if literal is not None else None
        return ("value", entry) if entry is not None else None

    def _mongoose(self, at: Ref, depth: int = 0) -> str | None:
        """What of the module `mongoose` an expression is: "" the module itself, "Schema", "model", .."""
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 8:
            return None
        if node.type in ("identifier", "shorthand_property_identifier"):
            symbol = self._resolve(text(node), at)
            if symbol is None:
                return None
            if symbol.kind == "import":
                if symbol.source != "mongoose":
                    return None
                return "" if symbol.name in ("default", "*") else symbol.name
            if symbol.kind == "value":
                taken = self._taken(text(node), at)
                return taken[0] if taken is not None and self._mongoose(taken[1], depth + 1) == "" else None
            values = self._values(symbol, text(node))
            return self._mongoose(values[0], depth + 1) if len(values) == 1 else None
        if node.type != "member_expression":
            return None
        front = self._mongoose(at.at(child(node, "object")), depth + 1)
        if front is None:
            return None
        name = text(child(node, "property"))
        return f"{front}.{name}" if front else name

    def _constant(self, at: Ref, depth: int = 0) -> str | None:
        """A literal text, or a constant of this source that holds one."""
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 8:
            return None
        if node.type == "string":
            return _string(node)
        if node.type == "template_string":
            return None if any(c.type == "template_substitution" for c in node.named_children) else text(node)[1:-1]
        if node.type in ("identifier", "shorthand_property_identifier"):
            value = self._value_of(at)
            return self._constant(value, depth + 1) if value is not None else None
        if node.type == "member_expression":
            held = self._member(at)
            return self._constant(held[1], depth + 1) if held is not None and held[0] == "value" else None
        return None

    def _option(self, literal: Ref, key: str, depth: int = 0) -> Ref | str | None:
        """The value of one property of an object literal; _OPEN when the code does not say whether it is set."""
        found: Ref | str | None = None
        if depth > 6:
            return _OPEN
        for entry in named(literal.node):
            if entry.type == "spread_element":
                inner = self.project.object_literal(literal.at(named(entry)[0]))
                got = self._option(inner, key, depth + 1) if inner is not None else _OPEN
                found = found if got is None else got
            elif (prop := self.project.property_of(literal, entry)) is not None:
                if prop[0] == key:
                    found = prop[1]
            elif entry.type == "pair":
                found = _OPEN  # a computed key
        return found

    # connections and schemas

    def _connection(self, at: Ref, depth: int = 0) -> Connection | None:
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 8:
            return None
        if self._mongoose(at) in ("", "connection"):
            return _DEFAULT
        if node.type == "identifier":
            value = self._value_of(at)
            return self._connection(value, depth + 1) if value is not None else None
        if node.type == "call_expression":
            function = _unwrap(child(node, "function"))
            known = self._mongoose(at.at(function))
            if known == "createConnection":
                return at.ident
            if known == "connect":
                return _DEFAULT
            if function.type != "member_expression":
                return None
            front = self._connection(at.at(child(function, "object")), depth + 1)
            name = text(child(function, "property"))
            if front is None or name not in ("useDb", "asPromise"):
                return None
            return at.ident if name == "useDb" else front
        if node.type == "member_expression":
            held = self._member(at)
            return self._connection(held[1], depth + 1) if held is not None and held[0] == "value" else None
        return None

    def _schema(self, at: Ref, depth: int = 0) -> SchemaAt | None:
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 8:
            return None
        if node.type == "object":
            return SchemaAt(at.ident, at)
        if node.type == "new_expression":
            if self._mongoose(at.at(child(node, "constructor"))) != "Schema":
                return None
            args = _arguments(node)
            return SchemaAt(at.ident, at.at(args[0]) if args else None,
                            at.at(args[1]) if len(args) > 1 and args[1].type not in _NOTHING else None, True)
        if node.type in ("identifier", "shorthand_property_identifier"):
            value = self._value_of(at)
            return self._schema(value, depth + 1) if value is not None else None
        if node.type == "call_expression":
            function = _unwrap(child(node, "function"))
            if function.type == "member_expression" and text(child(function, "property")) in _SAME_SCHEMA:
                return self._schema(at.at(child(function, "object")), depth + 1)
            return None
        if node.type == "member_expression":
            if text(child(node, "property")) == "schema":
                model = self._model(at.at(child(node, "object")), depth + 1)
                if model is not None:
                    return model.schema
            held = self._member(at)
            return self._schema(held[1], depth + 1) if held is not None and held[0] == "value" else None
        return None

    def _pluralize(self, at: Ref) -> None:
        args = _arguments(at.node)
        if args and self._mongoose(at.at(_unwrap(child(at.node, "function")))) == "pluralize":
            self.rules.add(args[0].type in _NOTHING)

    def _function_of_schema(self, at: Ref, middleware: bool) -> None:
        node = _unwrap(at.node)
        if node.type in _FUNCTIONS:
            self.methods[at.at(node).ident] = middleware
        elif (literal := self.project.object_literal(at.at(node))) is not None:
            for value in self.project.entries(literal)[0].values():
                self.methods[value.ident] = middleware

    def _set_collection(self, schema: SchemaAt, value: Ref) -> None:
        self.sets.setdefault(schema.ident, []).append((self._constant(value), NamedAt(value.file, *lines(value.node))))

    def _schema_call(self, at: Ref) -> None:
        function, args = _unwrap(child(at.node, "function")), _arguments(at.node)
        if function.type != "member_expression" or not args:
            return
        word = text(child(function, "property"))
        if word not in ("set", "virtual", "static", "method", "pre", "post"):
            return
        schema = self._schema(at.at(child(function, "object")))
        if schema is None or not schema.made:
            return
        if word == "set" and len(args) > 1:
            key = self._constant(at.at(args[0]))
            if key is None or key == "collection":
                self._set_collection(schema, at.at(args[1]))
        elif word == "virtual" and len(args) > 1:
            path = self._constant(at.at(args[0]))
            options = self.project.object_literal(at.at(args[1]))
            ref = self._option(options, "ref") if options is not None else None
            if path is not None and isinstance(ref, Ref):
                self.virtuals.setdefault(schema.ident, {})[path] = ref
        elif word != "virtual" and word != "set":
            for given in args[1:]:
                self._function_of_schema(at.at(given), word in ("pre", "post"))

    def _schema_assignment(self, at: Ref) -> None:
        left, right = child(at.node, "left"), child(at.node, "right")
        if left is None or left.type != "member_expression":
            return
        holder, name = child(left, "object"), text(child(left, "property"))
        if name in ("statics", "methods", "query"):  # `schema.statics = {..}`
            holder, name = left, ""
        if holder.type != "member_expression":
            return
        part = text(child(holder, "property"))
        if part not in ("statics", "methods", "query", "options"):
            return
        schema = self._schema(at.at(child(holder, "object")))
        if schema is None or not schema.made:
            return
        if part != "options":
            self._function_of_schema(at.at(right), False)
        elif name == "collection":
            self._set_collection(schema, at.at(right))

    def _schema_options(self, at: Ref) -> None:
        schema = self._schema(at)
        if schema is None or schema.options is None:
            return
        literal = self.project.object_literal(schema.options)
        for key in ("statics", "methods", "query"):
            found = self._option(literal, key) if literal is not None else None
            if isinstance(found, Ref):
                self._function_of_schema(found, False)

    def _collection_of_schema(self, schema: SchemaAt) -> tuple[str, NamedAt] | str | None:
        """(name, where it is said), _OPEN when it may be set and the code does not say how, or None."""
        said: list[tuple[str | None, NamedAt]] = []
        if schema.options is not None:
            literal = self.project.object_literal(schema.options)
            found = self._option(literal, "collection") if literal is not None else _OPEN
            if found == _OPEN:
                return _OPEN
            if isinstance(found, Ref):
                said.append((self._constant(found), NamedAt(found.file, *lines(found.node))))
        said += self.sets.get(schema.ident, [])
        if not said:
            return None
        names = {name for name, _ in said}
        only = next(iter(names))
        return (only, said[-1][1]) if len(names) == 1 and only else _OPEN

    # models

    def _model_call(self, at: Ref) -> tuple[Connection | None, list[Node]] | None:
        """(connection, arguments) when this call is `model(..)` of Mongoose."""
        function, args = _unwrap(child(at.node, "function")), _arguments(at.node)
        if self._mongoose(at.at(function)) == "model":
            return _DEFAULT, args
        if function.type != "member_expression" or text(child(function, "property")) != "model":
            return None
        connection = self._connection(at.at(child(function, "object")))
        if connection is not None:
            return connection, args
        schema = self._schema(at.at(args[1])) if len(args) > 1 else None
        return (None, args) if schema is not None and schema.made else None

    def _define(self, at: Ref) -> Model:
        if at.ident in self.definitions:
            return self.definitions[at.ident][0]
        connection, args = self._model_call(at)  # type: ignore[misc]
        name = self._constant(at.at(args[0]))
        said = name or _NAMELESS
        self.definitions[at.ident] = (Model(name or "", connection, why=said), at)  # for a schema that asks for itself
        schema = self._schema(at.at(args[1]))
        here = NamedAt(at.file, *lines(at.node))
        given = args[2] if len(args) > 2 and args[2].type not in _NOTHING else None
        if given is None and args[1].type == "string":
            given = args[1]
        collection, named_at, why = "", None, ""
        if connection is None:
            why = f"{said}: a model of an unknown connection"
        elif given is not None:
            collection, named_at = self._constant(at.at(given)) or "", here
        elif schema is not None:
            found = self._collection_of_schema(schema)
            if isinstance(found, tuple):
                collection, named_at = found
            elif found is None and name and False not in self.rules:
                collection = name if True in self.rules else collection_of(name)
                named_at = NamedAt(here.file, here.line, here.line_end, name)
        if not collection:
            why = why or said
        model = Model(name or "", connection, collection, named_at, schema, why)
        self.definitions[at.ident] = (model, at)
        return model

    def _by_name(self, name: str | None, connection: Connection | None) -> Model:
        if not name:
            return Model("", connection, why=_NAMELESS)
        found = [model for model, _ in self.definitions.values() if model.name == name]
        found = [model for model in found if model.connection == connection] or found
        if not found:
            return Model(name, connection, why=f"{name}: no model of this name in this source", missing=True)
        if len({(model.connection, model.collection, model.why) for model in found}) > 1:
            return Model(name, connection, why=f"{name}: more than one model has this name")
        return found[0]

    def _either(self, found: list[Model | None], why: str) -> Model | None:
        """One model out of several expressions: only when each of them is a model, and all the same one."""
        models = [model for model in found if model is not None]
        if not models:
            return None
        known = [model for model in models if not model.missing]
        same = {(model.connection, model.collection, model.why) for model in known}
        if len(models) == len(found) and len(same) <= 1:
            return (known or models)[0]
        return Model(models[0].name, models[0].connection, why=why)

    def _registry(self, at: Ref, depth: int = 0) -> Connection | None:
        """The connection whose `models` this expression is."""
        node = _unwrap(at.node)
        at = at.at(node)
        if self._mongoose(at) == "models":
            return _DEFAULT
        if node.type == "member_expression" and text(child(node, "property")) == "models":
            return self._connection(at.at(child(node, "object")))
        if node.type == "identifier" and depth < 4:
            value = self._value_of(at)
            return self._registry(value, depth + 1) if value is not None else None
        return None

    def _outside(self, declared: Ref) -> Model | None:
        """A `Model<..>` that a parameter or a field is declared as."""
        kind = child(declared.node, "type")
        if kind is not None and self._mongoose_type(declared.at(kind))[0] == "Model":
            return Model("", None, why=_OUTSIDE)
        return None

    def _mongoose_type(self, at: Ref) -> tuple[str, Node | None]:
        """(name in mongoose, first type argument) of a written type; ("", None) for another type."""
        node = at.node
        while node.type in ("type_annotation", "parenthesized_type", "readonly_type") and named(node):
            node = named(node)[0]
        given = None
        if node.type == "generic_type":
            holder = next((c for c in named(node) if c.type == "type_arguments"), None)
            given = named(holder)[0] if holder is not None and named(holder) else None
            node = child(node, "name") or named(node)[0]
        front, _, last = text(node).partition(".")
        symbol = self.project.lookup(front, at.at(node))
        if symbol is None or symbol.kind != "import" or symbol.source != "mongoose":
            return "", None
        return (last if symbol.name in ("default", "*") else symbol.name), given

    def _model(self, at: Ref, depth: int = 0) -> Model | None:
        """The model that an expression stands for."""
        node = _unwrap(at.node)
        at = at.at(node)
        if depth > 12:
            return None
        if node.type in ("identifier", "shorthand_property_identifier"):
            symbol = self._resolve(text(node), at)
            if symbol is None:
                return None
            if symbol.kind == "param":
                return self._outside(symbol.ref)
            if symbol.kind == "value":
                taken = self._taken(text(node), at)
                registry = self._registry(taken[1]) if taken is not None else None
                return self._by_name(taken[0], registry) if registry is not None else None
            values = self._values(symbol, text(node))
            found = self._either([self._model(v, depth + 1) for v in values], "a model of a variable with several values")
            if found is not None or symbol.ref is None:
                return found
            declared = symbol.ref.node.parent
            return self._outside(symbol.ref.at(declared)) if declared is not None else None
        if node.type == "call_expression":
            made = self._model_call(at)
            if made is not None:
                if len(made[1]) > 1:
                    return self._define(at)
                return self._by_name(self._constant(at.at(made[1][0])), made[0]) if made[1] else None
            function = _unwrap(child(node, "function"))
            if function.type == "member_expression" and text(child(function, "property")) == "discriminator":
                base = self._model(at.at(child(function, "object")), depth + 1)
                return Model(base.name, base.connection, why="a model from a discriminator") if base is not None else None
            return None
        if node.type == "member_expression":
            registry = self._registry(at.at(child(node, "object")))
            if registry is not None:
                return self._by_name(text(child(node, "property")), registry)
            held = self._member(at)
            if held is None:
                return None
            return self._model(held[1], depth + 1) if held[0] == "value" else self._outside(held[1])
        if node.type == "subscript_expression":
            registry = self._registry(at.at(child(node, "object")))
            index = child(node, "index")
            return self._by_name(self._constant(at.at(index)), registry) if registry is not None and index is not None else None
        sides: list[Node] = []
        if node.type == "binary_expression" and text(child(node, "operator")) in ("||", "??"):
            sides = [child(node, "left"), child(node, "right")]
        elif node.type == "ternary_expression":
            sides = [child(node, "consequence"), child(node, "alternative")]
        if sides:
            return self._either([self._model(at.at(s), depth + 1) for s in sides], "a model from one of two expressions")
        if node.type == "assignment_expression":
            return self._model(at.at(child(node, "right")), depth + 1)
        return None

    def _query(self, at: Ref, busy: frozenset = frozenset()) -> tuple[Model | None, tuple[str, ...]] | None:
        """(model, calls made so far) when the expression is a model or a query of one that has not run.

        A model of None stands for a variable that is its own value, as in `q = q.sort()`.
        """
        node = _plain(at.node)
        at = at.at(node)
        if node.type == "await_expression" or len(busy) > 12:
            return None
        if node.type == "call_expression":
            function = _unwrap(child(node, "function"))
            if function.type == "member_expression" and self._model_call(at) is None:
                inner = self._query(at.at(child(function, "object")), busy)
                if inner is not None:
                    name = text(child(function, "property"))
                    return None if name in _ENDS else (inner[0], (*inner[1], name))
        elif node.type == "member_expression" and text(child(node, "property")) == "collection":
            model = self._model(at.at(child(node, "object")))
            if model is not None:
                return model, ()
        model = self._model(at)
        if model is not None:
            return model, ()
        if node.type != "identifier":
            return None
        symbol = self._resolve(text(node), at)
        if symbol is None or symbol.kind != "var":
            return None
        key = symbol.ref.ident if symbol.ref is not None else (at.file, text(node))
        if key in busy:
            return None, ()
        found = [self._query(v, busy | {key}) for v in self._values(symbol, text(node))]
        known = [one for one in found if one is None or one[0] is not None]
        model = self._either([one[0] if one else None for one in known], "a query of a variable with several values")
        return (model, tuple(w for one in found if one for w in one[1])) if model is not None else None

    # calls

    def _call(self, at: Ref) -> None:
        function = _unwrap(child(at.node, "function"))
        if function.type != "member_expression":
            return
        word, holder, args = text(child(function, "property")), at.at(child(function, "object")), _arguments(at.node)
        if self._on_this(at, word, holder):
            return
        if word == "populate":
            return self._populate(at, holder, args)
        if word not in _WORDS and word not in _STAGE_CALLS and word != "drop":
            return
        query = self._query(holder)
        if query is None or query[0] is None:
            return
        model, chain = query
        collection_itself = _plain(holder.node).type == "member_expression" and text(child(_plain(holder.node), "property")) == "collection"
        if "aggregate" in chain:
            if word in _STAGE_CALLS:
                self._stage_call(at, model, word, args)
        elif word in _WORDS:
            self._word(at, model, word, args)
        elif word == "drop" and collection_itself:
            self._emit(at, DELETE, model, word)

    def _on_this(self, at: Ref, word: str, holder: Ref) -> bool:
        """`this` in a method of a schema is a model or a document: which one the reader does not follow."""
        if _unwrap(holder.node).type != "this" or word not in _WORDS | {"save", "populate"}:
            return False
        node = at.node.parent
        while node is not None and node.type not in ("class_declaration", "class"):
            middleware = self.methods.get(at.at(node).ident) if node.type in _FUNCTIONS else None
            if middleware is not None:
                rel = READ if word in _READS or word == "populate" else WRITE
                if not (middleware and word in _READS):  # there a read is the condition of the query itself
                    self._gap(at, rel, f"{word}() on this in a method of a schema")
                return True
            node = node.parent
        return False

    def _word(self, at: Ref, model: Model, word: str, args: list[Node]) -> None:
        if word in _READS:
            self._emit(at, READ, model)
            if word == "aggregate" and args and not self._stages(model, at.at(args[0])):
                self._gap(at, EITHER, _PIPELINE)
            return
        if word == "bulkWrite":
            return self._bulk(at, model, args)
        if word == "bulkSave":
            return self._emit(at, WRITE, model, word)
        rel = _EFFECTS[word]
        if rel != UPDATE:
            return self._emit(at, rel, model, word)
        update = None
        if len(args) > 1:
            update = args[1]
        elif args and word != "findByIdAndUpdate":
            update = args[0]  # `query.updateOne(update)`
        marked = self._marked(at.at(update)) if update is not None else ""
        upsert = self._upsert(at, args)
        self._emit(at, UPDATE, model, word + marked, _UPSERT if upsert == _OPEN else "")
        if upsert is True:
            self._emit(at, CREATE, model, word)

    def _later(self, at: Ref) -> Iterator[tuple[str, Node]]:
        """The calls that the chain makes after this one."""
        node = at.node
        while (parent := node.parent) is not None and parent.type == "member_expression" and child(parent, "object") == node:
            node = parent.parent
            if node is None or node.type != "call_expression" or child(node, "function") != parent:
                return
            yield text(child(parent, "property")), node

    def _upsert(self, at: Ref, args: list[Node]) -> bool | str:
        """True, False, or _OPEN when the options do not say it here."""
        given = args[2:3] + [first for name, call in self._later(at) if name == "setOptions" for first in _arguments(call)[:1]]
        result: bool | str = False
        for options in given:
            if options.type in _NOTHING or options.type in _FUNCTIONS:
                continue
            literal = self.project.object_literal(at.at(options))
            found = self._option(literal, "upsert") if literal is not None else _OPEN
            if isinstance(found, Ref) and found.node.type == "true":
                return True
            if found is not None and not (isinstance(found, Ref) and found.node.type in ("false", *_NOTHING)):
                result = _OPEN
        return result

    def _marked(self, given: Ref) -> str:
        """` deletedAt` for `{ $set: { deletedAt: new Date() } }`, see `mark`."""
        node = _unwrap(given.node)
        values: list[tuple[str, str | None]] = []
        for part in named(node) if node.type == "array" else [node]:
            literal = self.project.object_literal(given.at(part))
            entries = self.project.entries(literal)[0] if literal is not None else {}
            for name, one in entries.items():
                if not name.startswith("$"):
                    values.append((name, _value(_unwrap(one.node))))
                    continue
                inner = self.project.object_literal(one) if name in ("$set", "$addFields", "$unset", "$currentDate") else None
                for column, value in (self.project.entries(inner)[0] if inner is not None else {}).items():
                    said = "null" if name == "$unset" else CALL if name == "$currentDate" else _value(_unwrap(value.node))
                    values.append((column, said))
        return mark((name, value) for name, value in values)

    def _bulk(self, at: Ref, model: Model, args: list[Node]) -> None:
        node = _unwrap(args[0]) if args else None
        if node is None or node.type != "array":
            return self._emit(at, WRITE, model, "bulkWrite", _BULK_WHY)
        unknown = False
        for item in named(node):
            literal = at.at(_unwrap(item))
            entries = [self.project.property_of(literal, e) for e in named(literal.node)] if literal.node.type == "object" else []
            if len(entries) != 1 or entries[0] is None or entries[0][0] not in _BULK:
                unknown = True
                continue
            word, value = entries[0]
            rel = _BULK[word]
            upsert: Ref | str | None = None
            if rel == UPDATE:
                inner = self.project.object_literal(value)
                upsert = self._option(inner, "upsert") if inner is not None else _OPEN
            open_ = upsert is not None and not (isinstance(upsert, Ref) and upsert.node.type in ("true", "false", *_NOTHING))
            self._emit(at, rel, model, "bulkWrite", _UPSERT if open_ else "")
            if isinstance(upsert, Ref) and upsert.node.type == "true":
                self._emit(at, CREATE, model, "bulkWrite")
        if unknown:
            self._emit(at, WRITE, model, "bulkWrite", _BULK_WHY)

    # pipelines

    def _stage_call(self, at: Ref, model: Model, word: str, args: list[Node]) -> None:
        if word == "pipeline":
            whole = False  # the list itself is handed out
        elif word == "append":
            whole = all(self._stages(model, at.at(a)) if _unwrap(a).type == "array" else self._one_stage(model, at.at(a)) for a in args)
        else:
            whole = bool(args) and self._stage(model, f"${word}", at.at(args[0]))
        if not whole:
            self._gap(at, EITHER, _PIPELINE)

    def _stages(self, model: Model, given: Ref) -> bool:
        """Follow the collections that a pipeline names; False when a part of it is not in the code."""
        node = _unwrap(given.node)
        if node.type != "array":
            return False
        return all([self._one_stage(model, given.at(stage)) for stage in named(node)])

    def _one_stage(self, model: Model, stage: Ref) -> bool:
        if stage.node.type != "object":
            return False
        entries = [self.project.property_of(stage, e) for e in named(stage.node)]
        return all([entry is not None and self._stage(model, *entry) for entry in entries])

    def _stage(self, model: Model, key: str, value: Ref) -> bool:
        node = _unwrap(value.node)
        value = value.at(node)
        literal = value if node.type == "object" else None
        if key == "$out":
            return self._target(model, WRITE, value)
        if key == "$merge":
            into = self._option(literal, "into") if literal is not None else value
            return isinstance(into, Ref) and self._target(model, WRITE, into)
        if key == "$unionWith" and literal is None:
            return self._target(model, READ, value)
        if key in ("$unionWith", "$lookup", "$graphLookup"):
            if literal is None:
                return False
            source = self._option(literal, "coll" if key == "$unionWith" else "from")
            inner = self._option(literal, "pipeline")
            whole = isinstance(source, Ref) and self._target(model, READ, source) if source is not None else inner is not None
            return whole and (inner is None or isinstance(inner, Ref) and self._stages(model, inner))
        if key == "$facet":
            if literal is None:
                return False
            entries = [self.project.property_of(literal, e) for e in named(literal.node)]
            return all([entry is not None and self._stages(model, entry[1]) for entry in entries])
        return True

    def _target(self, model: Model, rel: str, value: Ref) -> bool:
        """A stage names a collection, not a model."""
        name = self._constant(value)
        if not name or model.connection is None:
            return False
        at = NamedAt(value.file, *lines(value.node))
        self.targets.append((model.connection, name, at))
        self.uses.append(Use(self._spot(value), rel, name, at))
        return True

    # populate

    def _populate(self, at: Ref, holder: Ref, args: list[Node]) -> None:
        model = self._model(holder)
        if model is not None:  # `Model.populate(documents, paths)`
            paths = args[1:2]
        else:
            query = self._query(holder)
            model, paths = (query[0] if query else None), args[:1]
        if model is not None and paths:
            self._paths(at, model, at.at(paths[0]))

    def _paths(self, at: Ref, model: Model, given: Ref, depth: int = 0) -> None:
        node = _unwrap(given.node)
        given = given.at(node)
        if depth > 6:
            return
        if node.type == "array":
            for item in named(node):
                self._paths(at, model, given.at(item), depth + 1)
            return
        other: Ref | str | None = None
        nested: Ref | str | None = None
        path = given
        if node.type == "object":
            path, other, nested = (self._option(given, key) for key in ("path", "model", "populate"))
        said = self._constant(path) if isinstance(path, Ref) else None
        if said is None:
            return self._gap(at, READ, "populate(): a path from a variable")
        for one in said.split():
            if isinstance(other, Ref):
                target = self._referred(model, other)
            else:
                ref = self._ref(model.schema, one.split("."))
                if ref is None:
                    self._gap(at, READ, f"populate(): no ref of the path {one} in the schema")
                    continue
                target = self._referred(model, ref)
            if target is None:
                self._gap(at, READ, f"populate(): the model of the path {one} is not in the code")
                continue
            self._emit(at, READ, target)
            if isinstance(nested, Ref):
                self._paths(at, target, nested, depth + 1)

    def _referred(self, model: Model, ref: Ref) -> Model | None:
        """The model that a `ref` names: by its name, or the model itself."""
        name = self._constant(ref)
        return self._by_name(name, model.connection) if name is not None else self._model(ref)

    def _ref(self, schema: SchemaAt | None, path: list[str], depth: int = 0) -> Ref | None:
        """The `ref` of a path of a schema."""
        if schema is None or depth > 8:
            return None
        virtual = self.virtuals.get(schema.ident, {}).get(".".join(path))
        if virtual is not None:
            return virtual
        literal = self.project.object_literal(schema.definition) if schema.definition is not None else None
        return self._ref_in(literal, path, depth) if literal is not None else None

    def _ref_in(self, literal: Ref, path: list[str], depth: int) -> Ref | None:
        value = self._option(literal, path[0])
        return self._ref_at(value, path[1:], depth + 1) if isinstance(value, Ref) else None

    def _ref_at(self, value: Ref, rest: list[str], depth: int) -> Ref | None:
        node = _unwrap(value.node)
        value = value.at(node)
        if depth > 8:
            return None
        if node.type == "array":
            return self._ref_at(value.at(named(node)[0]), rest, depth + 1) if named(node) else None
        schema = self._schema(value)
        if schema is not None and schema.made:
            return self._ref(schema, rest, depth + 1) if rest else None
        literal = self.project.object_literal(value)
        if literal is None:
            return None
        kind, ref = self._option(literal, "type"), self._option(literal, "ref")
        if not rest and isinstance(ref, Ref):
            return ref
        if isinstance(kind, Ref) and (_unwrap(kind.node).type == "array" or rest and self._schema(kind) is not None):
            return self._ref_at(kind, rest, depth + 1)
        return self._ref_in(literal, rest, depth) if rest else None
