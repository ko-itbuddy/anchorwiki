"""Where the functions and classes of one file start, read by the parsers that the map reads with."""

from __future__ import annotations

from kagkit.adapters.call_graph.sites import parse_code
from kagkit.adapters.route_map.syntax import MissingParsers, ParseFailed
from kagkit.adapters.route_map.ts_calls import script_of

_GRAMMARS = {
    "py": "", "java": "java", "php": "php", "ts": "typescript", "mts": "typescript", "cts": "typescript",
    "tsx": "tsx", "jsx": "tsx", "js": "tsx", "mjs": "tsx", "cjs": "tsx", "vue": "tsx",
}


def _suffix(path: str) -> str:
    return path.rpartition(".")[2].lower()


def has_definitions(path: str) -> bool:
    return _suffix(path) in _GRAMMARS and not path.endswith(".blade.php")


def definitions_in(path: str, text: str) -> dict[tuple[str, str], tuple[int, ...]] | None:
    """(function | class, name) -> first line of each definition; None when the parser is not installed."""
    grammar = _GRAMMARS[_suffix(path)]
    if path.lower().endswith(".vue"):
        text, grammar = script_of(text)
    try:
        code = parse_code(path, text, grammar)
    except MissingParsers:
        return None
    except (ParseFailed, SyntaxError, ValueError, RecursionError):
        return {}
    starts: dict[tuple[str, str], set[int]] = {}
    for item in code.definitions:
        starts.setdefault((item.symbol.kind, item.symbol.qualname), set()).add(item.symbol.line)
    return {key: tuple(sorted(lines)) for key, lines in starts.items()}
