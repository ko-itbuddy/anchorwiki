"""Java Spring routes: mapping annotations, context path and generated OpenAPI interfaces."""

from __future__ import annotations

import json
import posixpath
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

from kagkit.adapters.route_map.spring_settings import Setting, SettingMissing, Settings, SettingUnsure, documents, is_application_file
from kagkit.domain.signs import is_word
from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, parse, parse_loosely, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.yaml_tree import Entry, parse_yaml
from kagkit.domain.now_reading import one_by_one
from kagkit.domain.route_map import ANY_VERB, DEFAULT_ENVIRONMENT, PARAM, Gap, MapConfig, Path, Prefix, Route, Unread, split_path
from kagkit.ports.lsp import LanguageServer, Place, ServerFailed, Servers
from kagkit.ports.route_map import ReadResult

READS = {"java": ("org.springframework.web.bind.annotation",)}  # the libraries it reads, as adapters/libraries/known.toml names them

_SHORTCUTS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
}
_OPERATIONS = ("get", "post", "put", "patch", "delete", "head", "options")
_KNOWN = {*_SHORTCUTS, "RequestMapping", "RestController", "Controller", "FeignClient"}
_MAPPINGS = frozenset((*_SHORTCUTS, "RequestMapping"))
_DOCUMENTS = (".yaml", ".yml", ".json")
_BUILD_FOLDERS = ("project.basedir", "basedir", "projectDir", "rootDir", "project.projectDir")


def _is_settings(path: str) -> bool:
    return f"/{path}".endswith(tuple(f"/src/main/resources/application.{e}" for e in ("properties", "yml", "yaml")))


def _is_build(path: str) -> bool:
    return posixpath.basename(path) in ("pom.xml", "build.gradle", "build.gradle.kts")


def _may_be_spec(path: str) -> bool:
    """A file that can be an OpenAPI document: under the resources, or named like one."""
    lower = path.lower()
    if not lower.endswith(_DOCUMENTS):
        return False
    if "/src/main/resources/" in f"/{lower}":
        return True
    stem = posixpath.basename(lower).rsplit(".", 1)[0]
    return any(w in stem for w in ("openapi", "swagger", "api")) and all(c.isalnum() or c in "_.-" for c in stem)


@dataclass
class _Mapping:
    paths: list[str] = field(default_factory=list)
    verbs: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class _Implementer:
    """A controller that implements an interface whose source is not in the repository."""

    file: str
    name: str
    mapping: _Mapping | None
    methods: dict[str, tuple[int, tuple[int, int]]]  # line and lines of methods without a mapping


@dataclass(frozen=True)
class _Mark:
    """An annotation as Spring sees it: written there, or inside an annotation of the repository."""

    file: str
    node: Node
    given: tuple[str, tuple[Node, ...]] | None = None  # path values handed on by a composed annotation


def _annotation_nodes(declaration: Node) -> list[Node]:
    modifiers = next((c for c in declaration.named_children if c.type == "modifiers"), None)
    found = modifiers.named_children if modifiers is not None else []
    return [a for a in found if a.type in ("annotation", "marker_annotation")]


def _simple(annotation: Node) -> str:
    return text(child(annotation, "name")).rsplit(".", 1)[-1]


def _arguments(annotation: Node) -> list[tuple[str, list[Node]]]:
    """(attribute, values) of each argument; the unnamed one is `value`."""
    holder = child(annotation, "arguments")
    found = []
    for argument in named(holder) if holder is not None else []:
        label, value = "value", argument
        if argument.type == "element_value_pair":
            label, value = text(child(argument, "key")), child(argument, "value")
        found.append((label, named(value) if value.type == "element_value_array_initializer" else [value]))
    return found


