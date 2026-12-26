"""Where the functions and classes of one file start, read by the parsers that the map reads with."""

from __future__ import annotations

from kagkit.adapters.call_graph.sites import Definition, parse_code
from kagkit.adapters.route_map.syntax import MissingParsers, ParseFailed
from kagkit.adapters.route_map.ts_calls import script_of
from kagkit.domain.chunking import Defined
from kagkit.domain.qualified_name import around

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
    return _suffix(path) in _GRAMMARS and not path.endswith(".blade.php")


def definitions_with_reason(
    path: str, text: str, *, limit: bool = True
) -> tuple[dict[tuple[str, str], tuple[int, ...]] | None, str]:
    """((function | class, name) -> first lines, reason). Reason is "" when the file was read;
    otherwise one of "too_large", "too_many_scripts", "too_deep", "missing_parser"."""
    grammar = _GRAMMARS[_suffix(path)]
    if why := _why_takes_long(path, text, limit=limit):
        return None, why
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
    grammar = _GRAMMARS[_suffix(path)]
    # The parsers count lines by the line feed alone, and a mark of the byte order is no code.
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", " ")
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
