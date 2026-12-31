"""A file without its comments, and without what its strings say; every line stays where it is.

The parser of the language decides. Where there is none, or the file has an error, only a line that
is plainly a comment is blanked.
"""

from __future__ import annotations

import ast
import io
import tokenize
from bisect import bisect_left
from collections.abc import Iterator
from itertools import accumulate

from gungye_wiki.adapters.route_map.syntax import MissingParsers, Node, ParseFailed, parse, parse_loosely, text as written, walk
from gungye_wiki.adapters.route_map.ts_calls import script_of
from gungye_wiki.domain.signs import is_word, leading_word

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
_PIECES = ("string_", "escape_sequence", "heredoc_start", "heredoc_end", "nowdoc_", "regex_", "multiline_string")  # of a string, not code in it
_IMPORTS = frozenset({
    "import_statement", "export_statement", "import_require_clause",
    "include_expression", "include_once_expression", "require_expression", "require_once_expression",
})
_AROUND = frozenset({"parenthesized_expression", "binary_expression"})  # `require (__DIR__ . '/mail.php')`
Range = tuple[int, int]


def without_comments(path: str, text: str, *, strings: bool = False, imports: bool = True) -> str:
    """`text` with its comments blanked, and the contents of its strings too unless `strings` keeps them.

    The path of an import stays unless imports is False.
    """
    suffix = "." + path.rpartition(".")[2].lower()
    try:
        if suffix == ".py":
            return _blank(text, _python(text, strings) + ([] if imports else _python_imports(text)))
        if suffix == ".vue":
            script, grammar = script_of(text)
            return _markup(_blank(text, _moved(_parsed(parse(grammar, script), strings, imports), script, text)), script, strings)
        if suffix in (".html", ".htm"):
            return _markup(text, "", strings)
        if suffix in _GRAMMARS and not path.endswith(".blade.php"):
            return _blank(text, _parsed(parse(_GRAMMARS[suffix], text), strings, imports))
    except (MissingParsers, ParseFailed, SyntaxError, tokenize.TokenError):
        pass
    return _plainly(text) if imports else _plain_code(text)


def _plain_code(text: str) -> str:
    return "\n".join(_code_line(line) for line in _plainly(_without_blocks(text)).split("\n"))


def _without_blocks(text: str) -> str:
    parts: list[str] = []
    start = at = 0
    while at < len(text):
        if text.startswith("/*", at):
            opening, closing = "/*", "*/"
        elif text.startswith("<!--", at):
            opening, closing = "<!--", "-->"
        else:
            at += 1
            continue
        end = text.find(closing, at + len(opening))
        end = len(text) if end < 0 else end + len(closing)
        parts.extend((text[start:at], "\n" * text.count("\n", at, end)))
        start = at = end
    return "".join((*parts, text[start:]))


def _code_line(line: str) -> str:
    left = line.lstrip()
    if leading_word(left) in ("from", "import", "use", "using", "package", "require", "require_once", "include", "include_once"):
        return ""
    if left.startswith("#") and leading_word(left[1:].lstrip()) == "include":
        return ""
    for at, ch in enumerate(line):
        if line.startswith(("//", "--"), at) or ch == "#" and not is_word(line[max(0, at - 1):at]):
            return line[:at]
    return line


def _python_imports(text: str) -> list[Range]:
    starts = [0, *accumulate(len(line.encode("utf-8")) for line in text.splitlines(keepends=True))]
    return [
        (starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset)
        for node in ast.walk(ast.parse(text)) if isinstance(node, (ast.Import, ast.ImportFrom))
        and node.end_lineno is not None and node.end_col_offset is not None
    ]


