"""Java Spring routes: class mapping plus method mapping annotations."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from kagkit.adapters.route_map.lexer import (
    LexError,
    Tok,
    closing,
    is_punct,
    split_commas,
    tokenize,
)
from kagkit.domain.route_map import ANY_VERB, PARAM, Gap, MapConfig, Route, Unread, split_path
from kagkit.ports.route_map import ReadResult

_SHORTCUTS = {
    "GetMapping": "GET",
    "PostMapping": "POST",
    "PutMapping": "PUT",
    "PatchMapping": "PATCH",
    "DeleteMapping": "DELETE",
}


@dataclass
class _Mapping:
    paths: list[str] = field(default_factory=list)
    verbs: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class _Class:
    name: str
    annotations: set[str]
    mapping: _Mapping
    depth: int = 0  # brace depth of its body


def _strings(tokens: list[Tok]) -> list[str] | None:
    """Values of one literal or an array of literals, else None."""
    array = is_punct(tokens, 0, "{") and closing(tokens, 0) == len(tokens) - 1
    items = split_commas(tokens[1:-1]) if array else [tokens]
    if not all(len(item) == 1 and item[0].kind == "str" for item in items):
        return None
    return [item[0].value for item in items]


def _mapping(name: str, args: list[Tok]) -> _Mapping:
    mapping = _Mapping(verbs=[_SHORTCUTS[name]] if name in _SHORTCUTS else [])
    for argument in split_commas(args):
        key, value = "value", argument
        if len(argument) > 2 and is_punct(argument, 1, "="):
            key, value = argument[0].value, argument[2:]
        if key in ("value", "path"):
            values = _strings(value)
            if values is None:
                named = any(t.kind == "id" for t in value)
                mapping.error = "constant_reference" if named else "non_literal_path"
            else:
                mapping.paths += values
        elif key == "method" and name == "RequestMapping":
            items = split_commas(value[1:-1]) if is_punct(value, 0, "{") else [value]
            mapping.verbs += [item[-1].value for item in items]
    return mapping


def _pattern(text: str) -> tuple[str, ...]:
    """Segments of a Spring path pattern; raises ValueError with the reason code."""
    if "${" in text or "#{" in text:
        raise ValueError("property_placeholder")
    previous = None
    while previous != text:  # drop regex constraints, including nested braces
        previous, text = text, re.sub(r"\{(\w+):(?:[^{}/]|\{[^{}]*\})*\}", r"{\1}", text)
    segments = []
    for segment in split_path(text):
        if re.fullmatch(r"\{\w+\}", segment):
            segments.append(PARAM)
        elif any(c in segment for c in "{}*?"):
            raise ValueError("unsupported_pattern")
        else:
            segments.append(segment)
    return tuple(segments)


class SpringRouteReader:
    def language(self, rel_path: str) -> str | None:
        return "java" if rel_path.endswith(".java") else None

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        result = ReadResult()
        for name, text in sorted(files.items()):
            try:
                tokens = tokenize(text, "java")
            except LexError as error:
                result.unread.append(Unread(repo, name, f"tokenize_error: {error}"))
                continue
            self._file(repo, name, tokens, config.source(repo).prefix, result)
        return result

    def _file(self, repo: str, file: str, tokens: list[Tok], prefix: str, result: ReadResult) -> None:
        classes: list[_Class] = []
        pending: dict[str, _Mapping | None] = {}  # annotations waiting for a declaration
        declared: _Class | None = None
        depth = i = 0
        while i < len(tokens):
            token = tokens[i]
            if is_punct(tokens, i, "@") and i + 1 < len(tokens) and tokens[i + 1].value != "interface":
                j = i + 1
                while is_punct(tokens, j + 1, "."):
                    j += 2
                name = tokens[j].value
                args: list[Tok] = []
                if is_punct(tokens, j + 1, "("):
                    end = closing(tokens, j + 1)
                    args, j = tokens[j + 2 : end], end
                is_mapping = name in _SHORTCUTS or name == "RequestMapping"
                pending[name] = _mapping(name, args) if is_mapping else None
                i = j + 1
                continue
            if token.kind == "id" and token.value in ("class", "interface", "record", "enum"):
                if not is_punct(tokens, i - 1, ".") and i + 1 < len(tokens) and tokens[i + 1].kind == "id":
                    mapping = pending.get("RequestMapping") or _Mapping()
                    declared = _Class(tokens[i + 1].value, set(pending), mapping)
                    pending = {}
                    i += 2
                    continue
            if is_punct(tokens, i, "("):
                method = tokens[i - 1]
                in_body = classes and depth == classes[-1].depth and declared is None
                if in_body and pending and method.kind == "id":
                    for annotation in pending.values():
                        if annotation is not None:
                            self._route(repo, file, method, classes[-1], annotation, prefix, result)
                    pending = {}
                i = closing(tokens, i) + 1
                continue
            if is_punct(tokens, i, "{"):
                depth += 1
                if declared is not None:
                    declared.depth = depth
                    classes.append(declared)
                    declared = None
                pending = {}
            elif is_punct(tokens, i, "}"):
                if classes and classes[-1].depth == depth:
                    classes.pop()
                depth -= 1
                pending = {}
            elif is_punct(tokens, i, ";") or is_punct(tokens, i, "="):
                pending = {}
            i += 1

    def _route(
        self,
        repo: str,
        file: str,
        method: Tok,
        owner: _Class,
        mapping: _Mapping,
        prefix: str,
        result: ReadResult,
    ) -> None:
        handler = f"{owner.name}.{method.value}"
        verbs = mapping.verbs or owner.mapping.verbs or [ANY_VERB]

        def gap(reason: str) -> None:
            result.gaps.append(
                Gap("route", reason, repo, file, method.line, ",".join(verbs), "", handler)
            )

        if "FeignClient" in owner.annotations:
            return gap("client_interface_not_read")
        if not owner.annotations & {"RestController", "Controller"}:
            return gap("not_a_controller")
        error = owner.mapping.error or mapping.error
        if error:
            return gap(error)
        routes = []
        for head in owner.mapping.paths or [""]:
            for tail in mapping.paths or [""]:
                try:
                    path = _pattern(f"{prefix}/{head}/{tail}")
                except ValueError as reason:
                    gap(str(reason))
                    continue
                routes += [Route(repo, file, method.line, verb, path, handler) for verb in verbs]
        result.routes += dict.fromkeys(routes)
