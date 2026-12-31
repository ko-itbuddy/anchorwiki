"""Bodies of Spring handlers: the parameter with `@RequestBody`, and what the method returns.

A type is looked up the way Java does it: the class around, the import, the same package, the packages
imported whole. One that this source does not declare is an open place. Names follow Jackson.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from gungye_wiki.adapters.route_map.spring_routes import _annotation_nodes, _arguments, _simple
from gungye_wiki.adapters.route_map.spring_settings import documents, is_application_file
from gungye_wiki.adapters.route_map.syntax import Node, ParseFailed, lines, named, parse, required, text, walk
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.domain.bodies import DIFFERS, EACH, LEFT_OUT, PASSED_ON, REFUSED, REQUEST, RESPONSE, UNCONFIRMED, Body, BodyField, OpenBody
from gungye_wiki.domain.route_map import Lines, Route

_CLASSES = ("class_declaration", "interface_declaration", "record_declaration", "enum_declaration")
_NUMBERS = ("integral_type", "floating_point_type", "boolean_type")
_JACKSON = ("com.fasterxml.jackson.annotation", "com.fasterxml.jackson.databind.annotation", "tools.jackson.databind.annotation")
_CONSTRAINTS = ("jakarta.validation.constraints", "javax.validation.constraints")
_WEB = ("org.springframework.web.bind.annotation",)
_HTTP = ("org.springframework.http",)
_CONCURRENT = ("java.util.concurrent",)
_UTIL = ("java.util",)
# Annotation or type -> the packages in which the name means what is meant here.
_ANNOTATIONS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("NotNull", "NotBlank", "NotEmpty"), _CONSTRAINTS),
    **dict.fromkeys(("RequestBody", "ResponseBody", "RestController", "RequestPart", "ModelAttribute", "PathVariable", "RequestParam",
                     "RequestHeader", "CookieValue", "RequestAttribute", "SessionAttribute"), _WEB),
    "Valid": ("jakarta.validation", "javax.validation"),
    "Validated": ("org.springframework.validation.annotation",),
    "Controller": ("org.springframework.stereotype",),
    "Nullable": ("jakarta.annotation", "javax.annotation", "org.springframework.lang", "org.jspecify.annotations", "org.jetbrains.annotations"),
    **dict.fromkeys(("Data", "Getter", "Setter", "Value"), ("lombok",)),
}
_REFUSE_NULL = frozenset({"NotNull", "NotBlank", "NotEmpty"})
_WRAPPERS = {
    **dict.fromkeys(("ResponseEntity", "HttpEntity", "RequestEntity"), _HTTP),
    **dict.fromkeys(("CompletableFuture", "CompletionStage", "Callable", "Future"), _CONCURRENT),
    "Mono": ("reactor.core.publisher",),
    "DeferredResult": ("org.springframework.web.context.request.async",),
}
_LISTS = {
    **dict.fromkeys(("List", "Set", "Collection", "ArrayList", "LinkedList", "HashSet", "LinkedHashSet", "SortedSet", "TreeSet"), _UTIL),
    "Iterable": ("java.lang",), "Flux": ("reactor.core.publisher",), "Stream": ("java.util.stream",),
}
_PLAIN = {
    **dict.fromkeys(("String", "Integer", "Long", "Short", "Byte", "Double", "Float", "Boolean", "Character", "CharSequence", "Number"), ("java.lang",)),
    **dict.fromkeys(("BigDecimal", "BigInteger"), ("java.math",)),
    **dict.fromkeys(("LocalDate", "LocalDateTime", "LocalTime", "Instant", "OffsetDateTime", "ZonedDateTime", "Duration", "Period", "Year",
                     "YearMonth", "DayOfWeek", "Month", "ZoneId"), ("java.time",)),
    **dict.fromkeys(("UUID", "Date", "Currency", "Locale"), _UTIL),
    **dict.fromkeys(("URI", "URL"), ("java.net",)),
}
_OPTIONAL = {"Optional": _UTIL}
_VOID = {"Void": ("java.lang",)}
_LEFT_OUT = frozenset({"NON_NULL", "NON_ABSENT", "NON_EMPTY"})
# Annotations of Jackson that change which items there are, or their names, in a way that is not followed here.
_CLASS_UNSURE = frozenset({"JsonAutoDetect", "JsonSerialize", "JsonDeserialize", "JsonFormat", "JsonIdentityInfo", "JsonFilter"})
_FIELD_UNSURE = frozenset({"JsonUnwrapped", "JsonAnyGetter", "JsonAnySetter", "JsonBackReference", "JsonManagedReference", "JsonFilter",
                           "JsonView", "JsonIgnoreProperties", "JsonIncludeProperties", "JsonTypeInfo"})
_CONVERTED = frozenset({"JsonSerialize", "JsonDeserialize", "JsonFormat"})  # the name stays, the value may be another one
_DEPTH = 12


@dataclass(frozen=True)
class _Type:
    file: str
    node: Node
    given: Mapping[str, _Type] = field(default_factory=dict)  # type parameter -> what stands for it here

    def at(self, node: Node) -> _Type:
        return _Type(self.file, node, self.given)


@dataclass(frozen=True)
class _Meaning:
    kind: str  # plain | list | class | void | open
    type: _Type | None = None  # member of a list, or the class
    detail: str = ""
    primitive: bool = False
    optional: bool = False


@dataclass
class _Property:
    """An item as Jackson puts it together from a field, its getter and its setter."""

    name: str
    owner: str
    type: _Type
    node: Node
    marks: list[Node] = field(default_factory=list)
    starts: bool = False  # the field has a value from the beginning
    reached: bool = False  # Jackson sees it


def _named_at(prop: _Property) -> tuple[int, int] | None:
    """Of a field, its own name among those that one declaration gives; of a getter or a parameter, the name of it."""
    names = [child(one, "name") for one in (named(prop.node) if prop.node.type == "field_declaration" else [prop.node])]
    found = [n for n in names if n is not None and (prop.node.type != "field_declaration" or text(n) == prop.name)]
    return (found[0].start_point[0], found[0].start_point[1]) if found else None


@dataclass
class _Family:
    """The items of a class and of those above it, and what is said for all of them."""

    items: dict[str, _Property] = field(default_factory=dict)
    include: str = ""  # of `@JsonInclude`
    renamed: bool = False


@dataclass
class _Out:
    fields: list[BodyField] = field(default_factory=list)
    open: list[OpenBody] = field(default_factory=list)


def _modifiers(node: Node) -> set[str]:
    holder = next((c for c in node.children if c.type == "modifiers"), None)
    return {c.type for c in holder.children} if holder is not None else set()


def _shown(node: Node) -> str:
    return " ".join(text(node).split())


def _members(cls: Node, kind: str) -> list[Node]:
    body = child(cls, "body")
    return [n for n in named(body) if n.type == kind] if body is not None else []


def _parameters(node: Node) -> list[Node]:
    holder = child(node, "parameters")
    return [p for p in named(holder) if p.type == "formal_parameter"] if holder is not None else []


class JavaBodies:
    def __init__(self, repo: str, files: dict[str, str]) -> None:
        self.repo, self.files = repo, files
        self._roots: dict[str, Node | None] = {}
        self._named: dict[str, list[str]] = {}
        for name in files:
            if name.endswith(".java"):
                self._named.setdefault(name.rpartition("/")[2], []).append(name)
        self.renamed = self._renamed_everywhere()

    def _renamed_everywhere(self) -> bool:
        """Whether a setting or the code gives Jackson another rule for all names."""
        for name, source in self.files.items():
            if name.endswith(".java") and ("setPropertyNamingStrategy(" in source or ".propertyNamingStrategy(" in source):
                return True
            if is_application_file(name) and "naming" in source:
                try:
                    if any(label.replace("_", "-") == "spring.jackson.property-naming-strategy" for d in documents(name, source) for label, *_ in d):
                        return True
                except ValueError:
                    return True
        return False

    # ---- names -------------------------------------------------------------

    def root(self, file: str) -> Node | None:
        if file not in self._roots:
            try:
                self._roots[file] = parse("java", self.files[file]) if file in self.files else None
            except ParseFailed:
                self._roots[file] = None
        return self._roots[file]

    def _package(self, file: str) -> str:
        found = next((n for n in named(self.root(file)) if n.type == "package_declaration"), None)
        return text(named(found)[-1]) if found is not None else ""

    def _imports(self, file: str) -> tuple[dict[str, str], list[str]]:
        single: dict[str, str] = {}
        whole: list[str] = []
        for node in named(self.root(file)):
            if node.type != "import_declaration" or "static" in [c.type for c in node.children]:
                continue
            full = text(next(n for n in named(node) if n.type in ("scoped_identifier", "identifier")))
            if any(c.type == "asterisk" for c in node.children):
                whole.append(full)
            else:
                single[full.rpartition(".")[2]] = full
        return single, whole

    def _is(self, file: str, written: str, known: Mapping[str, tuple[str, ...]]) -> bool:
        """Whether a name in this file is one of `known` from its library."""
        front, _, last = written.rpartition(".")
        if last not in known:
            return False
        if front:
            return front in known[last]
        single, whole = self._imports(file)
        if last in single:
            return single[last].rpartition(".")[0] in known[last]
        return any(p in known[last] for p in (*whole, "java.lang")) and not self._own(f"{self._package(file)}.{last}", file)

    def marks(self, file: str, nodes: list[Node]) -> dict[str, Node]:
        """Annotations that are known, by their simple name."""
        found = {}
        for node in nodes:
            name = _simple(node)
            packages = _ANNOTATIONS.get(name, _JACKSON if name.startswith("Json") else ())
            if packages and self._is(file, text(child(node, "name")), {name: packages}):
                found[name] = node
        return found

    def _own(self, full: str, importer: str) -> tuple[str, Node] | None:
        """The class of this source with a full name, `a.b.Outer.Inner` included."""
        parts = full.strip(".").split(".")
        for end in range(len(parts), 0, -1):
            path = "/".join(parts[:end]) + ".java"
            there = [f for f in self._named.get(parts[end - 1] + ".java", ()) if f"/{f}".endswith(f"/{path}")]
            if len(there) > 1:  # the same class in two modules: the one beside the importer
                folder = self._package(importer).replace(".", "/")
                front = importer.rpartition("/")[0].removesuffix(folder)
                there = [f for f in there if f == front + path]
            if len(there) == 1 and self.root(there[0]) is not None and self._package(there[0]) == ".".join(parts[:end - 1]):
                node = self._inside(self.root(there[0]), parts[end - 1:])
                return (there[0], node) if node is not None else None
        return None

    @staticmethod
    def _inside(node: Node, names: list[str]) -> Node | None:
        """The class that `names` lead to, from a file or a class."""
        for name in names:
            body = child(node, "body") if node.type in _CLASSES else node
            node = next((n for n in named(body) if n.type in _CLASSES and text(child(n, "name")) == name), None) if body is not None else None
            if node is None:
                return None
        return node

    def _class(self, at: _Type, written: str) -> tuple[str, Node] | None:
        names = written.split(".")
        around = at.node.parent
        while around is not None:
            if around.type in _CLASSES:
                if text(child(around, "name")) == names[0]:
                    found = self._inside(around, names[1:])
                    return (at.file, found) if found is not None else None
                if (found := self._inside(around, names)) is not None:
                    return at.file, found
            around = around.parent
        single, whole = self._imports(at.file)
        if names[0] in single:
            return self._own(".".join([single[names[0]], *names[1:]]), at.file)
        if (found := self._inside(self.root(at.file), names)) is not None:
            return at.file, found
        if (there := self._own(f"{self._package(at.file)}.{written}", at.file)) is not None:
            return there
        several = [one for p in whole if (one := self._own(f"{p}.{written}", at.file)) is not None]
        return several[0] if len(several) == 1 else self._own(written, at.file) if len(names) > 1 and not several else None

    # ---- types -------------------------------------------------------------

    def meaning(self, at: _Type, depth: int = 0) -> _Meaning:
        node = at.node
        if depth > _DEPTH:
            return _Meaning("open", detail=_shown(node))
        if node.type == "annotated_type":
            return self.meaning(at.at(named(node)[-1]), depth + 1)
        if node.type in _NUMBERS:
            return _Meaning("plain", primitive=True)
        if node.type == "void_type":
            return _Meaning("void")
        if node.type == "array_type":
            return _Meaning("list", at.at(child(node, "element"))) if text(child(node, "dimensions")).count("[") == 1 else _Meaning("open", detail=_shown(node))
        given = []
        if node.type == "generic_type":
            head = named(node)[0]
            given = [at.at(n) for n in named(named(node)[-1])]
        else:
            head = node
        if head.type not in ("type_identifier", "scoped_type_identifier"):
            return _Meaning("open", detail=_shown(node))
        written = _shown(head)
        if written in at.given:
            return self.meaning(at.given[written], depth + 1)
        if self._type_parameter(at, written):
            return _Meaning("open", detail=written)
        for known, kind in ((_WRAPPERS, "wrapper"), (_OPTIONAL, "optional"), (_LISTS, "list"), (_PLAIN, "plain"), (_VOID, "void")):
            if not self._is(at.file, written, known):
                continue
            if kind in ("plain", "void"):
                return _Meaning(kind)
            if len(given) != 1:
                return _Meaning("open", detail=_shown(node))
            if kind == "list":
                return _Meaning("list", given[0])
            inner = self.meaning(given[0], depth + 1)
            return _Meaning(inner.kind, inner.type, inner.detail, optional=kind == "optional" or inner.optional)
        found = self._class(at, written)
        if found is None:
            return _Meaning("open", detail=_shown(node))
        file, cls = found
        if cls.type == "enum_declaration" or any("JsonValue" in self.marks(file, _annotation_nodes(m)) for m in _members(cls, "method_declaration")):
            return _Meaning("plain")
        holder = child(cls, "type_parameters")
        names = [text(next(n for n in named(p) if n.type == "type_identifier")) for p in named(holder)] if holder is not None else []
        if len(names) != len(given):
            return _Meaning("open", detail=_shown(node))
        return _Meaning("class", _Type(file, cls, dict(zip(names, given))))

    @staticmethod
    def _type_parameter(at: _Type, name: str) -> bool:
        around = at.node.parent
        while around is not None:
            holder = child(around, "type_parameters") if around.type in (*_CLASSES, "method_declaration") else None
            if holder is not None and any(text(n) == name for p in named(holder) for n in named(p)[:1]):
                return True
            around = around.parent
        return False

    # ---- items -------------------------------------------------------------

    def _open(self, out: _Out, file: str, node: Node, at: tuple[str, ...], detail: str) -> None:
        one = OpenBody(file, *lines(node), at, detail)
        if one not in out.open:
            out.open.append(one)

    def _properties(self, cls: _Type, side: str) -> list[_Property]:
        """Those the class writes itself, reached by Jackson or not."""
        owner = self._path(cls.node)
        if cls.node.type == "record_declaration":
            parts = {text(child(p, "name")): _Property(text(child(p, "name")), owner, cls.at(child(p, "type")), p, _annotation_nodes(p), reached=True)
                     for p in _parameters(cls.node)}
            for method in _members(cls.node, "method_declaration") if side == RESPONSE else ():
                self._accessor(cls, owner, method, parts, side)
            return list(parts.values())
        found: dict[str, _Property] = {}
        lombok = self.marks(cls.file, _annotation_nodes(cls.node)).keys() & {"Data", "Getter", "Setter", "Value"}
        for item in _members(cls.node, "field_declaration"):
            words = _modifiers(item)
            if words & {"static", "transient"}:
                continue
            own = self.marks(cls.file, _annotation_nodes(item)).keys()
            helped = (lombok | own) & ({"Data", "Getter", "Value"} | ({"Setter"} if side == REQUEST else set()))
            for one in named(item):
                if one.type == "variable_declarator" and child(one, "dimensions") is None:
                    name = text(child(one, "name"))
                    found[name] = _Property(name, owner, cls.at(child(item, "type")), item, _annotation_nodes(item), child(one, "value") is not None,
                                            "public" in words or bool(helped) or "JsonProperty" in own)
        for method in _members(cls.node, "method_declaration"):
            self._accessor(cls, owner, method, found, side)
        return list(found.values())

    def _accessor(self, cls: _Type, owner: str, method: Node, found: dict[str, _Property], side: str) -> None:
        words, name, given = _modifiers(method), text(child(method, "name")), _parameters(method)
        if "static" in words or not ("public" in words or cls.node.type == "interface_declaration"):
            return
        front = next((f for f in ("get", "set", "is") if name.startswith(f) and name[len(f):len(f) + 1].isupper()), "")
        kind = child(method, "type")
        if not front or name == "getClass" or len(given) != (front == "set") or front == "is" and text(kind) not in ("boolean", "Boolean"):
            return
        word = name[len(front):]
        known = found.get(word[:1].lower() + word[1:])
        if known is not None:
            known.reached = known.reached or front != "set" or side == REQUEST
            known.marks += _annotation_nodes(method)
        elif (front == "set") == (side == REQUEST):
            type_node = child(given[0], "type") if given else kind
            found[word[:1].lower() + word[1:]] = _Property(word[:1].lower() + word[1:], owner, cls.at(type_node), method, _annotation_nodes(method), reached=True)

    @staticmethod
    def _path(cls: Node) -> str:
        names = []
        while cls is not None:
            if cls.type in _CLASSES:
                names.append(text(child(cls, "name")))
            cls = cls.parent
        return ".".join(reversed(names))

    def _words(self, node: Node, label: str) -> list[str] | None:
        """The plain texts or constant names given to one attribute; None when one is something else."""
        values = [v for name, given in _arguments(node) for v in given if name == label]
        if any(v.type not in ("string_literal", "identifier", "field_access", "true", "false") for v in values):
            return None
        return [text(v).strip('"') if v.type == "string_literal" else text(v).rpartition(".")[2] for v in values]

    def _above(self, cls: _Type) -> list[_Type] | None:
        """The classes it extends; None when one is not known here."""
        if cls.node.type == "interface_declaration":
            holder = next((c for c in named(cls.node) if c.type == "extends_interfaces"), None)
            parents = [n for c in named(holder) for n in (named(c) if c.type == "type_list" else [c])] if holder is not None else []
        else:
            holder = child(cls.node, "superclass")
            parents = named(holder) if holder is not None else []
        found = []
        for node in parents:
            meant = self.meaning(cls.at(node))
            if meant.kind != "class" or meant.type is None:
                return None
            found.append(meant.type)
        return found

    def _include(self, told: Node) -> str:
        words = self._words(told, "value")
        return (words or ["ALWAYS"])[0] if words is not None and all(k == "value" for k, _ in _arguments(told)) else "?"

    def _family(self, cls: _Type, side: str, at: tuple[str, ...], out: _Out, depth: int = 0) -> _Family:
        marks = self.marks(cls.file, _annotation_nodes(cls.node))
        whole = _Family()
        if why := self._unsure(cls, side):
            self._open(out, cls.file, cls.node, at, why)
            return whole
        parents = self._above(cls)
        if parents is None or depth > _DEPTH:
            self._open(out, cls.file, cls.node, at, f"the class above {self._path(cls.node)} is not in this source")
            parents = []
        for parent in parents:
            above = self._family(parent, side, at, out, depth + 1)
            whole.items.update(above.items)
            whole.include, whole.renamed = above.include or whole.include, above.renamed or whole.renamed
        if "JsonInclude" in marks:
            whole.include = self._include(marks["JsonInclude"])
        whole.renamed = whole.renamed or "JsonNaming" in marks
        for prop in self._properties(cls, side):
            if (inherited := whole.items.get(prop.name)) is not None and inherited.reached:
                prop.reached, prop.marks = True, [*inherited.marks, *prop.marks]
            whole.items[prop.name] = prop
        if (ignored := marks.get("JsonIgnoreProperties")) is not None:
            words = self._words(ignored, "value")
            if words is None or any(k not in ("value", "ignoreUnknown") for k, _ in _arguments(ignored)):
                self._open(out, cls.file, cls.node, at, "JsonIgnoreProperties")
            whole.items = {k: v for k, v in whole.items.items() if k not in (words or ())}
        return whole

    def _unsure(self, cls: _Type, side: str) -> str:
        """Why the items of a class cannot be listed; "" when they can."""
        marks = self.marks(cls.file, _annotation_nodes(cls.node))
        if found := sorted(marks.keys() & _CLASS_UNSURE):
            return found[0]
        if side == REQUEST and cls.node.type != "record_declaration" and any(
                "JsonCreator" in self.marks(cls.file, _annotation_nodes(n)) for n in walk(child(cls.node, "body"))
                if n.type in ("constructor_declaration", "method_declaration")):
            return "JsonCreator"
        return ""

    def items(self, at: _Type, side: str, path: tuple[str, ...], checked: bool, out: _Out, seen: tuple[tuple[str, int], ...] = ()) -> None:
        """Add everything below a type. `checked`: the constraints of its class are looked at."""
        meant = self.meaning(at)
        if meant.kind == "open":
            self._open(out, at.file, at.node, path, meant.detail)
        elif meant.kind == "list" and meant.type is not None:
            self.items(meant.type, side, (*path, EACH), checked, out, seen)
        elif meant.kind == "class" and meant.type is not None:
            cls = meant.type
            if (key := (cls.file, cls.node.start_byte)) in seen:
                return  # it holds itself: its items are listed already
            if "JsonTypeInfo" in self.marks(cls.file, _annotation_nodes(cls.node)):
                self._open(out, cls.file, cls.node, path, "JsonTypeInfo")  # the classes below add items of their own
            family = self._family(cls, side, path, out)
            for prop in family.items.values():
                self._item(prop, side, path, checked, family, out, (*seen, key))

    def _item(self, prop: _Property, side: str, path: tuple[str, ...], checked: bool, family: _Family, out: _Out,
              seen: tuple[tuple[str, int], ...]) -> None:
        file, marks = prop.type.file, self.marks(prop.type.file, prop.marks)
        symbol = f"{prop.owner}.{prop.name}"
        named_too = marks.keys() & {"JsonProperty", "JsonGetter", "JsonSetter"}  # as for an item that is only read or only written
        if (ignored := marks.get("JsonIgnore")) is not None and not named_too and self._words(ignored, "value") in ([], ["true"]):
            return
        if unsure := sorted(marks.keys() & (_FIELD_UNSURE | {"JsonIgnore"})):
            self._open(out, file, prop.node, path, f"{symbol}: {unsure[0]}")
            return
        given = [marks[m] for m in ("JsonProperty", "JsonGetter" if side == RESPONSE else "JsonSetter") if m in marks]
        words = [self._words(m, "value") for m in given]
        access = self._words(marks["JsonProperty"], "access") if "JsonProperty" in marks else []
        if access in (["READ_ONLY"], ["WRITE_ONLY"]) and (access == ["READ_ONLY"]) == (side == REQUEST):
            return
        names = {w[0] for w in words if w and w[0]}
        meant = self.meaning(prop.type)
        second = prop.name[1:2]
        odd = second.isupper() or meant.primitive and prop.name.startswith("is") and prop.name[2:3].isupper()
        if not prop.reached and not given:
            self._open(out, file, prop.node, path, f"{symbol}: nothing makes it visible to Jackson")
            return
        constant = any(v.type != "string_literal" for m in given for k, vs in _arguments(m) if k == "value" for v in vs)
        if None in words or access is None or len(names) > 1 or constant or not names and (self.renamed or family.renamed or odd):
            self._open(out, file, prop.node, path, f"{symbol}: its name in JSON is not certain")
            return
        here = (*path, names.pop() if names else prop.name)
        inner = checked and self._cascades(prop)
        out.fields.append(BodyField(self.repo, file, *lines(prop.node), symbol, here, _shown(prop.type.node),
                                    self._nullable(meant, marks), self._if_empty(prop, side, marks, checked, family.include, meant), _named_at(prop)))
        if marks.keys() & _CONVERTED:
            if meant.kind != "plain":
                self._open(out, file, prop.node, here, f"{symbol}: {sorted(marks.keys() & _CONVERTED)[0]}")
            return
        self.items(prop.type, side, here, inner, out, seen)

    @staticmethod
    def _nullable(meant: _Meaning, marks: dict[str, Node]) -> bool:
        return not meant.primitive and not marks.keys() & _REFUSE_NULL

    def _cascades(self, prop: _Property) -> bool:
        """Whether `@Valid` stands on the item or on the members of its list."""
        inside = [n for n in walk(prop.type.node) if n.type in ("annotation", "marker_annotation")]
        return "Valid" in self.marks(prop.type.file, [*prop.marks, *inside])

    def _if_empty(self, prop: _Property, side: str, marks: dict[str, Node], checked: bool, include: str, meant: _Meaning) -> str:
        if meant.primitive or marks.keys() & _CONVERTED:
            return UNCONFIRMED
        if side == REQUEST:
            refuses = any(m in _REFUSE_NULL and all(k == "message" for k, _ in _arguments(node)) for m, node in marks.items())
            if not checked or not refuses or "JsonSetter" in marks:
                return UNCONFIRMED
            return DIFFERS if prop.starts else REFUSED
        if "JsonInclude" in marks:
            include = self._include(marks["JsonInclude"])
        return LEFT_OUT if include in _LEFT_OUT else PASSED_ON if include == "ALWAYS" else UNCONFIRMED

    # ---- handlers ----------------------------------------------------------

    def bodies(self, route: Route) -> tuple[Body, ...]:
        file = route.handler_file
        method = self._method(file, route.handler_lines, route.handler)
        if method is None:
            there = OpenBody(file or route.file, *(route.handler_lines if file else route.lines), (), "the handler was not read")
            return tuple(Body(side, "", (), (there,)) for side in (REQUEST, RESPONSE))
        return tuple(b for b in (self._request(route, file, method), self._response(route, file, method)) if b is not None)

    def _method(self, file: str, where: Lines, handler: str = "") -> Node | None:
        root = self.root(file)
        found = [n for n in walk(root) if n.type == "method_declaration" and lines(n)[0] <= where[0] <= lines(n)[1]] if root is not None else []
        return next((n for n in reversed(found) if not handler or text(child(n, "name")) == handler.rpartition(".")[2]), None)

    def _written(self, route: Route, file: str, method: Node) -> tuple[str, Node] | None:
        """The method of the interface that has the mapping, when the handler is another one."""
        if not route.file.endswith(".java") or route.file == file and lines(method)[0] <= route.line <= lines(method)[1]:
            return None
        found = self._method(route.file, (route.line, route.line))
        return (route.file, found) if found is not None else None

    def _request(self, route: Route, file: str, method: Node) -> Body | None:
        parameters, written = _parameters(method), self._written(route, file, method)
        other = _parameters(written[1]) if written is not None else []
        left: list[Node] = []
        for number, one in enumerate(parameters):
            marks = self.marks(file, _annotation_nodes(one))
            if written is not None and number < len(other):
                marks = {**self.marks(written[0], _annotation_nodes(other[number])), **marks}
            kind = required(one, "type")
            name = _shown(named(kind)[0] if kind.type == "generic_type" else kind)
            if "RequestBody" not in marks and not self._is(file, name, {"HttpEntity": _HTTP, "RequestEntity": _HTTP}):
                if not marks.keys() & {"PathVariable", "RequestParam", "RequestHeader", "CookieValue", "RequestAttribute", "SessionAttribute"}:
                    left.append(one)
                continue
            after = parameters[number + 1] if number + 1 < len(parameters) else None
            caught = after is not None and _shown(child(after, "type")).rpartition(".")[2] in ("BindingResult", "Errors")
            checked = not caught and ("Valid" in marks or "Validated" in marks and not _arguments(marks["Validated"]))
            out = _Out()
            self.items(_Type(file, kind), REQUEST, (), checked, out)
            return Body(REQUEST, _shown(kind), tuple(out.fields), tuple(out.open))
        generated = not route.file.endswith(".java")
        if route.verb in ("GET", "HEAD", "OPTIONS", "DELETE") or not left and not generated:
            return None
        shown = left[0] if left else method
        return Body(REQUEST, "", (), (OpenBody(file, *lines(shown), (), _shown(child(shown, "name"))),))

    def _response(self, route: Route, file: str, method: Node) -> Body | None:
        kind, cls = required(method, "type"), method.parent.parent
        marks = {**self.marks(file, _annotation_nodes(cls)), **self.marks(file, _annotation_nodes(method))}
        head = _shown(named(kind)[0] if kind.type == "generic_type" else kind)
        whole = marks.keys() & {"RestController", "ResponseBody"} or self._is(file, head, _WRAPPERS)
        if not whole and "Controller" in marks:
            return None  # the name of a page
        out = _Out()
        if whole:
            self.items(_Type(file, kind), RESPONSE, (), False, out)
            if self.meaning(_Type(file, kind)).kind == "void":
                return None
        else:
            self._open(out, file, kind, (), "nothing here says that the result is the body")
        return Body(RESPONSE, _shown(kind), tuple(out.fields), tuple(out.open))
