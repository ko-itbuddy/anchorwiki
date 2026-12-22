"""A small tokenizer for JavaScript/TypeScript (with JSX), Java and PHP.

Comments, string contents and JSX text never become code tokens, so they can never
produce facts. Input that cannot be tokenized raises `LexError`; it is not guessed at.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


class LexError(ValueError):
    pass


@dataclass(frozen=True)
class Tok:
    kind: str  # id | var | num | str | tmpl | regex | punct
    value: Any  # tmpl: tuple of ("lit", text) / ("expr", [Tok, ...])
    line: int


_PUNCT = (
    "===", "!==", "...", "**=", "=>", "->", "::", "?.", "&&", "||", "??", "==", "!=",
    "<=", ">=", "+=", "-=", "++", "--", ".=",
)
_ID = re.compile(r"(?:[^\W\d]|\$)(?:\w|\$)*")
_NUM = re.compile(r"\d[\w.]*")
_REGEX = re.compile(r"/(?![*/])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
_TAG = re.compile(r"<(>|[A-Za-z][\w.:-]*)")
_BEFORE_EXPRESSION = frozenset(
    "return typeof instanceof in of new delete void throw case yield await else do default".split()
)


class _Lexer:
    def __init__(self, text: str, lang: str, jsx: bool) -> None:
        self.text, self.lang, self.jsx = text, lang, jsx
        self.pos = 0
        self._counted, self._line = 0, 1

    def line(self, pos: int) -> int:
        if pos >= self._counted:
            self._line += self.text.count("\n", self._counted, pos)
        else:
            self._line -= self.text.count("\n", pos, self._counted)
        self._counted = pos
        return self._line

    def fail(self, what: str, pos: int) -> LexError:
        return LexError(f"{what} at line {self.line(pos)}")

    def skip_past(self, end: str, what: str) -> None:
        found = self.text.find(end, self.pos)
        if found < 0:
            raise self.fail(f"unterminated {what}", self.pos)
        self.pos = found + len(end)

    def skip_line(self) -> None:
        found = self.text.find("\n", self.pos)
        self.pos = len(self.text) if found < 0 else found

    def code(self, out: list[Tok], closing_brace: bool = False) -> None:
        """Lex code until the end, or until the `}` that closes an embedded expression."""
        depth = 0
        text = self.text
        while self.pos < len(text):
            start = self.pos
            ch = text[start]
            if ch.isspace():
                self.pos += 1
            elif text.startswith("//", start) or (
                self.lang == "php" and ch == "#" and not text.startswith("#[", start)
            ):
                self.skip_line()
            elif text.startswith("/*", start):
                self.pos += 2
                self.skip_past("*/", "comment")
            elif self.lang == "php" and text.startswith("?>", start):
                found = text.find("<?php", start)
                self.pos = len(text) if found < 0 else found + 5
            elif self.lang == "php" and text.startswith("<<<", start):
                self.heredoc(out)
            elif self.lang == "java" and text.startswith('"""', start):
                self.pos += 3
                self.skip_past('"""', "text block")
                out.append(Tok("str", text[start + 3 : self.pos - 3], self.line(start)))
            elif ch in "'\"":
                self.string(out, ch)
            elif ch == "`" and self.lang == "js":
                self.template(out)
            elif ch == "/" and self.lang == "js" and self.expression_next(out) and self.regex(out):
                pass
            elif ch == "<" and self.jsx and self.expression_next(out) and self.looks_like_tag():
                self.element(out)
            elif ch == "$" and self.lang == "php" and (m := _ID.match(text, start)):
                self.pos = m.end()
                out.append(Tok("var", m.group(), self.line(start)))
            elif m := _ID.match(text, start):
                self.pos = m.end()
                out.append(Tok("id", m.group(), self.line(start)))
            elif m := _NUM.match(text, start):
                self.pos = m.end()
                out.append(Tok("num", m.group(), self.line(start)))
            else:
                punct = next((p for p in _PUNCT if text.startswith(p, start)), ch)
                if closing_brace:
                    if punct == "{":
                        depth += 1
                    elif punct == "}":
                        if depth == 0:
                            self.pos += 1
                            return
                        depth -= 1
                self.pos += len(punct)
                out.append(Tok("punct", punct, self.line(start)))
        if closing_brace:
            raise self.fail("unterminated embedded expression", self.pos)

    def string(self, out: list[Tok], quote: str) -> None:
        start = self.pos
        self.pos += 1
        chars: list[str] = []
        interpolated = False
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            if ch == "\\":
                chars.append(self.text[self.pos + 1 : self.pos + 2])
                self.pos += 2
                continue
            if ch == quote:
                self.pos += 1
                if interpolated:
                    out.append(Tok("tmpl", (), self.line(start)))
                else:
                    out.append(Tok("str", "".join(chars), self.line(start)))
                return
            if ch == "\n" and self.lang != "php":
                break
            if self.lang == "php" and quote == '"' and ch == "$":
                interpolated = True
            chars.append(ch)
            self.pos += 1
        raise self.fail("unterminated string", start)

    def heredoc(self, out: list[Tok]) -> None:
        start = self.pos
        opening = re.compile(r"<<<[ \t]*([\"']?)(\w+)\1").match(self.text, start)
        if opening is None:
            raise self.fail("bad heredoc", start)
        closing_line = re.compile(rf"^[ \t]*{opening.group(2)}\b", re.M).search(self.text, opening.end())
        if closing_line is None:
            raise self.fail("unterminated heredoc", start)
        self.pos = closing_line.end()
        out.append(Tok("tmpl", (), self.line(start)))

    def template(self, out: list[Tok]) -> None:
        start = self.pos
        self.pos += 1
        parts: list[tuple[str, Any]] = []
        chars: list[str] = []
        while self.pos < len(self.text):
            ch = self.text[self.pos]
            if ch == "\\":
                chars.append(self.text[self.pos + 1 : self.pos + 2])
                self.pos += 2
            elif ch == "`":
                self.pos += 1
                if chars:
                    parts.append(("lit", "".join(chars)))
                out.append(Tok("tmpl", tuple(parts), self.line(start)))
                return
            elif self.text.startswith("${", self.pos):
                if chars:
                    parts.append(("lit", "".join(chars)))
                    chars = []
                self.pos += 2
                inner: list[Tok] = []
                self.code(inner, closing_brace=True)
                parts.append(("expr", inner))
            else:
                chars.append(ch)
                self.pos += 1
        raise self.fail("unterminated template", start)

    def expression_next(self, out: list[Tok]) -> bool:
        if not out:
            return True
        last = out[-1]
        if last.kind == "id":
            return last.value in _BEFORE_EXPRESSION
        if last.kind == "punct":
            return last.value not in (")", "]", "++", "--", "<")
        return False

    def regex(self, out: list[Tok]) -> bool:
        match = _REGEX.match(self.text, self.pos)
        if match is None:
            return False
        out.append(Tok("regex", "", self.line(self.pos)))
        self.pos = match.end()
        return True

    def looks_like_tag(self) -> bool:
        match = _TAG.match(self.text, self.pos)
        if match is None:
            return False
        rest = self.text[match.end() : match.end() + 40].lstrip()
        return not (rest.startswith((",", "(", "=", "&")) or re.match(r"extends\b", rest))

    def element(self, out: list[Tok]) -> None:
        """Skip one JSX element; only the `{...}` expressions inside it are code."""
        start = self.pos
        line = self.line(start)
        self.pos += 1
        text = self.text
        # `( )` stands for the element, so that nothing next to it looks joined.
        out.append(Tok("punct", "(", line))
        while self.pos < len(text):  # opening tag
            ch = text[self.pos]
            if text.startswith("/>", self.pos):
                self.pos += 2
                out.append(Tok("punct", ")", line))
                return
            if ch == ">":
                self.pos += 1
                break
            if ch in "'\"":
                self.pos += 1
                self.skip_past(ch, "attribute")
            elif ch == "{":
                self.embedded(out)
            elif text.startswith("/*", self.pos):
                self.skip_past("*/", "comment")
            elif ch == "<":  # type argument of a generic component
                self.skip_past(">", "type argument")
            else:
                self.pos += 1
        while self.pos < len(text):  # children
            ch = text[self.pos]
            if text.startswith("</", self.pos):
                self.skip_past(">", "closing tag")
                out.append(Tok("punct", ")", line))
                return
            if ch == "<":
                self.element(out)
            elif ch == "{":
                self.embedded(out)
            else:
                self.pos += 1
        raise self.fail("unterminated element", start)

    def embedded(self, out: list[Tok]) -> None:
        line = self.line(self.pos)
        self.pos += 1
        inner: list[Tok] = []
        self.code(inner, closing_brace=True)
        out += [Tok("punct", "{", line), *inner, Tok("punct", "}", line)]


