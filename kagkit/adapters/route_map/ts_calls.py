"""HTTP calls in TypeScript and JavaScript: fetch, axios and axios instances."""

from __future__ import annotations

import posixpath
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
from kagkit.domain.route_map import PARAM, Call, Gap, MapConfig, Unread, split_path
from kagkit.ports.route_map import ReadResult

_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts")
_VERBS = ("get", "post", "put", "patch", "delete", "head", "options")
_BODY_VERBS = ("post", "put", "patch")
_CONSTANT = re.compile(r"[A-Z][A-Z0-9_]+$")
_ORIGIN = re.compile(r"(?:[a-zA-Z][\w+.-]*:)?//[^/]*")


@dataclass(frozen=True)
class _Base:
    """The base URL an axios client was created with."""

    text: str = ""  # literal value
    name: str = ""  # expression that needs a config mapping

    @property
    def is_set(self) -> bool:
        return bool(self.name or self.text)


@dataclass
class _Module:
    tokens: list[Tok]
    clients: dict[str, _Base] = field(default_factory=dict)  # local name -> base
    default: _Base | None = None
    exported: dict[str, str] = field(default_factory=dict)  # exported name -> local name
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)  # local -> (module, name)


class _Unreadable(Exception):
    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason)
        self.reason, self.detail = reason, detail


def _chain(tokens: list[Tok]) -> str:
    """Dotted name when the expression is only names and member access, else empty."""
    if not tokens or len(tokens) % 2 == 0:
        return ""
    for i, token in enumerate(tokens):
        if i % 2 == 0 and token.kind != "id":
            return ""
        if i % 2 == 1 and not (token.kind == "punct" and token.value in (".", "?.")):
            return ""
    return ".".join(t.value for t in tokens[::2])


def _object(tokens: list[Tok]) -> tuple[dict[str, list[Tok]], bool] | None:
    """Keys of an object literal and whether it holds a spread or computed key.

    A key written before a spread may be overridden by it, so it is left out.
    """
    if not (is_punct(tokens, 0, "{") and closing(tokens, 0) == len(tokens) - 1):
        return None
    keys: dict[str, list[Tok]] = {}
    spread = False
    for entry in split_commas(tokens[1:-1]):
        if is_punct(entry, 0, "...") or is_punct(entry, 0, "["):
            keys.clear()
            spread = True
        elif entry[0].kind in ("id", "str"):
            keys[entry[0].value] = entry[2:] if is_punct(entry, 1, ":") else entry[:1]
    return keys, spread


def _base_of(value: list[Tok]) -> _Base:
    if len(value) == 1 and value[0].kind == "str":
        return _Base(text=value[0].value)
    if len(value) == 1 and value[0].kind == "tmpl":
        parts = value[0].value
        if all(kind == "lit" for kind, _ in parts):
            return _Base(text="".join(v for _, v in parts))
        if len(parts) == 1:
            return _Base(name=_chain(parts[0][1]) or "<expression>")
    head = []  # `SETTINGS.URL || "/api"` and the like: name the first expression only
    for token in value:
        if token.kind != "id" and token.value not in (".", "?."):
            break
        head.append(token)
    return _Base(name=_chain(head) or "<expression>")


def _parts(expr: list[Tok]) -> list[tuple[str, object]]:
    """Flatten literals, templates and `+` into ("lit", text) / ("expr", tokens)."""
    terms: list[list[Tok]] = [[]]
    depth = 0
    for token in expr:
        if token.kind == "punct" and token.value in ("(", "[", "{"):
            depth += 1
        elif token.kind == "punct" and token.value in (")", "]", "}"):
            depth -= 1
        if depth == 0 and token.kind == "punct" and token.value == "+":
            terms.append([])
        else:
            terms[-1].append(token)
    parts: list[tuple[str, object]] = []
    for term in terms:
        if len(term) == 1 and term[0].kind == "str":
            parts.append(("lit", term[0].value))
        elif len(term) == 1 and term[0].kind == "tmpl":
            parts += term[0].value
        else:
            parts.append(("expr", term))
    return parts


def _parameter(expr: list[Tok]) -> None:
    """Accept a value that fills one path segment; raise for anything else."""
    name = _chain(expr)
    if name:
        if _CONSTANT.match(name.rsplit(".", 1)[-1]):
            raise _Unreadable("constant_reference", name)
        return
    wrapper = len(expr) > 2 and expr[0].value in ("encodeURIComponent", "String", "Number")
    if wrapper and is_punct(expr, 1, "(") and closing(expr, 1) == len(expr) - 1:
        return _parameter(expr[2:-1])
    raise _Unreadable("non_literal_path")


