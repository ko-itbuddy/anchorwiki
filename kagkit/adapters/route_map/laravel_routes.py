"""Laravel routes in `routes/*.php`: verbs, match, resources and nested groups."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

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

_VERBS = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "delete": "DELETE",
          "options": "OPTIONS", "any": ANY_VERB}
_CONTROL = frozenset("if elseif else for foreach while switch do try catch".split())
_END_CONTROL = frozenset("endif endforeach endfor endwhile endswitch".split())
# Chain links that change neither the path nor the handler.
_NEUTRAL = frozenset(
    "middleware withoutMiddleware name as namespace domain where whereNumber whereAlpha whereIn "
    "whereUuid whereUlid whereAlphaNumeric can scopeBindings withoutScopedBindings missing "
    "withTrashed block defaults".split()
)
_IGNORED = frozenset("pattern patterns model bind current currentRouteName has is".split())
_RESOURCE = (
    ("index", "GET", ""), ("create", "GET", "create"), ("store", "POST", ""),
    ("show", "GET", PARAM), ("edit", "GET", PARAM + "/edit"), ("update", "PUT", PARAM),
    ("update", "PATCH", PARAM), ("destroy", "DELETE", PARAM),
)
_Link = tuple[str, list[list[Tok]], int]  # (method, arguments, line)


@dataclass(frozen=True)
class _Context:
    prefix: str = ""
    controller: str = ""
    broken: str = ""  # reason code that makes every route in this scope unreadable


class _Unreadable(Exception):
    pass


def _literal(tokens: list[Tok]) -> str:
    if len(tokens) == 1 and tokens[0].kind == "str":
        return tokens[0].value
    named = any(t.kind == "id" for t in tokens) and not any(t.kind == "var" for t in tokens)
    raise _Unreadable("constant_reference" if named else "non_literal_path")


def _array(tokens: list[Tok]) -> list[list[Tok]] | None:
    if is_punct(tokens, 0, "[") and closing(tokens, 0) == len(tokens) - 1:
        return split_commas(tokens[1:-1])
    if len(tokens) > 2 and tokens[0].value == "array" and is_punct(tokens, 1, "("):
        return split_commas(tokens[2:-1])
    return None


def _strings(tokens: list[Tok]) -> list[str]:
    items = _array(tokens)
    return [_literal(item) for item in ([tokens] if items is None else items)]


def _class_name(tokens: list[Tok]) -> str:
    """`Ns\\UserController::class` -> UserController."""
    if len(tokens) >= 3 and tokens[-1].value == "class" and tokens[-2].value == "::":
        return tokens[-3].value
    return ""


def _handler(tokens: list[Tok], context: _Context) -> str:
    items = _array(tokens)
    if items is not None and len(items) == 2 and _class_name(items[0]):
        method = items[1][0].value if items[1][0].kind == "str" else "?"
        return f"{_class_name(items[0])}.{method}"
    if _class_name(tokens):
        return f"{_class_name(tokens)}.__invoke"
    if len(tokens) == 1 and tokens[0].kind == "str":
        value = tokens[0].value.rsplit("\\", 1)[-1]
        if "@" in value:
            return value.replace("@", ".")
        return f"{context.controller}.{value}" if context.controller else value
    if tokens and tokens[0].value in ("function", "fn", "static"):
        return "closure"
    return "?"


def _variants(path: str) -> list[tuple[str, ...]]:
    """One path per optional parameter present or absent."""
    variants: list[tuple[str, ...]] = [()]
    for segment in split_path(path):
        parameter = re.fullmatch(r"\{\w+(?::\w+)?(\?)?\}", segment)
        if parameter is None and any(c in segment for c in "{}"):
            raise _Unreadable("unsupported_pattern")
        if parameter and parameter.group(1):
            variants += [(*v, PARAM) for v in variants]
        else:
            variants = [(*v, PARAM if parameter else segment) for v in variants]
    return variants


def _chain_at(tokens: list[Tok], i: int) -> tuple[list[_Link], int]:
    """Parse `Route::a(..)->b(..)` with `i` at `::`; return the links and the next index."""
    chain: list[_Link] = []
    while (is_punct(tokens, i, "::") or is_punct(tokens, i, "->")) and is_punct(tokens, i + 2, "("):
        end = closing(tokens, i + 2)
        chain.append((tokens[i + 1].value, split_commas(tokens[i + 3 : end]), tokens[i + 1].line))
        i = end + 1
    return chain, i


class _File:
    def __init__(self, repo: str, file: str, tokens: list[Tok], result: ReadResult) -> None:
        self.repo, self.file, self.tokens, self.result = repo, file, tokens, result

    def gap(self, reason: str, line: int, detail: str = "") -> None:
        self.result.gaps.append(Gap("route", reason, self.repo, self.file, line, "", "", detail))

    def block(self, start: int, end: int, context: _Context) -> None:
        """Walk statements; any block that is not a route group registers dynamically."""
        tokens = self.tokens
        dynamic = replace(context, broken=context.broken or "dynamic_registration")
        braceless = False
        alternative = 0  # depth of `if (..): ... endif;`
        i = start
        while i < end:
            token = tokens[i]
            word = token.value if token.kind == "id" else ""
            if word == "Route" and is_punct(tokens, i + 1, "::"):
                i = self.statement(i + 1, dynamic if braceless or alternative else context)
                continue
            if word in _CONTROL:
                j = i + 1
                if is_punct(tokens, j, "("):
                    j = closing(tokens, j) + 1
                if is_punct(tokens, j, ":"):
                    alternative += word not in ("elseif", "else")
                elif not is_punct(tokens, j, "{"):
                    braceless = True
                i = j
                continue
            if word in _END_CONTROL:
                alternative = max(0, alternative - 1)
            elif word in ("require", "require_once", "include", "include_once"):
                if context.prefix.strip("/") or context.broken:
                    self.gap("included_file_prefix", token.line)
            elif token.kind == "var" and token.value in ("$router", "$route", "$api", "$app"):
                name = tokens[i + 2].value if is_punct(tokens, i + 1, "->") and i + 2 < end else ""
                if name in _VERBS or name in ("match", "resource", "apiResource", "group"):
                    self.gap("dynamic_registration", token.line, token.value)
            elif is_punct(tokens, i, "{"):
                closed = closing(tokens, i)
                self.block(i + 1, closed, dynamic)
                i, braceless = closed + 1, False
                continue
            elif is_punct(tokens, i, ";"):
                braceless = False
            i += 1

    def statement(self, i: int, context: _Context) -> int:
        chain, after = _chain_at(self.tokens, i)
        if not chain:
            return i + 1
        names = [name for name, _, _ in chain]
        context = self.attributes(chain, context)
        if "group" in names:
            _, args, line = chain[names.index("group")]
            self.group(i, after, args, context, line)
            return after
        terminal = next(
            (link for link in chain if link[0] not in _NEUTRAL | {"prefix", "controller"}), None
        )
        if terminal is None or terminal[0] in _IGNORED:
            return after
        try:
            self.register(chain, terminal, context)
        except _Unreadable as reason:
            self.gap(str(reason), terminal[2], f"Route::{terminal[0]}")
        return after

    def attributes(self, chain: list[_Link], context: _Context) -> _Context:
        """Prefix and controller set by the chain (or by a group's attribute array)."""
        try:
            for name, args, _ in chain:
                if name == "prefix" and args:
                    context = replace(context, prefix=f"{context.prefix}/{_literal(args[0])}")
                elif name == "controller" and args:
                    context = replace(context, controller=_class_name(args[0]))
                elif name == "group" and len(args) > 1:
                    items = _array(args[0])
                    if items is None:
                        raise _Unreadable("non_literal_path")
                    for item in items:
                        if item[0].value == "...":
                            raise _Unreadable("non_literal_path")
                        if len(item) > 2 and item[1].value == "=>" and item[0].value == "prefix":
                            context = replace(context, prefix=f"{context.prefix}/{_literal(item[2:])}")
        except _Unreadable as reason:
            return replace(context, broken=context.broken or str(reason))
        return context

    def group(self, start: int, end: int, args: list[list[Tok]], context: _Context, line: int) -> None:
        body = args[-1] if args else []
        opener = next((t for t in body if t.kind == "punct" and t.value == "{"), None)
        if opener is None or body[0].value not in ("function", "static"):
            self.gap("dynamic_registration", line, "Route::group")
            return
        # The argument tokens are the file's own objects, so identity gives the position back.
        position = next(k for k in range(start, end) if self.tokens[k] is opener)
        self.block(position + 1, closing(self.tokens, position), context)

    def register(self, chain: list[_Link], terminal: _Link, context: _Context) -> None:
        name, args, line = terminal
        if context.broken:
            raise _Unreadable(context.broken)
        if name in _VERBS or name == "match":
            offset = 1 if name == "match" else 0
            if len(args) <= offset:
                raise _Unreadable("unsupported_registration")
            verbs = [v.upper() for v in _strings(args[0])] if name == "match" else [_VERBS[name]]
            path = f"{context.prefix}/{_literal(args[offset])}"
            handler = _handler(args[offset + 1], context) if len(args) > offset + 1 else "?"
            for segments in _variants(path):
                for verb in verbs:
                    self.add(line, verb, segments, handler)
        elif name in ("resource", "apiResource"):
            self.resource(chain, name, args, line, context)
        else:
            raise _Unreadable("unsupported_registration")

    def resource(
        self, chain: list[_Link], kind: str, args: list[list[Tok]], line: int, context: _Context
    ) -> None:
        if len(args) < 2 or not _class_name(args[1]) or any(n == "shallow" for n, _, _ in chain):
            raise _Unreadable("unsupported_registration")
        actions = [a for a, _, _ in _RESOURCE if kind == "resource" or a not in ("create", "edit")]
        limits = [(n, a[0]) for n, a, _ in chain if n in ("only", "except") and a]
        if len(args) > 2:
            for item in _array(args[2]) or [args[2]]:
                key = item[0].value
                if key in ("only", "except") and len(item) > 2:
                    limits.append((key, item[2:]))
                elif key not in ("names", "parameters", "middleware"):
                    raise _Unreadable("unsupported_registration")
        for how, value in limits:
            listed = _strings(value)
            actions = [a for a in actions if (a in listed) == (how == "only")]
        *parents, last = _literal(args[0]).split(".")
        base = "/".join([context.prefix, *(f"{p}/{PARAM}" for p in parents), last])
        for action, verb, tail in _RESOURCE:
            if action in actions:
                path = tuple(PARAM if s.startswith("{") else s for s in split_path(f"{base}/{tail}"))
                self.add(line, verb, path, f"{_class_name(args[1])}.{action}")

    def add(self, line: int, verb: str, path: tuple[str, ...], handler: str) -> None:
        route = Route(self.repo, self.file, line, verb, path, handler)
        if route not in self.result.routes:
            self.result.routes.append(route)


class LaravelRouteReader:
    def language(self, rel_path: str) -> str | None:
        return "php" if re.search(r"(^|/)routes/.+\.php$", rel_path) else None

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        result = ReadResult()
        source = config.source(repo)
        for name, text in sorted(files.items()):
            try:
                tokens = tokenize(text, "php")
            except LexError as error:
                result.unread.append(Unread(repo, name, f"tokenize_error: {error}"))
                continue
            # Only web.php has no framework-applied prefix; every other file must be declared.
            prefix = source.file_prefixes.get(name)
            if prefix is None and name.endswith("routes/web.php"):
                prefix = ""
            if prefix is None:
                context = _Context(broken="unmapped_route_prefix")
            else:
                context = _Context(prefix=f"{source.prefix}/{prefix}")
            _File(repo, name, tokens, result).block(0, len(tokens), context)
        return result