class _Java:
    """The parsed files of one source. What a name stands for is asked of the language server;
    without an answer, only a constant of the same file and the plain annotation name count."""

    def __init__(self, server: LanguageServer | None) -> None:
        self.server = server
        self.roots: dict[str, Node] = {}
        self._constants: dict[str, dict[str, Node]] = {}
        self._own_annotations: set[str] = set()

    def load(self, name: str, root: Node) -> None:
        self.roots[name] = root
        self._constants[name] = {
            text(child(v, "name")): child(v, "value")
            for node in walk(root) if node.type in ("field_declaration", "constant_declaration")
            for v in named(node) if v.type == "variable_declarator" and child(v, "value") is not None
        }
        self._own_annotations |= {
            text(child(n, "name")) for n in walk(root) if n.type == "annotation_type_declaration"}

    def node_at(self, place: Place) -> Node | None:
        """The declaration whose name the server pointed at."""
        root = self.roots.get(place.file)
        if root is None:
            return None
        node = root.descendant_for_point_range((place.row, place.column), (place.row, place.end_column))
        return node.parent if node is not None and node.type == "identifier" else None

    def declared(self, file: str, name: Node) -> list[Place]:
        if self.server is None:
            return []
        point = name.start_point
        return self.server.definition(file, point.row, point.column)

    def marks(self, file: str, declaration: Node, depth: int = 0) -> dict[str, _Mark]:
        """Annotations of a declaration by their Spring name, those of composed annotations included."""
        found: dict[str, _Mark] = {}
        inner: dict[str, _Mark] = {}
        for node in _annotation_nodes(declaration):
            label = _simple(node)
            places: list[Place] = []
            if label in _KNOWN or label in self._own_annotations:
                name = child(node, "name")
                places = self.declared(file, child(name, "name") or name)
            library = {p.library.rsplit(".", 1)[-1] for p in places if p.library}
            own = [(p, n) for p in places if p.file and (n := self.node_at(p)) is not None]
            if len(library) == 1:
                found[library.pop()] = _Mark(file, node)
            elif own:
                place, composed = own[0]
                if composed.type == "annotation_type_declaration" and depth < 5:
                    given = self._handed_on(file, node, composed)
                    for kind, mark in self.marks(place.file, composed, depth + 1).items():
                        inner.setdefault(kind, _Mark(mark.file, mark.node, given or mark.given))
            else:
                found[label] = _Mark(file, node)
        return {**inner, **found}

    @staticmethod
    def _handed_on(file: str, use: Node, composed: Node) -> tuple[str, tuple[Node, ...]] | None:
        """Path values of `@Composed("/x")` when the attribute says `@AliasFor` a mapping's path."""
        aliases = set()
        for member in named(child(composed, "body")):
            for annotation in _annotation_nodes(member):
                arguments = dict(_arguments(annotation))
                target = arguments.get("attribute") or arguments.get("value")
                if _simple(annotation) == "AliasFor" and "annotation" in arguments and (
                    text(target[0]).strip('"') if target else text(child(member, "name"))
                ) in ("path", "value"):
                    aliases.add(text(child(member, "name")))
        for label, values in _arguments(use):
            if label in aliases:
                return file, tuple(values)
        return None

    def literal(self, file: str, node: Node, depth: int = 0) -> str | None:
        if depth > 20:
            return None
        if node.type == "string_literal":
            return "".join(text(c) for c in node.named_children)
        if node.type == "parenthesized_expression":
            return self.literal(file, named(node)[0], depth + 1)
        if node.type in ("identifier", "field_access"):
            name = node if node.type == "identifier" else child(node, "field")
            for place in self.declared(file, name):
                declarator = self.node_at(place)
                if declarator is None or declarator.type != "variable_declarator":
                    return None
                value = child(declarator, "value")
                return self.literal(place.file, value, depth + 1) if value is not None else None
            value = self._constants[file].get(text(node))
            return self.literal(file, value, depth + 1) if value is not None else None
        if node.type == "binary_expression" and text(child(node, "operator")) == "+":
            parts = [self.literal(file, child(node, side), depth + 1) for side in ("left", "right")]
            return None if None in parts else "".join(parts)
        return None

    def mapping(self, name: str, mark: _Mark) -> _Mapping:
        mapping = _Mapping(verbs=[_SHORTCUTS[name]] if name in _SHORTCUTS else [])

        def read(file: str, values: Iterable[Node]) -> None:
            for value in values:
                path = self.literal(file, value)
                if path is None:
                    is_named = any(n.type in ("identifier", "field_access") for n in walk(value))
                    mapping.error = "constant_reference" if is_named else "non_literal_path"
                else:
                    mapping.paths.append(path)

        for label, values in _arguments(mark.node):
            if label in ("value", "path") and mark.given is None:
                read(mark.file, values)
            elif label == "method" and name == "RequestMapping":
                mapping.verbs += [text(v).rsplit(".", 1)[-1] for v in values]
        if mark.given is not None:
            read(*mark.given)
        return mapping

    def request_mapping(self, marks: dict[str, _Mark]) -> _Mapping | None:
        mark = marks.get("RequestMapping")
        return self.mapping("RequestMapping", mark) if mark is not None else None