def _path(
    expr: list[Tok], base: _Base, relative_ok: bool, repo: str, config: MapConfig
) -> tuple[tuple[str, ...], str]:
    """Segments of the request path and the source a config mapping restricts it to."""
    only = ""

    def mapped(key: str) -> str:
        nonlocal only
        found = config.base_url(repo, key)
        if found is None:
            raise _Unreadable("unmapped_base_url", key)
        only = found.source
        return found.prefix.rstrip("/")

    parts = _parts(expr)
    if not any(kind == "lit" and value for kind, value in parts):
        name = _chain(expr)
        if name and (_CONSTANT.match(name.rsplit(".", 1)[-1]) or "." in name):
            raise _Unreadable("constant_reference", name)
        raise _Unreadable("non_literal_path", name)
    if parts[0][0] == "expr":
        name = _chain(parts[0][1])
        following = parts[1][1] if len(parts) > 1 and parts[1][0] == "lit" else ""
        if not name or not str(following).startswith("/"):
            raise _Unreadable("non_literal_path", name)
        parts = [("lit", mapped(name)), *parts[1:]]
        base, relative_ok = _Base(), True

    # Join into one string with a marker for each interpolation, then cut query and fragment.
    text, values = "", []
    for kind, value in parts:
        if kind == "lit":
            text += str(value).replace("\0", "")
        else:
            text += "\0"
            values.append(value)
    text = re.split(r"[?#]", text, maxsplit=1)[0]

    origin = _ORIGIN.match(text)
    if origin:
        shown = re.sub(r"//[^/@]*@", "//", origin.group())
        if "\0" in shown:
            raise _Unreadable("unmapped_base_url", "<origin>")
        text = mapped(shown) + text[origin.end() :]
    elif base.name:
        text = mapped(base.name) + "/" + text.lstrip("/")
    elif base.text:
        prefix = base.text
        host = _ORIGIN.match(prefix)
        if host:
            prefix = mapped(re.sub(r"//[^/@]*@", "//", host.group())) + prefix[host.end() :]
        elif not prefix.startswith("/"):
            raise _Unreadable("relative_path")
        text = prefix.rstrip("/") + "/" + text.lstrip("/")
    elif not text.startswith("/") and not relative_ok:
        raise _Unreadable("relative_path")

    segments, used = [], 0
    for segment in split_path(text):
        if segment == "\0":
            _parameter(values[used])
            segments.append(PARAM)
            used += 1
        elif "\0" in segment:
            raise _Unreadable("partial_segment")
        elif segment in (".", ".."):
            raise _Unreadable("relative_path")
        else:
            segments.append(segment)
    return tuple(segments), only


def _skip_type_arguments(tokens: list[Tok], i: int) -> int:
    if not is_punct(tokens, i, "<"):
        return i
    depth = 0
    for j in range(i, len(tokens)):
        if is_punct(tokens, j, "<"):
            depth += 1
        elif is_punct(tokens, j, ">"):
            depth -= 1
            if depth == 0:
                return j + 1
        elif is_punct(tokens, j, ";"):
            break
    return i


def _arguments(tokens: list[Tok], opening: int) -> list[list[Tok]]:
    return split_commas(tokens[opening + 1 : closing(tokens, opening)])


def _create_call(tokens: list[Tok], i: int) -> _Base | None:
    """The base of `axios.create(...)` starting at token `i`."""
    words = [t.value for t in tokens[i : i + 3]]
    if words != ["axios", ".", "create"] or not is_punct(tokens, i + 3, "("):
        return None
    args = _arguments(tokens, i + 3)
    if not args:
        return _Base()
    parsed = _object(args[0])
    if parsed is None:
        return _Base(name="<config>")
    keys, spread = parsed
    if "baseURL" in keys:
        return _base_of(keys["baseURL"])
    return _Base(name="<spread>") if spread else _Base()


