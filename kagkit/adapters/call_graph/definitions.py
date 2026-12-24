"""Where the functions and classes of one file start, read by the parsers that the map reads with."""

from __future__ import annotations

import re

from kagkit.adapters.call_graph.sites import Definition, parse_code
from kagkit.adapters.route_map.syntax import MissingParsers, ParseFailed
from kagkit.adapters.route_map.ts_calls import script_of

_GRAMMARS = {
    "py": "", "java": "java", "php": "php", "ts": "typescript", "mts": "typescript", "cts": "typescript",
    "tsx": "tsx", "jsx": "tsx", "js": "tsx", "mjs": "tsx", "cjs": "tsx", "vue": "tsx",
}
# Each answer reads these files again, so one that takes long is not read: a hint less costs little, an answer that hangs much.
_MOST_LETTERS, _MOST_BRACES, _MOST_SCRIPTS = 200_000, 100, 20
_SCRIPT_TAG = re.compile("<script", re.IGNORECASE)


def _takes_long(path: str, text: str) -> bool:
    if len(text) > _MOST_LETTERS:
        return True
    if path.lower().endswith(".vue") and len(_SCRIPT_TAG.findall(text)) > _MOST_SCRIPTS:
        return True
    depth = 0
    for brace in re.findall("[{}]", text):
        depth = depth + 1 if brace == "{" else max(0, depth - 1)
        if depth > _MOST_BRACES:
            return True
    return False


def _suffix(path: str) -> str:
    return path.rpartition(".")[2].lower()


def has_definitions(path: str) -> bool:
    return _suffix(path) in _GRAMMARS and not path.endswith(".blade.php")


def definitions_in(path: str, text: str) -> dict[tuple[str, str], tuple[int, ...]] | None:
    """(function | class, name) -> first line of each definition; None when nobody looked: no parser, or a file too large or too deeply nested."""
    grammar = _GRAMMARS[_suffix(path)]
    if _takes_long(path, text):
        return None
    if path.lower().endswith(".vue"):
        text, grammar = script_of(text)
    try:
        code = parse_code(path, text, grammar)
    except (MissingParsers, MemoryError, RecursionError):
        return None
    except (ParseFailed, SyntaxError, ValueError) as error:
        return None if isinstance(error.__cause__, RecursionError) else {}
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
    return {name: tuple(sorted(lines)) for name, lines in starts.items()}