@dataclass(frozen=True)
class _Inherited:
    """A mapped method outside a controller; a controller may implement it."""

    file: str
    method: Node
    own: _Mapping
    mapping: _Mapping
    lines: tuple[int, int]
    gap: Callable[..., None]


def _unconstrained(source: str) -> str:
    """`{id:[0-9]{2}}` -> `{id}`: the constraint of a path variable ends where its braces close."""
    out, at = [], 0
    while (start := source.find("{", at)) >= 0:
        end, level = start + 1, 1
        while end < len(source) and level and source[end] != "/":
            level += {"{": 1, "}": -1}.get(source[end], 0)
            end += 1
        name, colon, _ = source[start + 1:end - 1].partition(":")
        constrained = not level and colon and is_word(name)
        out.append(source[at:start] + (f"{{{name}}}" if constrained else source[start]))
        at = end if constrained else start + 1
    return "".join(out) + source[at:]


def _pattern(source: str) -> tuple[str, ...]:
    """Segments of a Spring path pattern; raises ValueError with the reason code."""
    if "${" in source or "#{" in source:
        raise ValueError("property_placeholder")
    segments = []
    for segment in split_path(_unconstrained(source)):
        inner = segment[1:-1] if segment.startswith("{") and segment.endswith("}") else ""
        if is_word(inner, "_-"):
            segments.append(PARAM)
        elif inner.startswith("$") and len(inner) > 1 and not any(c in "{}$" for c in inner[1:]):
            segments.append("{" + inner[1:] + "}")  # a setting whose value is not shown
        elif any(c in segment for c in "{}*?"):
            raise ValueError("unsupported_pattern")
        else:
            segments.append(segment)
    return tuple(segments)


def _module_of(path: str) -> str:
    return path[: path.index("src/main/")] if "src/main/" in path else ""


@dataclass(frozen=True)
class _Address:
    """One path of a mapping, and where it holds when settings files decide it."""

    path: Path
    environment: str = ""
    settings: tuple[tuple[str, int], ...] = ()


class _Addresses:
    """The paths a written path stands for: one, or one for each value its settings have."""

    def __init__(self, files: dict[str, str], context_of: Callable[[str], str]) -> None:
        self.context_of = context_of
        self.settings: dict[str, Settings] = {}
        for name, source in sorted(files.items()):
            if is_application_file(name):
                self.settings.setdefault(_module_of(name), Settings()).add(name, source)

    def of(self, file: str, rest: str, gap: Callable[..., None]) -> list[_Address]:
        try:
            written = f"{self.context_of(file)}/{rest}"
            if "${" not in written:
                return [_Address(_pattern(written))]
        except ValueError as reason:
            gap(str(reason))
            return []
        settings = self.settings.get(_module_of(file), Settings())
        found: dict[Path, dict[str, tuple[Setting, ...]]] = {}
        lost: dict[tuple[str, str], bool] = {}  # (reason, setting) -> an environment with a name lacks it
        for environment in sorted(settings.environments):
            try:
                text, used = settings.fill(written, environment)
                found.setdefault(_pattern(text), {})[environment] = used
            except (SettingMissing, SettingUnsure) as error:
                key = error.reason, str(error)
                lost[key] = lost.get(key, False) or bool(environment) or isinstance(error, SettingUnsure)
            except ValueError as error:
                lost[str(error), ""] = True
        for (reason, name), counts in lost.items():
            if counts or not found:  # a server may have a value in each environment and no default
                gap(reason, name)
        everywhere = len(found) == 1 and not lost
        return [self._address(path, by, everywhere) for path, by in found.items()]

    @staticmethod
    def _address(path: Path, by: dict[str, tuple[Setting, ...]], everywhere: bool) -> _Address:
        """Named are the default and the environments that set a value themselves, not those that follow it."""
        own = {e: used for e, used in by.items() if not e or any(s.environment == e for s in used)}
        spots = dict.fromkeys((s.file, s.line) for used in own.values() for s in used)
        label = "" if everywhere else ", ".join(e or DEFAULT_ENVIRONMENT for e in own)
        return _Address(path, label, tuple(spots))