def _declarations(module: _Module) -> None:
    tokens = module.tokens
    for i, token in enumerate(tokens):
        if token.kind != "id":
            continue
        base = _create_call(tokens, i)
        if base is not None:
            if i >= 2 and tokens[i - 2].value == "export" and tokens[i - 1].value == "default":
                module.default = base
                continue
            if not is_punct(tokens, i - 1, "="):
                continue
            j = i - 2
            while j > 1 and not is_punct(tokens, j - 1, ":") and tokens[j - 1].value not in ("const", "let", "var"):
                j -= 1
            if j >= 0 and tokens[j].kind == "id":
                name = tokens[j].value
                previous = module.clients.get(name)
                module.clients[name] = base if previous in (None, base) else _Base(name="<reassigned>")
                if j >= 2 and tokens[j - 2].value == "export":
                    module.exported[name] = name
        elif token.value == "import":
            _import(module, i)
        elif token.value == "export":
            _export(module, i)


def _import(module: _Module, i: int) -> None:
    tokens = module.tokens
    j = i + 1
    while j < len(tokens) and j < i + 200 and tokens[j].kind != "str" and tokens[j].value not in (";", "("):
        j += 1
    if j >= len(tokens) or tokens[j].kind != "str":
        return
    clause, source = tokens[i + 1 : j - 1], tokens[j].value
    if clause and clause[0].kind == "id" and clause[0].value != "type":
        module.imports[clause[0].value] = (source, "default")
    for k, token in enumerate(clause):
        if token.value == "{":
            for entry in split_commas(clause[k + 1 : closing(clause, k)]):
                module.imports[entry[-1].value] = (source, entry[0].value)


def _export(module: _Module, i: int) -> None:
    tokens = module.tokens
    if i + 2 >= len(tokens):
        return
    if tokens[i + 1].value == "default" and tokens[i + 2].kind == "id":
        module.exported["default"] = tokens[i + 2].value
    elif is_punct(tokens, i + 1, "{"):
        for entry in split_commas(tokens[i + 2 : closing(tokens, i + 1)]):
            module.exported[entry[-1].value] = entry[0].value


def _resolve(modules: dict[str, _Module], file: str, name: str) -> _Base | None:
    """A client imported through a relative path from a file of the same repository."""
    imported = modules[file].imports.get(name)
    if imported is None or not imported[0].startswith("."):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(file), imported[0]))
    stem = re.sub(r"\.[cm]?jsx?$", "", target)
    candidates = [target, *(stem + e for e in _EXTENSIONS), *(f"{target}/index{e}" for e in _EXTENSIONS)]
    found = [c for c in dict.fromkeys(candidates) if c in modules]
    if len(found) != 1:
        return None
    other = modules[found[0]]
    if imported[1] == "default" and other.default is not None:
        return other.default
    local = other.exported.get(imported[1])
    return other.clients.get(local) if local else None


def _default_bases(tokens: list[Tok]) -> list[_Base]:
    """Values assigned to `axios.defaults.baseURL`."""
    found = []
    for i, token in enumerate(tokens):
        words = [t.value for t in tokens[i : i + 6]]
        if words == ["axios", ".", "defaults", ".", "baseURL", "="]:
            end = i + 6
            while end < len(tokens) and tokens[end].value != ";" and tokens[end].line == token.line:
                end += 1
            found.append(_base_of(tokens[i + 6 : end]))
    return found


class TsCallReader:
    def language(self, rel_path: str) -> str | None:
        if rel_path.endswith((".d.ts", ".min.js")) or not rel_path.endswith(_EXTENSIONS):
            return None
        return "typescript" if rel_path.endswith((".ts", ".tsx", ".mts", ".cts")) else "javascript"

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        result = ReadResult()
        modules: dict[str, _Module] = {}
        for name, text in sorted(files.items()):
            try:
                jsx = name.endswith((".tsx", ".jsx", ".js"))
                modules[name] = _Module(tokenize(text, "js", jsx=jsx))
                _declarations(modules[name])
            except LexError as error:
                result.unread.append(Unread(repo, name, f"tokenize_error: {error}"))
        defaults = {base for m in modules.values() for base in _default_bases(m.tokens)}
        global_base = _Base()
        if len(defaults) == 1:
            global_base = next(iter(defaults))
        elif defaults:
            global_base = _Base(name="<several axios.defaults.baseURL>")
        for name in modules:
            _Calls(repo, name, modules, global_base, config, result).scan(modules[name].tokens)
        return result


