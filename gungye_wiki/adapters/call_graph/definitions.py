"""Where the functions and classes of one file start, read by the parsers that the map reads with."""

from __future__ import annotations

from gungye_wiki.adapters.call_graph.csharp_calls import csharp_symbols
from gungye_wiki.adapters.call_graph.luau_calls import LUAU_ENDINGS, LuauLimit, parse_luau
from gungye_wiki.adapters.call_graph.sites import Definition, parse_code
from gungye_wiki.adapters.route_map.syntax import MissingParsers, ParseFailed
from gungye_wiki.adapters.route_map.ts_calls import script_of
from gungye_wiki.domain.chunking import Defined
from gungye_wiki.domain.qualified_name import around

_GRAMMARS = {
    "py": "", "java": "java", "php": "php", "ts": "typescript", "mts": "typescript", "cts": "typescript",
    "tsx": "tsx", "jsx": "tsx", "js": "tsx", "mjs": "tsx", "cjs": "tsx", "vue": "tsx",
}
# Each answer reads these files again, so one that takes long is not read: a hint less costs little, an answer that hangs much.
_MOST_LETTERS, _MOST_BRACES, _MOST_SCRIPTS = 200_000, 100, 20


def _why_takes_long(path: str, text: str, *, limit: bool = True) -> str:
    if limit and len(text) > _MOST_LETTERS:
        return "too_large"
    if limit and path.lower().endswith(".vue") and text.lower().count("<script") > _MOST_SCRIPTS:
        return "too_many_scripts"
    depth = 0
    for brace in filter("{}".__contains__, text):
        depth = depth + 1 if brace == "{" else max(0, depth - 1)
        if depth > _MOST_BRACES:
            return "too_deep"
    return ""


def _suffix(path: str) -> str:
    return path.rpartition(".")[2].lower()


def has_definitions(path: str) -> bool:
    return path.lower().endswith((*LUAU_ENDINGS, ".cs")) or (_suffix(path) in _GRAMMARS and not path.endswith(".blade.php"))


def definitions_with_reason(
    path: str, text: str, *, limit: bool = True
) -> tuple[dict[tuple[str, str], tuple[int, ...]] | None, str]:
    """((function | class, name) -> first lines, reason). Reason is "" when the file was read;
    otherwise one of "too_large", "too_many_scripts", "too_deep", "missing_parser"."""
    if path.lower().endswith(LUAU_ENDINGS):
        if limit and len(text) > _MOST_LETTERS:
            return None, "too_large"
        try:
            symbols = parse_luau(text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")).symbols
        except (LuauLimit, RecursionError, MemoryError):
            return None, "too_deep"
        luau_starts: dict[tuple[str, str], set[int]] = {}
        for symbol in symbols:
            luau_starts.setdefault(("function", symbol.qualname), set()).add(symbol.line)
        return {key: tuple(sorted(lines)) for key, lines in luau_starts.items()}, ""
    if why := _why_takes_long(path, text, limit=limit):
        return None, why
    if _suffix(path) == "cs":
        try:
            csharp = csharp_symbols(path, text)
        except MissingParsers:
            return None, "missing_parser"
        except (MemoryError, RecursionError):
            return None, "too_deep"
        except ParseFailed:
            return {}, ""
        csharp_starts: dict[tuple[str, str], list[int]] = {}
        for symbol in csharp:
            csharp_starts.setdefault((symbol.kind, symbol.qualname), []).append(symbol.line)
        return {key: tuple(sorted(set(lines))) for key, lines in csharp_starts.items()}, ""
    grammar = _GRAMMARS[_suffix(path)]
    if path.lower().endswith(".vue"):
        text, grammar = script_of(text)
    try:
        code = parse_code(path, text, grammar)
    except MissingParsers:
        return None, "missing_parser"
    except (MemoryError, RecursionError):
        return None, "too_deep"
    except (ParseFailed, SyntaxError, ValueError) as error:
        if isinstance(error.__cause__, RecursionError):
            return None, "too_deep"
        return {}, ""

    def key(item: Definition) -> tuple[str, str]:
        return item.symbol.kind, item.symbol.qualname

    # In TypeScript the lines without a body say how the one with a body may be called: they are no definitions of their own.
    # In Java a method without a body stands beside others as a method with other parameters.
    whole = {key(item) for item in code.definitions if not item.abstract} if grammar in ("typescript", "tsx") else set()
    starts: dict[tuple[str, str], set[int]] = {}
    for item in code.definitions:
        if item.abstract and key(item) in whole:
            continue
        starts.setdefault(key(item), set()).add(item.symbol.line)
    return {name: tuple(sorted(lines)) for name, lines in starts.items()}, ""


def definitions_in(path: str, text: str, *, limit: bool = True) -> dict[tuple[str, str], tuple[int, ...]] | None:
    """(function | class, name) -> first line of each definition; None when nobody looked: no parser, or a file too large or too deeply nested."""
    return definitions_with_reason(path, text, limit=limit)[0]


def defined_in(path: str, text: str) -> tuple[Defined, ...] | None:
    """Every definition of the file in the order of its lines. None: no parser reads this language, or the file has an error.

    Raises MissingParsers, which says what to install. Python needs nothing.
    """
    if not has_definitions(path):
        return None
    # The parsers count lines by the line feed alone, and a mark of the byte order is no code.
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", " ")
    if path.lower().endswith(LUAU_ENDINGS):
        try:
            symbols = sorted(parse_luau(text).symbols, key=lambda item: (item.line, -item.line_end))
            spans: list[int] = []
            pieces = []
            for symbol in symbols:
                while spans and symbol.line > spans[-1]:
                    spans.pop()
                pieces.append(Defined(symbol.qualname, symbol.line, symbol.line_end, not spans, symbol.line))
                spans.append(symbol.line_end)
            return tuple(pieces)
        except (LuauLimit, RecursionError, MemoryError):
            return None
    if _suffix(path) == "cs":
        try:
            return tuple(Defined(s.qualname, s.line, s.line_end, True, s.line)
                         for s in sorted(csharp_symbols(path, text), key=lambda s: (s.line, -s.line_end)))
        except (ParseFailed, MemoryError, RecursionError):
            return None
    grammar = _GRAMMARS[_suffix(path)]
    if _suffix(path) == "vue":
        text, grammar = script_of(text)
    try:
        code = parse_code("a.py" if not grammar else path, text, grammar)
    except (ParseFailed, SyntaxError, ValueError, MemoryError, RecursionError):
        return None
    holders = {""}  # what is no function: a definition inside one has no piece of its own
    found: list[Defined] = []
    for item in sorted(code.definitions, key=lambda d: (d.row, d.column)):
        name, is_class = item.symbol.qualname, item.symbol.kind == "class"
        # A class of Python is one piece with its methods.
        piece = around(name) in holders and not item.in_object and not (grammar == "" and around(name))
        if piece and is_class:
            holders.add(name)
        found.append(Defined(name, item.top, item.symbol.line_end, piece, item.row + 1))
    return tuple(found)