def _context_path(name: str, source: str) -> list[tuple[str, int]]:
    """(context path, line) and (servlet path, line) as far as one application settings file sets them.

    Raises `ValueError` when the file cannot be read, or sets one of them to what is no plain value."""
    found = dict.fromkeys(("server.servlet.context-path", "spring.mvc.servlet.path"), ("", 0))
    for document in documents(name, source):
        for label, value, number in document:
            if label not in found:
                continue
            if value is None:
                raise ValueError(f"line {number}: {label} is no plain value")
            if name.endswith(".properties") or not found[label][0]:
                found[label] = value, number
    return [(v, number) for v, number in found.values() if v.strip("/")]


def _camel(words: str) -> str:
    spaced = "".join(c if c.isascii() and c.isalnum() else " " for c in words)
    return "".join(w[:1].upper() + w[1:] for w in spaced.split())


def _operations(name: str, source: str) -> list[tuple[str, str, int, str, str]]:
    """(path, verb, line, operationId, first tag); an unreadable path item has no verb."""
    found = []
    if name.endswith(".json"):
        lines = source.splitlines()
        for path, item in json.loads(source).get("paths", {}).items():
            number = next((i for i, raw in enumerate(lines, 1) if json.dumps(path) in raw), 1)
            for verb, operation in item.items():
                if verb in _OPERATIONS:
                    tags = operation.get("tags") or [""]
                    found.append((path, verb.upper(), number, operation.get("operationId", ""), tags[0]))
                elif verb == "$ref":
                    found.append((path, "", number, "", ""))
        return found
    paths = parse_yaml(source)[0].children.get("paths", Entry())
    for path, item in paths.children.items():
        if "$ref" in item.children or item.value or item.members:
            found.append((path, "", item.line, "", ""))
        for verb, operation in item.children.items():
            if verb in _OPERATIONS:
                label = operation.children.get("operationId", Entry()).value
                tags = operation.children.get("tags", Entry()).items or [""]
                found.append((path, verb.upper(), operation.line, label, tags[0]))
    return found


def _pom_says(source: str) -> tuple[str, list[str], bool]:
    """(all its words, spec paths, grouped by tag) of a Maven file; raises `ElementTree.ParseError`."""
    words, specs, by_tag = [], [], False
    for element in ElementTree.fromstring(source).iter():
        name, value = element.tag.rsplit("}", 1)[-1], (element.text or "").strip()
        words.append(f"{name} {value}")
        if name == "inputSpec" and value:
            specs.append(value)
        options = [o.partition("=") for o in value.split(",")]
        by_tag = by_tag or (name == "useTags" and value == "true") or any(
            k.strip() == "useTags" and v.strip() == "true" for k, _, v in options)
    return " ".join(words), specs, by_tag


def _script_tokens(source: str) -> Iterator[tuple[str, str]]:
    """Words, quoted strings and signs of a Gradle script, comments left out. No pinned parser knows
    Groovy or Kotlin."""
    at, size = 0, len(source)
    while at < size:
        here, end = source[at], at + 1
        if source.startswith("//", at):
            end = source.find("\n", at)
            end = size if end < 0 else end
        elif source.startswith("/*", at):
            end = source.find("*/", at + 2)
            end = size if end < 0 else end + 2
        elif here in "\"'":
            while end < size and source[end] not in (here, "\n"):
                end += 2 if source[end] == "\\" else 1
            yield "string", source[at + 1:end]
            end += 1
        elif here.isalnum() or here == "_":
            while end < size and (source[end].isalnum() or source[end] == "_"):
                end += 1
            yield "word", source[at:end]
        elif not here.isspace():
            yield "sign", here
        at = end


