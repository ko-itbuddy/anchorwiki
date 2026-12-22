"""A file without its comments, and without what its strings say; every line stays where it is.

The parser of the language decides. Where there is none, or the file has an error, only a line that
is plainly a comment is blanked.
"""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterator

from kagkit.adapters.route_map.syntax import MissingParsers, Node, ParseFailed, parse, walk
from kagkit.adapters.route_map.ts_calls import script_of

_GRAMMARS = {
    ".java": "java", ".php": "php", ".ts": "typescript", ".mts": "typescript", ".cts": "typescript",
    ".tsx": "tsx", ".jsx": "tsx", ".js": "tsx", ".mjs": "tsx", ".cjs": "tsx",
}
_COMMENTS = frozenset({"comment", "line_comment", "block_comment", "html_comment"})
_STRINGS = frozenset({
    "string", "template_string", "string_literal", "character_literal", "text_block", "encapsed_string", "heredoc",
    "heredoc_body", "nowdoc",
    "regex", "jsx_text",
})
_PIECES = re.compile(r"string_|escape_sequence|heredoc_(?:start|end)|nowdoc_|regex_|multiline_string")  # of a string, not code in it
_PLAINLY = re.compile(r"\s*(?:#|//|/\*|\*|--|<!--|;)")
_IMPORTS = frozenset({"import_statement", "export_statement", "import_require_clause"})
Range = tuple[int, int]


def without_comments(path: str, text: str, *, strings: bool = False) -> str:
    """`text` with its comments blanked, and the contents of its strings too unless `strings` keeps them.

    The path of an import stays: it says which file a name comes from.
    """
    suffix = "." + path.rpartition(".")[2].lower()
    try:
        if suffix == ".py":
            return _blank(text, _python(text, strings))
        if suffix == ".vue":
            script, grammar = script_of(text)
            return _plainly(_blank(text, _parsed(parse(grammar, script), strings)))
        if suffix in _GRAMMARS and not path.endswith(".blade.php"):
            return _blank(text, _parsed(parse(_GRAMMARS[suffix], text), strings))
    except (MissingParsers, ParseFailed, SyntaxError, tokenize.TokenError):
        pass
    return _plainly(text)


def _plainly(text: str) -> str:
    return "\n".join("" if _PLAINLY.match(line) else line for line in text.split("\n"))


def _blank(text: str, ranges: list[Range]) -> str:
    """Ranges are bytes of the UTF-8 text."""
    raw = bytearray(text.encode("utf-8"))
    for start, end in ranges:
        raw[start:end] = bytes(b if b in b"\r\n" else 32 for b in raw[start:end])
    return raw.decode("utf-8")


def _parsed(root: Node, strings: bool) -> list[Range]:
    found: list[Range] = []
    for node in walk(root):
        if node.type in _COMMENTS:
            found.append((node.start_byte, node.end_byte))
        elif node.type in _STRINGS and not strings and not _names_a_file(node):
            found.extend(_said(node))
    return found


def _said(node: Node) -> Iterator[Range]:
    """The string without the code that stands in it: `${user.name}`."""
    at = node.start_byte
    for part in node.named_children:
        if not _PIECES.match(part.type):
            yield at, part.start_byte
            at = part.end_byte
    yield at, node.end_byte


def _names_a_file(node: Node) -> bool:
    """`from './mail'`, `require('./mail')`, `import('./mail')`"""
    above = node.parent
    if above is None or above.type in _IMPORTS:
        return above is not None
    call = above.parent if above.type == "arguments" else None
    if call is None or call.type != "call_expression":
        return False
    return call.child_by_field_name("function").text in (b"require", b"import")


def _python(text: str, strings: bool) -> list[Range]:
    """Comments, and strings with the parts of an f-string that are no code."""
    starts = [0]
    for line in text.split("\n"):
        starts.append(starts[-1] + len(line.encode("utf-8")) + 1)
    lines = text.split("\n")

    def at(place: tuple[int, int]) -> int:
        row, column = place
        return starts[row - 1] + (len(lines[row - 1][:column].encode("utf-8")) if row <= len(lines) else 0)

    said = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
    found = []
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT or token.type in said and not strings:
            found.append((at(token.start), at(token.end)))
    return found
