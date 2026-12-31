"""Bounded source positions and static calls for Lua and Luau."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from gungye_wiki.domain.code_facts import SymbolFact

LUAU_ENDINGS = (".lua", ".luau")
MAX_SOURCE = 1_000_000
MAX_TOKENS = 120_000
MAX_DEPTH = 48
_KEYWORDS = frozenset(
    "and break continue do else elseif end export false for function if in local nil not or repeat return then true type until while".split()
)
_CLOSER = {"(": ")", "[": "]", "{": "}"}
_LOOKUP = {"WaitForChild", "FindFirstChild"}
_GLOBALS = {"game": ("@game",), "script": ("@script",), "Instance": ("@instance",)}
_BINARY = frozenset("and or + - * / // % ^ .. == ~= < > <= >=".split())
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
    assigned: bool = False
    signal: Token | None = None


@dataclass
class Parsed:
    symbols: list[SymbolFact] = field(default_factory=list)
    declarations: list[Token] = field(default_factory=list)
    sites: list[Site] = field(default_factory=list)
    export_value: Chain = ()
    members: dict[Chain, Chain] = field(default_factory=dict)
    returns: dict[str, list[Chain]] = field(default_factory=dict)
    lines: int = 0

    @property
    def exported(self) -> Chain:
        return named_chain(self.export_value)


def required_module(chain: Chain) -> tuple[Chain, Chain]:
    if not chain or chain[0] != "@require":
        return (), ()
    end = 2 + int(chain[1])
    return chain[2:end], chain[end:]


def named_chain(chain: Chain) -> Chain:
    if chain and chain[0] == "@table":
        return (chain[1], *chain[3:])
    return chain


@dataclass
class _Scope:
    block: str
    caller: str = ""
    definition: int | None = None
    names: dict[str, Chain] = field(default_factory=dict)
    loop_names: list[str] = field(default_factory=list)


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
        return _GLOBALS.get(name, (name,))

    def bind(self, name: str, value: Chain, local: bool) -> None:
        scope = self.scopes[-1] if local else next(
            (item for item in reversed(self.scopes) if name in item.names), self.scopes[0],
        )
        if scope is not self.scopes[-1] and scope.names.get(name) != value:
            scope.names[name] = ()
            scope = self.scopes[-1]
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
            scope.names["self"] = (*self.lookup(parts[0]), *parts[1:-1])
        if self.has("("):
            self.parameters(scope)

    def parameters(self, scope: _Scope) -> None:
        self.take()
        closes = [")"]
        name_next = True
        index = 0
        while self.peek().kind and closes:
            token = self.take()
            if token.kind == "punct" and token.value == closes[-1]:
                closes.pop()
            elif token.kind == "punct" and token.value in _CLOSER:
                closes.append(_CLOSER[token.value])
            elif len(closes) == 1 and token.kind == "punct" and token.value == ",":
                name_next = True
                index += 1
            elif len(closes) == 1 and name_next and token.kind == "name":
                scope.names[token.value] = (
                    ("@parameter", scope.caller, token.value) if index == 0 and scope.definition is not None else ()
                )
                name_next = False
            if len(closes) > MAX_DEPTH:
                raise LuauLimit("parameter nesting")

    def group(self, depth: int) -> tuple[Chain, Chain, int]:
        if depth >= MAX_DEPTH:
            raise LuauLimit("expression nesting")
        start = self.take()
        close = _CLOSER[start.value]
        first: Chain = ()
        second: Chain = ()
        index = 0
        while self.peek().kind and not self.has(close):
            before = self.at
            value = self.expression(depth + 1)
            complete = self.has(",") or self.has(close)
            if index == 0:
                first = value if complete else ()
            elif index == 1:
                second = value if complete else ()
            if self.has(","):
                self.take()
            elif self.at == before:
                self.take()
            elif not complete:
                continue
            index += 1
        return first, second, self.take().row

    def expression(self, depth: int, statement: bool = False) -> Chain:
        if depth >= MAX_DEPTH:
            raise LuauLimit("expression nesting")
        value = self._typed_atom(depth, statement)
        while self.peek().kind in {"word", "punct"} and self.peek().value in _BINARY:
            self.take()
            self._typed_atom(depth, False)
            value = ()
        return value

    def _typed_atom(self, depth: int, statement: bool) -> Chain:
        value = self.atom(depth, statement)
        while self.has("::"):
            self.take()
            if not self._type_expr(depth + 1):
                break
        return value

    def _type_expr(self, depth: int, *, inside_generic: bool = False) -> bool:
        if depth >= MAX_DEPTH:
            raise LuauLimit("type nesting")
        if self.has("|") or self.has("&"):
            self.take()
        if not self._simple_type(depth, inside_generic=inside_generic):
            return False
        while self.has("|") or self.has("&"):
            self.take()
            if not self._simple_type(depth + 1, inside_generic=inside_generic):
                return False
        return True

    def _simple_type(self, depth: int, *, inside_generic: bool = False) -> bool:
        if depth >= MAX_DEPTH:
            raise LuauLimit("type nesting")
        token = self.peek()
        if self.has("..") and self.has(".", 1):
            self.take()
            self.take()
            return self._simple_type(depth + 1, inside_generic=inside_generic)
        if token.kind == "name" and token.value == "typeof" and self.has("(", 1):
            self.take()
            self.group(depth + 1)
        elif token.kind == "name":
            self.take()
            while self.has(".") and self.peek(1).kind == "name":
                self.take()
                self.take()
            if self.has("<"):
                if inside_generic:
                    if not self._type_args(depth + 1):
                        return False
                else:
                    saved = self.at
                    if not self._type_args(depth + 1):
                        self.at = saved
            if self.has("..") and self.has(".", 1):
                self.take()
                self.take()
        elif token.kind == "string" or token.value in {"nil", "true", "false"}:
            self.take()
        elif self.has("<"):
            saved = self.at
            ok = self._generic_params(depth + 1) and self.has("(") and self._balanced_type_group(depth + 1) and self.has("->")
            if not ok:
                if not inside_generic:
                    self.at = saved
                return False
            self.take()
            return self._type_expr(depth + 1, inside_generic=inside_generic)
        elif self.has("{") or self.has("("):
            if not self._balanced_type_group(depth + 1):
                return False
        else:
            return False
        while self.has("?"):
            self.take()
        if self.has("->"):
            self.take()
            return self._type_expr(depth + 1, inside_generic=inside_generic)
        return True

    def _generic_params(self, depth: int) -> bool:
        if depth >= MAX_DEPTH:
            raise LuauLimit("type nesting")
        if not self.has("<"):
            return False
        self.take()
        if self.peek().kind != "name" and not (self.has("..") and self.has(".", 1)):
            return False
        while True:
            if self.peek().kind == "name":
                self.take()
                if self.has("..") and self.has(".", 1):
                    self.take()
                    self.take()
            elif self.has("..") and self.has(".", 1) and self.peek(2).kind == "name":
                self.take()
                self.take()
                self.take()
            else:
                return False
            if self.has("="):
                self.take()
                if not self._type_expr(depth + 1, inside_generic=True):
                    return False
            if self.has(","):
                self.take()
                continue
            if self.has(">"):
                self.take()
                return True
            return False

    def _type_args(self, depth: int) -> bool:
        if depth >= MAX_DEPTH:
            raise LuauLimit("type nesting")
        if not self.has("<"):
            return False
        self.take()
        if self.has(">"):
            self.take()
            return True
        while True:
            if not self._type_expr(depth + 1, inside_generic=True):
                return False
            if self.has(","):
                self.take()
                continue
            if self.has(">"):
                self.take()
                return True
            return False

    def _type_alias(self, depth: int) -> None:
        if self.has("export"):
            self.take()
        self.take()
        self.take()
        if self.has("<"):
            saved = self.at
            if not self._generic_params(depth + 1):
                self.at = saved
        if self.has("="):
            self.take()
            self._type_expr(depth + 1)

    def _balanced_type_group(self, depth: int) -> bool:
        if depth >= MAX_DEPTH:
            raise LuauLimit("type nesting")
        opener = self.peek().value
        if opener not in _CLOSER:
            return False
        closes = [_CLOSER[self.take().value]]
        while self.peek().kind and closes:
            token = self.take()
            if token.kind == "punct" and token.value == closes[-1]:
                closes.pop()
            elif token.kind == "punct" and token.value in _CLOSER:
                closes.append(_CLOSER[token.value])
                if len(closes) > MAX_DEPTH:
                    raise LuauLimit("type nesting")
        return not closes

    def conditional(self, depth: int) -> Chain:
        self.take()
        branches = []
        while True:
            self.expression(depth + 1)
            if not self.has("then"):
                return ()
            self.take()
            branches.append(self.expression(depth + 1))
            if not self.has("elseif"):
                break
            self.take()
        if not self.has("else"):
            return ()
        self.take()
        fallback = self.expression(depth + 1)
        return fallback if all(branch == fallback for branch in branches) else ()

    def function_value(self, depth: int, assigned: Token | None = None) -> Chain:
        base = len(self.scopes)
        self.function(self.take(), assigned)
        while self.peek().kind and len(self.scopes) > base:
            self.step(depth + 1)
        return ()

    def atom(self, depth: int, statement: bool) -> Chain:
        token = self.peek()
        if self.has("if"):
            return self.conditional(depth)
        if self.has("function"):
            return self.function_value(depth)
        if self.has("not") or self.has("-") or self.has("#"):
            self.take()
            if depth + 1 >= MAX_DEPTH:
                raise LuauLimit("expression nesting")
            self.atom(depth + 1, False)
            return ()
        if token.kind == "string":
            return ("@string", self.take().value)
        if self.has("{"):
            return self._table(depth)
        if self.has("("):
            return self.postfix(token, self.group(depth)[0], depth, statement)
        if token.kind == "name":
            return self.postfix(self.take(), self.lookup(token.value), depth, statement)
        if token.kind == "dynamic" or token.value in {"nil", "true", "false"} or token.value[:1].isdigit():
            self.take()
        return ()

    def postfix(self, name: Token, chain: Chain, depth: int, statement: bool) -> Chain:
        receiver: Chain = ()
        signal: Token | None = None
        length = 0
        while True:
            if (self.has(".") or self.has(":")) and self.peek(1).kind == "name":
                self.take()
                signal = name if name.value in {"OnServerEvent", "OnClientEvent"} else None
                name = self.take()
                receiver, chain = chain, (*chain, name.value) if chain else ()
            elif self.has("[") and self.peek(1).kind == "string" and self.has("]", 2):
                self.take()
                name = self.take()
                self.take()
                receiver, chain = chain, (*chain, name.value) if chain else ()
            elif self.has("["):
                self.group(depth)
                receiver = chain = ()
            elif self.has("(") or self.has("{") or self.peek().kind == "string":
                chain = self.call(name, receiver, depth, signal, bare=length == 0)
                receiver = ()
                signal = None
            else:
                assigned = statement and self.has("=")
                if receiver:
                    self.out.sites.append(Site(name, receiver, (), self.scopes[-1].caller, name.row,
                                               access=True, assigned=assigned))
                if assigned:
                    self.take()
                    value = self.expression(depth)
                    if chain:
                        self.member(chain, value)
                return chain
            length += 1
            if length > MAX_DEPTH or len(chain) > MAX_DEPTH:
                raise LuauLimit("expression chain")

    def member(self, chain: Chain, value: Chain) -> None:
        previous = self.out.members.get(chain, value)
        self.out.members[chain] = value if previous == value else ()

    def _table(self, depth: int, name: str = "") -> Chain:
        start = self.take()
        table = ("@table", name, f"{start.row}:{start.column}")
        while self.peek().kind and not self.has("}"):
            before = self.at
            if self.peek().kind == "name" and self.has("=", 1):
                key = self.take().value
                self.take()
                self.member((*table, key), self.expression(depth + 1))
            elif self.has("[") and self.peek(1).kind == "string" and self.has("]", 2) and self.has("=", 3):
                self.take()
                key = self.take().value
                self.take()
                self.take()
                self.member((*table, key), self.expression(depth + 1))
            else:
                self.expression(depth + 1)
            if self.at == before:
                self.take()
        self.take()
        return table

    def call(self, name: Token, receiver: Chain, depth: int, signal: Token | None, *, bare: bool) -> Chain:
        caller = self.scopes[-1].caller
        arg: Chain
        second: Chain = ()
        if self.peek().kind == "string":
            string = self.take()
            arg, end = ("@string", string.value), string.row
        elif self.has("{"):
            end = self.peek().row
            self._table(depth)
            arg = ()
        else:
            arg, second, end = self.group(depth)
        requires = bare and name.value == "require" and self.lookup("require") == ("require",)
        self.out.sites.append(Site(name, receiver, arg, caller, end, second_arg=second, requires=requires, signal=signal))
        if requires:
            return ("@require", str(len(arg)), *arg) if arg else ()
        if receiver and name.value in _LOOKUP and arg and arg[0] == "@parameter":
            return (*receiver, "@parameter:" + arg[1])
        if receiver and name.value in {"GetDataStore", "GetOrderedDataStore"} and arg:
            if arg[0] == "@parameter":
                return ("@store", "@parameter:" + arg[1], *receiver)
            if arg[0] == "@string" and len(arg) == 2:
                return ("@store", arg[1], *receiver)
        if len(arg) == 2 and arg[0] == "@string":
            if receiver and (name.value in _LOOKUP or (receiver == ("@game",) and name.value == "GetService")):
                return (*receiver, "@child:" + arg[1])
            if receiver == ("@instance",) and name.value == "new" and arg[1] in {"RemoteEvent", "RemoteFunction"}:
                remote = ("@new", arg[1], f"{name.row}:{name.column}")
                if second:
                    self.member((*remote, "Parent"), second)
                return remote
            if receiver and receiver[0] == "@require" and name.value in {"event", "func", "newStore"}:
                return ("@factory", name.value, arg[1], *receiver)
        return ()

    def assignment(self, local: bool, depth: int) -> None:
        names = [self.take()]
        while True:
            if local and self.has(":"):
                self.take()
                self.annotation()
            if not self.has(",") or self.peek(1).kind != "name":
                break
            self.take()
            names.append(self.take())
        values: list[Chain] = []
        if self.has("="):
            self.take()
            for index, name in enumerate(names):
                if self.has("function"):
                    self.function_value(depth, name)
                    values.append(self.lookup(name.value))
                else:
                    values.append(self._table(depth, name.value) if self.has("{") else self.expression(depth))
                if not self.has(","):
                    break
                self.take()
                if index == len(names) - 1:
                    self.expression(depth)
                    while self.has(","):
                        self.take()
                        self.expression(depth)
        for index, name in enumerate(names):
            self.bind(name.value, values[index] if index < len(values) else (), local)

    def annotation(self) -> None:
        closes: list[str] = []
        row = self.peek().row
        while self.peek().kind:
            token = self.peek()
            if not closes and (token.row != row or token.value in {"=", ",", ";", "end"}):
                break
            self.take()
            if token.kind == "punct" and token.value in _CLOSER:
                closes.append(_CLOSER[token.value])
            elif closes and token.value == closes[-1]:
                closes.pop()
            if len(closes) > MAX_DEPTH:
                raise LuauLimit("type nesting")

    def block(self, caller: str, depth: int) -> None:
        block = self.take().value
        current = self.scopes[-1]
        if block == "do" and current.block in {"for", "while"}:
            current.block = "do"
            current.names.update(dict.fromkeys(current.loop_names, ()))
            return
        scope = _Scope(block, caller)
        if block == "for" and self.peek().kind == "name":
            scope.loop_names.append(self.take().value)
            while self.has(",") and self.peek(1).kind == "name":
                self.take()
                scope.loop_names.append(self.take().value)
        self.push(scope)
        if block in {"if", "while"}:
            self.expression(depth)

    def step(self, depth: int = 0) -> None:
        token = self.peek()
        caller = self.scopes[-1].caller
        if self.has("function"):
            self.function(self.take())
        elif self.has("end") or self.has("until"):
            self.pop(self.take().row)
        elif (self.has("type") and self.peek(1).kind == "name") or (
            self.has("export") and self.has("type", 1) and self.peek(2).kind == "name"
        ):
            self._type_alias(depth)
        elif self.has("local"):
            self.take()
            if self.peek().kind == "name":
                self.assignment(True, depth)
        elif self.has("if") or self.has("repeat") or self.has("for") or self.has("while") or self.has("do"):
            self.block(caller, depth)
        elif (self.has("else") or self.has("elseif")) and self.scopes[-1].block == "if":
            branch = self.take().value
            self.scopes[-1].names.clear()
            if branch == "elseif":
                self.expression(depth)
        elif self.has("return"):
            self.take()
            value = self.expression(depth)
            if len(self.scopes) == 1:
                self.out.export_value = value
            elif scope := next((item for item in reversed(self.scopes) if item.block == "function"), None):
                if scope.definition is not None:
                    self.out.returns.setdefault(scope.caller, []).append(value)
            while self.has(","):
                self.take()
                self.expression(depth)
        elif token.kind == "name" and (self.has("=", 1) or self.has(",", 1)):
            self.assignment(False, depth)
        else:
            before = self.at
            self.expression(depth, statement=True)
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