def _script_value(tokens: list[tuple[str, str]], at: int) -> str:
    """The text that stands at `at`: a string, the string handed to `file(...)`, else the name written."""
    name = ""
    while at < len(tokens) and (
        (tokens[at][0] == "word" and (not name or name.endswith("."))) or (name and tokens[at] == ("sign", "."))
    ):
        name += tokens[at][1]
        at += 1
    if not name and at < len(tokens) and tokens[at][0] == "string":
        return tokens[at][1]
    if tokens[at:at + 1] == [("sign", "(")] and at + 1 < len(tokens) and tokens[at + 1][0] == "string":
        return tokens[at + 1][1]
    return name


def _gradle_says(source: str) -> tuple[str, list[str], bool]:
    """(all its words, spec paths, grouped by tag) of a Gradle script."""
    tokens = list(_script_tokens(source))
    specs, by_tag = [], False
    for at, (kind, value) in enumerate(tokens):
        after = tokens[at + 1:at + 4]
        if (kind, value) == ("word", "inputSpec"):
            if after[:1] == [("sign", "=")]:
                specs.append(_script_value(tokens, at + 2))
            elif after == [("sign", "."), ("word", "set"), ("sign", "(")]:
                specs.append(_script_value(tokens, at + 4))
        elif value == "useTags" and kind != "sign":
            by_tag = by_tag or next((v for k, v in after if k != "sign" and v != "to"), "") == "true"
    return " ".join(v for _, v in tokens), [s for s in specs if s], by_tag


def _generators(files: dict[str, str]) -> list[tuple[str, str | None, bool]]:
    """(build file, spec path, interfaces grouped by tag) for every Spring generator;
    the path is None for a Maven file that cannot be read."""
    found: list[tuple[str, str | None, bool]] = []
    for name, source in files.items():
        if not _is_build(name) or "openapi" not in source.lower() or "spring" not in source:
            continue  # cheap: such a file has no generator to tell of
        try:
            words, specs, by_tag = (_pom_says if name.endswith(".xml") else _gradle_says)(source)
        except ElementTree.ParseError:
            found.append((name, None, False))
            continue
        if "openapi" not in words.lower() or "spring" not in words:
            continue
        for spec in specs:
            for folder in _BUILD_FOLDERS:
                for written in (f"${{{folder}}}", f"${folder}"):
                    spec = spec.replace(f"{written}/", "").replace(written, "")
            found.append((name, posixpath.normpath(posixpath.join(posixpath.dirname(name), spec.strip())), by_tag))
    return found


