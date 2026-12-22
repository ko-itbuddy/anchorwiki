"""Java Spring routes: mapping annotations, context path and generated OpenAPI interfaces."""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, field

from kagkit.adapters.route_map.syntax import Node, ParseFailed, grammar_version, line, lines, named, parse, text, walk
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.yaml_tree import Entry, parse_yaml
from kagkit.domain.route_map import ANY_VERB, PARAM, Gap, MapConfig, Route, Unread, split_path
from kagkit.ports.route_map import ReadResult

_SHORTCUTS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
}
_OPERATIONS = ("get", "post", "put", "patch", "delete", "head", "options")
_SETTINGS = re.compile(r"(^|/)src/main/resources/application\.(properties|yml|yaml)$")
_BUILD = re.compile(r"(^|/)(pom\.xml|build\.gradle(\.kts)?)$")
_SPEC = re.compile(r"(^|/)([\w.-]*(openapi|swagger|api)[\w.-]*|src/main/resources/.+)\.(ya?ml|json)$",
                   re.IGNORECASE)
_SITE = re.compile(r"@(Get|Post|Put|Patch|Delete|Request)Mapping\b")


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


def _literal(node: Node, constants: dict[str, str]) -> str | None:
    if node.type == "string_literal":
        return "".join(text(c) for c in node.named_children)
    if node.type == "identifier":
        return constants.get(text(node))
    if node.type == "binary_expression" and text(child(node, "operator")) == "+":
        parts = [_literal(child(node, side), constants) for side in ("left", "right")]
        return None if None in parts else "".join(parts)
    return None


def _annotations(declaration: Node) -> dict[str, Node]:
    modifiers = next((c for c in declaration.named_children if c.type == "modifiers"), None)
    if modifiers is None:
        return {}
    return {
        text(child(a, "name")).rsplit(".", 1)[-1]: a
        for a in modifiers.named_children
        if a.type in ("annotation", "marker_annotation")
    }


def _mapping(name: str, annotation: Node, constants: dict[str, str]) -> _Mapping:
    mapping = _Mapping(verbs=[_SHORTCUTS[name]] if name in _SHORTCUTS else [])
    arguments = child(annotation, "arguments")
    for argument in named(arguments) if arguments is not None else []:
        label, value = "value", argument
        if argument.type == "element_value_pair":
            label, value = text(child(argument, "key")), child(argument, "value")
        array = value.type == "element_value_array_initializer"
        values = named(value) if array else [value]
        if label in ("value", "path"):
            read = [_literal(v, constants) for v in values]
            if None in read:
                is_named = any(n.type in ("identifier", "field_access") for n in walk(value))
                mapping.error = "constant_reference" if is_named else "non_literal_path"
            else:
                mapping.paths += read
        elif label == "method" and name == "RequestMapping":
            mapping.verbs += [text(v).rsplit(".", 1)[-1] for v in values]
    return mapping


def _request_mapping(annotations: dict[str, Node], constants: dict[str, str]) -> _Mapping | None:
    node = annotations.get("RequestMapping")
    return _mapping("RequestMapping", node, constants) if node is not None else None


def _pattern(source: str) -> tuple[str, ...]:
    """Segments of a Spring path pattern; raises ValueError with the reason code."""
    if "${" in source or "#{" in source:
        raise ValueError("property_placeholder")
    previous = None
    while previous != source:  # drop regex constraints, including nested braces
        previous, source = source, re.sub(r"\{(\w+):(?:[^{}/]|\{[^{}]*\})*\}", r"{\1}", source)
    segments = []
    for segment in split_path(source):
        if re.fullmatch(r"\{[\w-]+\}", segment):
            segments.append(PARAM)
        elif any(c in segment for c in "{}*?"):
            raise ValueError("unsupported_pattern")
        else:
            segments.append(segment)
    return tuple(segments)


def _module_of(path: str) -> str:
    return path[: path.index("src/main/")] if "src/main/" in path else ""


def _context_path(name: str, source: str) -> str:
    """Context path (and servlet path) set in one application settings file."""
    keys = ("server.servlet.context-path", "spring.mvc.servlet.path")
    found = dict.fromkeys(keys, "")
    if name.endswith(".properties"):
        for raw in source.splitlines():
            label, sep, value = raw.partition("=")
            if sep and label.strip() in found:
                found[label.strip()] = value.strip()
    else:
        for document in parse_yaml(source):
            for label in keys:
                entry: Entry | None = document
                for part in label.split("."):
                    entry = entry.children.get(part) if entry else None
                if entry and not found[label]:
                    found[label] = entry.value
    return "/".join(v for v in found.values() if v)


def _camel(words: str) -> str:
    return "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", words) if w)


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
        if "$ref" in item.children or item.value:
            found.append((path, "", item.line, "", ""))
        for verb, operation in item.children.items():
            if verb in _OPERATIONS:
                label = operation.children.get("operationId", Entry()).value
                tags = operation.children.get("tags", Entry()).items or [""]
                found.append((path, verb.upper(), operation.line, label, tags[0]))
    return found