@dataclass
class _Calls:
    repo: str
    file: str
    modules: dict[str, _Module]
    global_base: _Base
    config: MapConfig
    result: ReadResult

    def client(self, name: str) -> _Base | None:
        module = self.modules[self.file]
        if name in module.clients:
            return module.clients[name]
        if name == "axios" and module.imports.get(name, ("axios", ""))[0] == "axios":
            return self.global_base
        return _resolve(self.modules, self.file, name)

    def scan(self, tokens: list[Tok]) -> None:
        for i, token in enumerate(tokens):
            if token.kind == "tmpl":
                for kind, value in token.value:
                    if kind == "expr":
                        self.scan(value)
            elif token.kind == "id":
                self.visit(tokens, i)

    def visit(self, tokens: list[Tok], i: int) -> None:
        token = tokens[i]
        previous = tokens[i - 1].value if i else ""
        member = previous in (".", "?.")
        opening = _skip_type_arguments(tokens, i + 1)
        if not is_punct(tokens, opening, "("):
            return
        # `name(..) {` is a definition, not a call.
        definition = previous == "function" or is_punct(tokens, closing(tokens, opening) + 1, "{")
        args = _arguments(tokens, opening)
        if token.value == "fetch":
            if member and tokens[i - 2].value not in ("window", "globalThis", "self"):
                return
            if not definition:
                self.fetch(token.line, args, "fetch" in self.modules[self.file].imports)
        elif not member:
            base = self.client(token.value)
            if base is not None and not definition:
                self.config_call(token.line, base, args)
        elif i >= 2 and (token.value in _VERBS or token.value == "request"):
            receiver = tokens[i - 2]
            qualified = i >= 3 and tokens[i - 3].value in (".", "?.")
            base = None if qualified or receiver.kind != "id" else self.client(receiver.value)
            if base is None:
                parts = _parts(args[0]) if args else []
                if any(k == "lit" and str(v).startswith("/") for k, v in parts[:2]):
                    detail = receiver.value if receiver.kind == "id" else ""
                    self.gap(token.line, token.value.upper(), "unknown_client", detail)
            elif token.value == "request":
                self.config_call(token.line, base, args)
            elif args:
                position = 2 if token.value in _BODY_VERBS else 1
                parsed = _object(args[position]) if len(args) > position else None
                if parsed and "baseURL" in parsed[0]:
                    base = _base_of(parsed[0]["baseURL"])
                self.call(token.line, token.value.upper(), args[0], base, True)

    def fetch(self, line: int, args: list[list[Tok]], own: bool) -> None:
        if not args:
            return
        verb = "GET"
        if len(args) > 1:
            parsed = _object(args[1])
            if parsed is None:
                verb = ""
            else:
                keys, spread = parsed
                if "method" in keys:
                    value = keys["method"]
                    verb = value[0].value.upper() if len(value) == 1 and value[0].kind == "str" else ""
                elif spread:
                    verb = ""
        if own:
            self.gap(line, verb, "unknown_client", "fetch")
        else:
            self.call(line, verb, args[0], _Base(), False)

    def config_call(self, line: int, base: _Base, args: list[list[Tok]]) -> None:
        """`axios(config)`, `axios(url, config)` and `client.request(config)`."""
        if not args:
            return
        parsed = _object(args[0])
        url = None
        if parsed is None:
            url = args[0]
            if len(args) > 1:
                parsed = _object(args[1])
                if parsed is None:
                    return self.gap(line, "", "dynamic_verb")
        keys, spread = parsed or ({}, False)
        url = url or keys.get("url")
        if url is None:
            return self.gap(line, "", "non_literal_path", "<config>")
        method = keys.get("method")
        if method is None:
            verb = "" if spread else "GET"
        else:
            verb = method[0].value.upper() if len(method) == 1 and method[0].kind == "str" else ""
        if "baseURL" in keys:
            base = _base_of(keys["baseURL"])
        self.call(line, verb, url, base, True)

    def call(self, line: int, verb: str, url: list[Tok], base: _Base, axios: bool) -> None:
        if not verb:
            return self.gap(line, "", "dynamic_verb")
        try:
            path, source = _path(url, base, axios and base.is_set, self.repo, self.config)
        except _Unreadable as error:
            return self.gap(line, verb, error.reason, error.detail)
        self.result.calls.append(Call(self.repo, self.file, line, verb, path, source))

    def gap(self, line: int, verb: str, reason: str, detail: str = "") -> None:
        self.result.gaps.append(Gap("call", reason, self.repo, self.file, line, verb, "", detail))