class SpringRouteReader:
    name = "spring-routes"
    version = f"7+{grammar_version('tree-sitter-java')}+{grammar_version('PyYAML')}"
    side = "route"
    servers: tuple[str, ...] = ("java", "spring")

    def __init__(self, servers: Servers | None = None) -> None:
        self._servers = servers

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        if is_application_file(rel_path) or _is_build(rel_path) or _may_be_spec(rel_path):
            return "spring-config"
        return None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(
            node.type in ("annotation", "marker_annotation") and _simple(node) in _MAPPINGS
            for name, source in files.items() if name.endswith(".java") and "Mapping" in source
            for node in walk(parse_loosely("java", source.encode("utf-8"))))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        server = self._servers.open(repo, "java", files) if self._servers is not None else None
        if self._servers is None or server is None:
            return self._read(repo, files, config, None)
        try:
            return self._read(repo, files, config, server)
        except ServerFailed:
            return self._read(repo, files, config, None)  # nothing of a failed server is kept
        finally:
            self._servers.done(server)

    def _read(
        self, repo: str, files: dict[str, str], config: MapConfig, server: LanguageServer | None
    ) -> ReadResult:
        result = ReadResult()
        configured = config.source(repo).prefix
        contexts: dict[str, set[str]] = {}
        unsettled: set[str] = set()  # modules with a settings file that may set another path
        for name, source in files.items():
            if _is_settings(name):
                try:
                    parts = _context_path(name, source)
                except ValueError as error:
                    result.unread.append(Unread(repo, name, f"parse_error: {error}"))
                    unsettled.add(_module_of(name))
                    continue
                if parts:
                    contexts.setdefault(_module_of(name), set()).add("/".join(v.strip("/") for v, _ in parts))
                    if configured is None:
                        result.prefixes += [Prefix(repo, f"/{v.strip('/')}", name, number) for v, number in parts]

        def context_of(name: str) -> str:
            if configured is not None:
                return configured
            if _module_of(name) in unsettled:
                raise ValueError(SettingUnsure.reason)
            values = contexts.get(_module_of(name), set())
            if len(values) > 1:
                raise ValueError("ambiguous_context_path")
            return next(iter(values), "")

        addresses = _Addresses(files, context_of)
        declared: set[str] = set()
        implementers: dict[str, list[_Implementer]] = {}
        java = _Java(server)
        for name, source in one_by_one(sorted(files.items())):
            if not name.endswith(".java"):
                continue
            try:
                java.load(name, parse("java", source))
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
        inherited: list[_Inherited] = []
        for name in java.roots:
            self._file(repo, name, java, addresses, declared, implementers, inherited, result)
        for item in inherited:
            self._implemented(repo, item, java, addresses, result)
        self._generated(repo, files, addresses, declared, implementers, result)
        self._compared(repo, java, result)
        return result

    def _file(self, repo, name, java, addresses, declared, implementers, inherited, result) -> None:
        root = java.roots[name]
        for node in walk(root):
            if node.type == "interface_declaration":
                declared.add(text(child(node, "name")))
            if node.type not in ("class_declaration", "interface_declaration", "record_declaration"):
                continue
            owner = text(child(node, "name"))
            annotations = java.marks(name, node)
            own = java.request_mapping(annotations) or _Mapping()
            controller = bool(annotations.keys() & {"RestController", "Controller"})
            plain: dict[str, tuple[int, tuple[int, int]]] = {}
            for member in named(child(node, "body")):
                if member.type != "method_declaration":
                    continue
                method, body = child(member, "name"), child(member, "body")
                first, last = lines(member)
                declared_at = (first, line(body) if body is not None else last)
                marks = java.marks(name, member)
                mapped = False
                for label, annotation in marks.items():
                    if label not in _SHORTCUTS and label != "RequestMapping":
                        continue
                    mapped = True
                    mapping = java.mapping(label, annotation)
                    verbs = mapping.verbs or own.verbs or [ANY_VERB]
                    handler = f"{owner}.{text(method)}"

                    def gap(reason: str, setting: str = "", verbs=verbs, handler=handler, at=line(method)) -> None:
                        detail = f"{handler} ${{{setting}}}" if setting else handler
                        result.gaps.append(
                            Gap("route", reason, repo, name, at, ",".join(verbs), "", detail))

                    if "FeignClient" in annotations:
                        continue  # a request, not a route: see `spring_clients`
                    if not controller:
                        inherited.append(_Inherited(name, method, own, mapping, declared_at, gap))
                    elif own.error or mapping.error:
                        gap(own.error or mapping.error)
                    else:
                        routes = []
                        for head in own.paths or [""]:
                            for tail in mapping.paths or [""]:
                                routes += [
                                    Route(repo, name, line(method), v, to.path, handler, lines=declared_at,
                                          handler_file=name, handler_lines=(first, last),
                                          environment=to.environment, settings=to.settings)
                                    for to in addresses.of(name, f"{head}/{tail}", gap) for v in verbs
                                ]
                        result.routes += dict.fromkeys(routes)
                if not mapped:
                    plain[text(method)] = (line(method), (first, last))
            interfaces = child(node, "interfaces")
            if controller and interfaces is not None:
                for kind in walk(interfaces):
                    if kind.type == "type_identifier":
                        implementers.setdefault(text(kind), []).append(_Implementer(
                            name, owner, java.request_mapping(annotations), plain))

    def _compared(self, repo, java, result) -> None:
        """A route only the Spring server sees becomes a gap. Its path is not taken over: for a
        constant it cannot resolve it puts the constant's name, and it skips composed annotations."""
        listed = java.server.framework_routes() if java.server is not None else None
        for route in listed or []:
            root, at = java.roots.get(route.file), route.row + 1
            method = next((
                child(n, "name") for n in (walk(root) if root is not None else ())
                if n.type == "method_declaration" and lines(n)[0] <= at <= lines(n)[1]), None)
            number = line(method) if method is not None else at
            known = any(
                r.verb in (route.verb, ANY_VERB) and r.handler_file == route.file
                and r.handler_lines[0] <= number <= r.handler_lines[1] for r in result.routes
            ) or any(g.file == route.file and g.line == number for g in result.gaps)
            if not known:
                name = text(method) if method is not None else ""
                result.gaps.append(Gap("route", "framework_route_not_read", repo, route.file, number, route.verb,
                                       detail=name))

    def _implemented(self, repo, item, java, addresses, result) -> None:
        """Routes of controllers that the server says implement a mapped interface method."""
        row, column = item.method.start_point
        places = java.server.implementations(item.file, row, column) if java.server is not None else []
        found = False
        for place in places:
            method = java.node_at(place)
            holder = method
            while holder is not None and holder.type not in ("class_declaration", "record_declaration"):
                holder = holder.parent
            if method is None or method.type != "method_declaration" or holder is None:
                continue
            marks = java.marks(place.file, holder)
            if not marks.keys() & {"RestController", "Controller"}:
                continue
            found = True
            if java.marks(place.file, method).keys() & {*_SHORTCUTS, "RequestMapping"}:
                continue  # its own mapping wins, and that one is already a route
            base = java.request_mapping(marks) or item.own
            if base.error or item.mapping.error:
                item.gap(base.error or item.mapping.error)
                continue
            handler = f"{text(child(holder, 'name'))}.{text(child(method, 'name'))}"
            for head in base.paths or [""]:
                for tail in item.mapping.paths or [""]:
                    result.routes += [
                        Route(repo, item.file, row + 1, verb, to.path, handler, f"{place.file}:{place.row + 1}",
                              lines=item.lines, handler_file=place.file, handler_lines=lines(method),
                              environment=to.environment, settings=to.settings)
                        for to in addresses.of(place.file, f"{head}/{tail}", item.gap)
                        for verb in item.mapping.verbs or base.verbs or [ANY_VERB]
                    ]
        if not found:
            item.gap("not_a_controller")

    def _generated(self, repo, files, addresses, declared, implementers, result) -> None:
        """Routes the server takes from its OpenAPI file through generated interfaces."""
        for build, spec, by_tag in _generators(files):
            if spec is None:
                result.unread.append(Unread(repo, build, "parse_error: not well-formed XML"))
                continue
            if spec not in files:
                result.gaps.append(Gap("route", "openapi_spec_not_read", repo, build, 1, detail=spec))
                continue
            try:
                operations = _operations(spec, files[spec])
            except (ValueError, AttributeError) as error:
                result.unread.append(Unread(repo, spec, f"parse_error: {type(error).__name__}"))
                continue
            for path, verb, number, operation, tag in operations:
                interface = _camel(tag if by_tag else (split_path(path) or ("",))[0]) + "Api"
                found = [
                    i for i in implementers.get(interface, [])
                    if interface not in declared and operation in i.methods
                ]

                def gap(reason: str, setting: str = "") -> None:
                    detail = f"{operation} ${{{setting}}}" if setting else operation
                    result.gaps.append(Gap("route", reason, repo, spec, number, verb, path, detail))

                if not verb:
                    gap("unreadable_path_item")
                    continue
                if len(found) != 1:
                    gap("handler_unresolved")
                    continue
                target = found[0]
                at, whole = target.methods[operation]
                if target.mapping is None:
                    gap("unknown_base_path")
                    continue
                if target.mapping.error:
                    gap(target.mapping.error)
                    continue
                for head in target.mapping.paths or [""]:
                    result.routes += [
                        Route(repo, spec, number, verb, to.path, f"{target.name}.{operation}",
                              f"{target.file}:{at}", lines=(number, number), handler_file=target.file,
                              handler_lines=whole, environment=to.environment, settings=to.settings)
                        for to in addresses.of(target.file, f"{head}/{path}", gap)
                    ]