def _generators(files: dict[str, str]) -> list[tuple[str, str, bool]]:
    """(build file, spec path, interfaces grouped by tag) for every Spring generator."""
    found = []
    for name, source in files.items():
        if not _BUILD.search(name):
            continue
        source = re.sub(r"<!--.*?-->", "", source, flags=re.DOTALL)
        if "openapi" not in source.lower() or "spring" not in source:
            continue
        module = posixpath.dirname(name)
        for match in re.finditer(r"""(?:<inputSpec>|\binputSpec(?:\.set\(|\s*=\s*))\s*["']?([^<"')\n]+)""", source):
            spec = re.sub(r"\$\{?(project\.basedir|basedir|projectDir|rootDir|project\.projectDir)\}?/?", "",
                          match.group(1).strip())
            tags = re.search(r"""useTags\W{0,5}true""", source) is not None
            found.append((name, posixpath.normpath(posixpath.join(module, spec)), tags))
    return found


class SpringRouteReader:
    name = "spring-routes"
    version = f"1+{grammar_version('tree-sitter-java')}"
    side = "route"

    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith(".java"):
            return "java"
        if _SETTINGS.search(rel_path) or _BUILD.search(rel_path) or _SPEC.search(rel_path):
            return "spring-config"
        return None

    def count_sites(self, files: dict[str, str]) -> int:
        return sum(len(_SITE.findall(source)) for name, source in files.items() if name.endswith(".java"))

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        result = ReadResult()
        configured = config.source(repo).prefix
        contexts: dict[str, set[str]] = {}
        for name, source in files.items():
            if _SETTINGS.search(name):
                if value := _context_path(name, source).strip("/"):
                    contexts.setdefault(_module_of(name), set()).add(value)

        def context_of(name: str) -> str:
            if configured is not None:
                return configured
            values = contexts.get(_module_of(name), set())
            if len(values) > 1:
                raise ValueError("ambiguous_context_path")
            return next(iter(values), "")

        declared: set[str] = set()
        implementers: dict[str, list[_Implementer]] = {}
        for name, source in sorted(files.items()):
            if not name.endswith(".java"):
                continue
            try:
                root = parse("java", source)
            except ParseFailed as error:
                result.unread.append(Unread(repo, name, f"parse_error: {error}"))
                continue
            self._file(repo, name, root, context_of, declared, implementers, result)
        self._generated(repo, files, context_of, declared, implementers, result)
        return result

    def _file(self, repo, name, root, context_of, declared, implementers, result) -> None:
        constants = {
            text(child(v, "name")): value
            for node in walk(root) if node.type == "field_declaration"
            for v in named(node) if v.type == "variable_declarator" and child(v, "value") is not None
            if (value := _literal(child(v, "value"), {})) is not None
        }
        for node in walk(root):
            if node.type == "interface_declaration":
                declared.add(text(child(node, "name")))
            if node.type not in ("class_declaration", "interface_declaration", "record_declaration"):
                continue
            owner = text(child(node, "name"))
            annotations = _annotations(node)
            own = _request_mapping(annotations, constants) or _Mapping()
            controller = bool(annotations.keys() & {"RestController", "Controller"})
            plain: dict[str, tuple[int, tuple[int, int]]] = {}
            for member in named(child(node, "body")):
                if member.type != "method_declaration":
                    continue
                method, body = child(member, "name"), child(member, "body")
                first, last = lines(member)
                declared_at = (first, line(body) if body is not None else last)
                marks = _annotations(member)
                mapped = False
                for label, annotation in marks.items():
                    if label not in _SHORTCUTS and label != "RequestMapping":
                        continue
                    mapped = True
                    mapping = _mapping(label, annotation, constants)
                    verbs = mapping.verbs or own.verbs or [ANY_VERB]
                    handler = f"{owner}.{text(method)}"

                    def gap(reason: str, verbs=verbs, handler=handler, at=line(method)) -> None:
                        result.gaps.append(
                            Gap("route", reason, repo, name, at, ",".join(verbs), "", handler))

                    if "FeignClient" in annotations:
                        gap("client_interface_not_read")
                    elif not controller:
                        gap("not_a_controller")
                    elif own.error or mapping.error:
                        gap(own.error or mapping.error)
                    else:
                        routes = []
                        for head in own.paths or [""]:
                            for tail in mapping.paths or [""]:
                                try:
                                    path = _pattern(f"{context_of(name)}/{head}/{tail}")
                                except ValueError as reason:
                                    gap(str(reason))
                                    continue
                                routes += [
                                    Route(repo, name, line(method), v, path, handler, lines=declared_at,
                                          handler_file=name, handler_lines=(first, last)) for v in verbs
                                ]
                        result.routes += dict.fromkeys(routes)
                if not mapped:
                    plain[text(method)] = (line(method), (first, last))
            interfaces = child(node, "interfaces")
            if controller and interfaces is not None:
                for kind in walk(interfaces):
                    if kind.type == "type_identifier":
                        implementers.setdefault(text(kind), []).append(_Implementer(
                            name, owner, _request_mapping(annotations, constants), plain))

    def _generated(self, repo, files, context_of, declared, implementers, result) -> None:
        """Routes the server takes from its OpenAPI file through generated interfaces."""
        for build, spec, by_tag in _generators(files):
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

                def gap(reason: str) -> None:
                    result.gaps.append(Gap("route", reason, repo, spec, number, verb, path, operation))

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
                    try:
                        route = _pattern(f"{context_of(target.file)}/{head}/{path}")
                    except ValueError as reason:
                        gap(str(reason))
                        continue
                    result.routes.append(Route(
                        repo, spec, number, verb, route, f"{target.name}.{operation}",
                        f"{target.file}:{at}", lines=(number, number), handler_file=target.file,
                        handler_lines=whole))
