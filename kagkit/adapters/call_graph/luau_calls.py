"""Bounded source positions and static calls for Lua and Luau."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from kagkit.domain.code_facts import SymbolFact

LUAU_ENDINGS = (".lua", ".luau")
MAX_SOURCE = 1_000_000
MAX_TOKENS = 120_000
MAX_DEPTH = 48
_KEYWORDS = frozenset(
    "and break continue do else elseif end export false for function if in local nil not or repeat return then true type until while".split()
)
_CLOSER = {"(": ")", "[": "]", "{": "}"}
_LOOKUP = {"WaitForChild", "FindFirstChild", "GetService"}
Chain = tuple[str, ...]


class LuauLimit(ValueError):
    """The source exceeded the budget of the static reader."""


@dataclass(frozen=True)
class Token:
    value: str
    row: int
    column: int
    kind: str = ""


def _long_open(source: str, start: int) -> tuple[int, str] | None:
    if source[start:start + 1] != "[":
        return None
    end = start + 1
    while source[end:end + 1] == "=":
        end += 1
        if end - start > 64:
            raise LuauLimit("long bracket delimiter")
    return (end + 1, "]" + source[start + 1:end] + "]") if source[end:end + 1] == "[" else None


def _quoted(source: str, start: int) -> tuple[int, str]:
    quote = source[start]
    at = start + 1
    value: list[str] = []
    while at < len(source) and source[at] != quote:
        if source[at] == "\\" and at + 1 < len(source):
            at += 1
            char = source[at]
            value.append({"n": "\n", "r": "\r", "t": "\t"}.get(char, char))
        else:
            value.append(source[at])
        at += 1
    return min(at + 1, len(source)), "".join(value) if at < len(source) else ""


def _long_end(source: str, opening: tuple[int, str]) -> tuple[int, str]:
    body, close = opening
    at = source.find(close, body)
    return (len(source), "") if at < 0 else (at + len(close), source[body:at].removeprefix("\n"))


def _comment_end(source: str, start: int) -> int:
    if opening := _long_open(source, start + 2):
        return _long_end(source, opening)[0]
    end = source.find("\n", start + 2)
    return len(source) if end < 0 else end


def _interpolated_end(source: str, start: int) -> int:
    # Each entry counts braces in one interpolation, or marks the string outside braces.
    contexts = [0]
    at = start + 1
    while at < len(source) and contexts:
        char = source[at]
        if contexts[-1] == 0:
            if char == "\\":
                at += 1
            elif char == "`":
                contexts.pop()
            elif char == "{":
                contexts[-1] = 1
        elif char == "{":
            contexts[-1] += 1
        elif char == "}":
            contexts[-1] -= 1
        elif char == "`":
            contexts.append(0)
        elif char in "'\"":
            at = _quoted(source, at)[0]
            continue
        elif source.startswith("--", at):
            at = _comment_end(source, at)
            continue
        elif opening := _long_open(source, at):
            at = _long_end(source, opening)[0]
            continue
        if len(contexts) > MAX_DEPTH:
            raise LuauLimit("interpolation nesting")
        at += 1
    return min(at, len(source))


def _lex_one(source: str, start: int) -> tuple[int, str, str]:
    char = source[start]
    if char.isspace():
        end = start + 1
        while end < len(source) and source[end].isspace():
            end += 1
        return end, "", ""
    if source.startswith("--", start):
        return _comment_end(source, start), "", ""
    if char in "'\"":
        end, value = _quoted(source, start)
        return end, value, "string"
    if char == "`":
        return _interpolated_end(source, start), "", "dynamic"
    if opening := _long_open(source, start):
        end, value = _long_end(source, opening)
        return end, value, "string"
    if char.isalnum() or char == "_":
        end = start + 1
        while end < len(source) and (source[end].isalnum() or source[end] == "_"):
            end += 1
        value = source[start:end]
        return end, value, "name" if not char.isdigit() and value not in _KEYWORDS else "word"
    pair = source[start:start + 2]
    if pair in {"..", "::", "==", "~=", "<=", ">=", "+=", "-=", "*=", "/=", "->", "//"}:
        return start + 2, pair, "punct"
    return start + 1, char, "punct"


def tokens(source: str) -> list[Token]:
    if len(source) > MAX_SOURCE:
        raise LuauLimit("source length")
    found: list[Token] = []
    at = row = column = 0
    while at < len(source):
        end, value, kind = _lex_one(source, at)
        if kind:
            if len(found) >= MAX_TOKENS:
                raise LuauLimit("token count")
            found.append(Token(value, row, column, kind))
        span = source[at:end]
        lines = span.count("\n")
        row += lines
        column = (0 if lines else column) + len(span.rsplit("\n", 1)[-1].encode("utf-8"))
        at = end
    found.append(Token("", row, column))
    return found


@dataclass(frozen=True)
class Site:
    name: Token
    receiver: Chain
    arg: Chain
    caller: str
    end_row: int
    access: bool = False
    second_arg: Chain = ()
    requires: bool = False


@dataclass
class Parsed:
    symbols: list[SymbolFact] = field(default_factory=list)
    declarations: list[Token] = field(default_factory=list)
    sites: list[Site] = field(default_factory=list)
    exported: Chain = ()
    lines: int = 0


@dataclass
class _Scope:
    block: str
    caller: str = ""
    definition: int | None = None
    names: dict[str, Chain] = field(default_factory=dict)


class _Reader:
    def __init__(self, stream: list[Token]) -> None:
        self.stream = stream
        self.at = 0
        self.scopes = [_Scope("file")]
        self.out = Parsed(lines=stream[-1].row + 1)

    def peek(self, ahead: int = 0) -> Token:
        return self.stream[min(self.at + ahead, len(self.stream) - 1)]

    def take(self) -> Token:
        token = self.peek()
        if token.kind:
            self.at += 1
        return token

    def has(self, value: str, ahead: int = 0) -> bool:
        token = self.peek(ahead)
        return token.kind not in {"string", "dynamic"} and token.value == value

    def lookup(self, name: str) -> Chain:
        for scope in reversed(self.scopes):
            if name in scope.names:
                return scope.names[name]
        return (name,)

    def bind(self, name: str, value: Chain, local: bool) -> None:
        scope = self.scopes[-1] if local else next(
            (item for item in reversed(self.scopes) if name in item.names), self.scopes[0],
        )
        scope.names[name] = value

    def push(self, scope: _Scope) -> None:
        if len(self.scopes) >= MAX_DEPTH:
            raise LuauLimit("block nesting")
        self.scopes.append(scope)

    def pop(self, row: int) -> None:
        if len(self.scopes) > 1:
            symbol = self.scopes.pop().definition
            if symbol is not None:
                self.out.symbols[symbol] = replace(self.out.symbols[symbol], line_end=row + 1)

    def function(self, first: Token, assigned: Token | None = None) -> None:
        caller = self.scopes[-1].caller
        name = assigned or (self.take() if self.peek().kind == "name" else None)
        parts = [name.value] if name is not None else []
        method = False
        while parts and (self.has(".") or self.has(":")) and self.peek(1).kind == "name":
            method |= self.take().value == ":"
            name = self.take()
            parts.append(name.value)
            if len(parts) > MAX_DEPTH:
                raise LuauLimit("declaration chain")
        scope = _Scope("function", caller)
        if parts and name is not None:
            scope.caller = ".".join(p for p in (caller, *parts) if p)
            scope.definition = len(self.out.symbols)
            self.out.symbols.append(SymbolFact("method" if method else "function", scope.caller, first.row + 1, first.row + 1))
            self.out.declarations.append(name)
            if len(parts) == 1:
                self.bind(parts[0], ("@function", scope.caller), local=True)
        self.push(scope)
        if method:
            scope.names["self"] = tuple(parts[:-1])
        if self.has("("):
            self.parameters(scope)

    def parameters(self, scope: _Scope) -> None:
        self.take()
        closes = [")"]
        name_next = True
        while self.peek().kind and closes:
            token = self.take()
            if token.kind == "punct" and token.value == closes[-1]:
                closes.pop()
            elif token.kind == "punct" and token.value in _CLOSER:
                closes.append(_CLOSER[token.value])
            elif len(closes) == 1 and token.kind == "punct" and token.value == ",":
                name_next = True
            elif len(closes) == 1 and name_next and token.kind == "name":
                scope.names[token.value] = ()
                name_next = False
            if len(closes) > MAX_DEPTH:
                raise LuauLimit("parameter nesting")

    def group(self, depth: int) -> tuple[Chain, Chain, int]:
        if depth >= MAX_DEPTH:
            raise LuauLimit("expression nesting")
        start = self.take()
        close = _CLOSER[start.value]
        first = self.expression(depth + 1) if not self.has(close) else ()
        if not (self.has(",") or self.has(close)):
            first = ()
        second: Chain = ()
        if self.has(","):
            self.take()
            second = self.expression(depth + 1)
            if not (self.has(",") or self.has(close)):
                second = ()
        base = len(self.scopes)
        while self.peek().kind and (not self.has(close) or len(self.scopes) > base):
            self.step(depth + 1)
        return first, second, self.take().row

    def expression(self, depth: int) -> Chain:
        token = self.peek()
        if token.kind == "string":
            return ("@string", self.take().value)
        if self.has("(") or self.has("{"):
            return self.group(depth)[0] if self.has("(") else self._table(depth)
        if token.kind != "name":
            return ()
        name = self.take()
        chain = self.lookup(name.value)
        receiver: Chain = ()
        length = 0
        while True:
            if (self.has(".") or self.has(":")) and self.peek(1).kind == "name":
                self.take()
                name = self.take()
                receiver, chain = chain, (*chain, name.value) if chain else ()
            elif self.has("[") and self.peek(1).kind == "string" and self.has("]", 2):
                self.take()
                name = self.take()
                self.take()
                receiver, chain = chain, (*chain, name.value) if chain else ()
            elif self.has("(") or self.has("{") or self.peek().kind == "string":
                chain = self.call(name, receiver, depth)
                receiver = chain
            else:
                if receiver:
                    self.out.sites.append(Site(name, receiver, (), self.scopes[-1].caller, name.row, access=True))
                return chain
            length += 1
            if length > MAX_DEPTH or len(chain) > MAX_DEPTH:
                raise LuauLimit("expression chain")

    def _table(self, depth: int) -> Chain:
        self.group(depth)
        return ()

    def call(self, name: Token, receiver: Chain, depth: int) -> Chain:
        caller = self.scopes[-1].caller
        arg: Chain
        second: Chain = ()
        if self.peek().kind == "string":
            string = self.take()
            arg, end = ("@string", string.value), string.row
        else:
            start = self.peek()
            arg, second, end = self.group(depth)
            if start.value == "{":
                arg = ()
        requires = not receiver and name.value == "require" and self.lookup("require") == ("require",)
        self.out.sites.append(Site(name, receiver, arg, caller, end, second_arg=second, requires=requires))
        if requires:
            return ("@require", *arg) if arg else ()
        if len(arg) == 2 and arg[0] == "@string":
            if receiver and name.value in _LOOKUP:
                return (*receiver, arg[1])
            if receiver and receiver[-1] == "NetCore" and name.value in {"event", "func"}:
                return ("@" + name.value, arg[1])
        return ()

    def assignment(self, local: bool, depth: int) -> None:
        name = self.take()
        if self.has("="):
            self.take()
            if self.has("function"):
                self.function(self.take(), name)
                return
            table = self.has("{")
            value = self.expression(depth)
            if table:
                value = (name.value,)
            self.bind(name.value, value, local)
        elif local:
            self.bind(name.value, (), local=True)

    def step(self, depth: int = 0) -> None:
        token = self.peek()
        caller = self.scopes[-1].caller
        if self.has("function"):
            self.function(self.take())
        elif self.has("end") or self.has("until"):
            self.pop(self.take().row)
        elif self.has("local"):
            self.take()
            if self.peek().kind == "name":
                self.assignment(True, depth)
        elif self.has("if") or self.has("repeat") or self.has("for") or self.has("while") or self.has("do"):
            block = self.take().value
            if block == "do" and self.scopes[-1].block in {"for", "while"}:
                self.scopes[-1].block = "do"
            else:
                self.push(_Scope(block, caller))
        elif self.has("return") and len(self.scopes) == 1:
            self.take()
            self.out.exported = self.expression(depth)
        elif token.kind == "name" and self.has("=", 1):
            self.assignment(False, depth)
        else:
            before = self.at
            self.expression(depth)
            if self.at == before:
                self.take()


def parse_luau(source: str) -> Parsed:
    reader = _Reader(tokens(source.replace("\r\n", "\n").replace("\r", "\n") if len(source) <= MAX_SOURCE else source))
    while reader.peek().kind:
        reader.step()
    while len(reader.scopes) > 1:
        reader.pop(reader.peek().row)
    return reader.out


def module_name(path: str) -> str:
    name = PurePosixPath(path).stem.removesuffix(".server").removesuffix(".client")
    return PurePosixPath(path).parent.name if name == "init" else name