def _markup(text: str, script: str, strings: bool) -> str:
    """Comments outside the script, and what an attribute says as text; `@click`, `:to`, `(click)` and `{{ }}` hold code."""
    chars, end = list(text), 0
    while (start := text.find("<!--", end)) >= 0:
        end = text.find("-->", start + 4) + 3
        end = end if end > 2 else len(text)
        if not script[start:end].strip():
            chars[start:end] = [c if c in "\r\n" else " " for c in chars[start:end]]
    text = "".join(chars)
    return text if strings else _blank(text, [
        (value.start_byte, value.end_byte) for node in walk(parse_loosely("html", text.encode("utf-8"))) if node.type == "attribute"
        for name, *values in [node.named_children] for value in values
        if written(name)[:1].isalpha() and not written(name).startswith("v-") and "{{" not in written(value)])


def _is_comment(line: str) -> bool:
    """`#include <mail.h>`, `#[Route]` and `*mail = x` are code."""
    line = line.lstrip()
    if line.startswith("#"):
        return not line.startswith(("#[", "#![")) and leading_word(line[1:].lstrip()) not in ("include", "import", "define", "using")
    return line.startswith(("//", "/*", "--", "<!--", ";", "**", "*/")) or line.startswith("*") and not line[1:2].strip()


def _plainly(text: str) -> str:
    return "\n".join("" if _is_comment(line) else line for line in text.split("\n"))


def _blank(text: str, ranges: list[Range]) -> str:
    """Ranges are bytes of the UTF-8 text."""
    raw = bytearray(text.encode("utf-8"))
    for start, end in ranges:
        raw[start:end] = bytes(b if b in b"\r\n" else 32 for b in raw[start:end])
    return raw.decode("utf-8")


def _moved(ranges: list[Range], script: str, text: str) -> list[Range]:
    """The same characters in `text`: `script` has one space for each character outside the script, however long that was."""
    here, there = ([0, *accumulate(len(c.encode("utf-8")) for c in s)] for s in (script, text))
    return [(there[bisect_left(here, start)], there[bisect_left(here, end)]) for start, end in ranges]


def _parsed(root: Node, strings: bool, imports: bool = True) -> list[Range]:
    found: list[Range] = []
    for node in walk(root):
        if node.type in _COMMENTS or not imports and node.type in _IMPORTS:
            found.append((node.start_byte, node.end_byte))
        elif node.type in _STRINGS and not strings and not _names_a_file(node):
            found.extend(_said(node))
    return found


def _said(node: Node) -> Iterator[Range]:
    """The string without the code that stands in it: `${user.name}`."""
    at = node.start_byte
    for part in node.named_children:
        if not part.type.startswith(_PIECES):
            yield at, part.start_byte
            at = part.end_byte
    yield at, node.end_byte


def _names_a_file(node: Node) -> bool:
    """`from './mail'`, `require('./mail')`, `import('./mail')`, `require_once 'mail.php'`"""
    above = node.parent
    if above is not None and above.type == "pair" and above.child_by_field_name("key").text == b"template":
        return True  # the markup of an Angular component: its calls stand in there
    while above is not None and above.type in _AROUND:
        above = above.parent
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
        if token.type == tokenize.COMMENT:
            found.append((at(token.start), at(token.end)))
        elif token.type in said and not strings:
            start = at(token.start)
            found += [(start + a, start + b) for a, b in _python_string(token.string)] if token.type == tokenize.STRING else [(start, at(token.end))]
    return found


def _python_string(literal: str) -> Iterator[Range]:
    """The bytes of a string that are no code. Before Python 3.12 an f-string comes as one piece."""
    size = [0, *accumulate(len(c.encode("utf-8")) for c in literal)]
    if "f" not in leading_word(literal).lower():
        yield 0, size[-1]
        return
    done = at = 0
    while at < len(literal):
        if literal[at] != "{" or literal[at : at + 2] == "{{":
            at += 2 if literal[at] == "{" else 1
            continue
        yield size[done], size[at]
        depth = 0
        while at < len(literal):
            depth += {"{": 1, "}": -1}.get(literal[at], 0)
            if literal[at] in "'\"" and (end := literal.find(literal[at], at + 1)) > 0:
                yield size[at], size[end + 1]  # a string inside the code
                at = end
            at += 1
            if depth == 0:
                break
        done = at
    yield size[done], size[-1]