def tokenize(text: str, lang: str, *, jsx: bool = False) -> list[Tok]:
    """`lang` is `js`, `java` or `php`."""
    lexer = _Lexer(text, lang, jsx)
    if lang == "php":
        found = text.find("<?php")
        if found < 0:
            return []
        lexer.pos = found + 5
    out: list[Tok] = []
    try:
        lexer.code(out)
    except RecursionError:
        raise LexError("nesting too deep") from None
    return out


_PAIRS = {"(": ")", "[": "]", "{": "}"}


def closing(tokens: list[Tok], start: int) -> int:
    """Index of the bracket closing the one at `start`; the last index when unbalanced."""
    opener = tokens[start].value
    closer, depth = _PAIRS[opener], 0
    for i in range(start, len(tokens)):
        if tokens[i].kind == "punct":
            if tokens[i].value == opener:
                depth += 1
            elif tokens[i].value == closer:
                depth -= 1
                if depth == 0:
                    return i
    return len(tokens) - 1


def split_commas(tokens: list[Tok]) -> list[list[Tok]]:
    """Split at top-level commas; an empty trailing item is dropped."""
    items: list[list[Tok]] = [[]]
    depth = 0
    for token in tokens:
        if token.kind == "punct":
            if token.value in _PAIRS:
                depth += 1
            elif token.value in _PAIRS.values():
                depth -= 1
            elif token.value == "," and depth == 0:
                items.append([])
                continue
        items[-1].append(token)
    return [item for item in items if item]


def is_punct(tokens: list[Tok], index: int, value: str) -> bool:
    return 0 <= index < len(tokens) and tokens[index].kind == "punct" and tokens[index].value == value
