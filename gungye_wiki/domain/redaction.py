"""Pure sensitive-value detection: find, mask, and keep such values out of dump rows.

Only values are refused. A note that says where a credential lives (variable name,
store kind, store path, environment, owner) is accepted. Matched text is never put in a message.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from heapq import merge
from typing import Any

from gungye_wiki.domain._rust_accel import Scanner
from gungye_wiki.domain.changed_rows import with_differences
from gungye_wiki.domain.model import REVIEWABLE_TABLES, TABLE_ORDER, TABLE_SPECS, Rows, every_column, row_pk_tuple
from gungye_wiki.domain.row_hash import canonical_json, format_row_key, parse_row_key, row_key_for_row
from gungye_wiki.domain.table_files import path_of
from gungye_wiki.domain.table_parts import file_of_row

MASK = "[masked]"


def _compile_patterns(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern) for pattern in patterns)


_CODE_EXTENSIONS = (
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".go", ".rs", ".rb",
    ".php", ".swift", ".c", ".h", ".cpp", ".cs", ".meta", ".unity", ".prefab", ".asset", ".html",
    ".lua", ".luau", ".rbxlx", ".rbxmx",
)

# A key ends with the keyword: `db_password` counts, `password_path` and `max_tokens` do not.
_KEY = (
    r"[\w.-]{0,60}?(?:password|passwd|pwd|secret|token|api[_.-]?key|secret[_.-]?key"
    r"|access[_.-]?key|private[_.-]?key)\d{0,3}"
)

_KEY_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
_KEY_END = re.compile(r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----")
# A key may also be glued behind `caller_`, behind a Korean word, or behind `\n` written as two signs. There a name of plain
# words is likelier, as in `test_sk-learn-classifier`: a key whose rest may be words has to hold a digit or mix its letters.
_MIXED = re.compile(r"\d|[a-z][A-Z]|[A-Z][a-z]")
_VENDOR_REST, _CHAT_REST = _compile_patterns(r"[A-Za-z0-9_-]*", r"[A-Za-z0-9-]*")
_VENDOR_PREFIXES = ("sk-", "glpat-", "figd_", "pypi-", "ATATT")
_CHAT_PREFIXES = tuple(f"xox{kind}-" for kind in "abprs")
_PREFIXES = (*_VENDOR_PREFIXES, *_CHAT_PREFIXES, "AKIA", "ASIA", "github_pat_", "sk_live_", "rk_live_",
             "AIza", "npm_", "hf_", *(f"gh{kind}_" for kind in "pousr"))
_TOKEN_BODY = (
    r"(?:(?:AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|glpat-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9_-]{20,}|(?:sk|rk)_live_[A-Za-z0-9]{16,}"
    r"|figd_[A-Za-z0-9_-]{20,}|ATATT[A-Za-z0-9_=-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|AIza[0-9A-Za-z_-]{35}|npm_[A-Za-z0-9]{36}|hf_[A-Za-z0-9]{30,}|pypi-[A-Za-z0-9_-]{50,})"
)
_TOKEN = re.compile(_TOKEN_BODY)
_DEFAULT_TOKEN = _TOKEN
_TOKEN_CANDIDATES = Scanner(_TOKEN)
_URL_CREDENTIAL = re.compile(
    r"""\b[a-zA-Z][a-zA-Z0-9+.-]{1,30}://[^/\s:@'"`<>]*:(?P<value>[^/\s@'"`]+)@"""
)
_SQL_IDENTIFIED = re.compile(r"""(?i)\bIDENTIFIED\s+BY\s+['"](?P<value>[^'"\n]+)['"]""")
_QUOTED = re.compile(
    r"(?i)(?:^|[^\w.-])" + _KEY + r"""["'`]?\]?"""
    r"(?:\s*:\s*(?:str|String|Optional\[str\]|str \| None))?"
    r"""\s*(?::=|=>|=|:)\s*[rbuf]?(?:"(?P<double>(?:\\.|[^"\n\\]){4,})|'(?P<single>(?:\\.|[^'\n\\]){4,}))"""
)
# yaml / properties / env lines: the rest of the line is one bare word.
# One sign each time round: with `\#+` in here a line of 40 `#` can be cut in 2^39 ways and takes days.
_UNQUOTED_LINE = re.compile(
    r"(?im)^[ \t]*(?P<lead>(?:(?:[-*+>\#]|//)[ \t]*)*)(?:(?:export|set)[ \t]+)?" + _KEY
    + r"""[ \t]*[:=][ \t]*(?P<value>[^\s"'`#]+)[ \t]*(?:[ \t]\#.*)?\r?$"""
)
# `PASSWORD=abc123` inside a command line or query string.
_UNQUOTED_INLINE = re.compile(r"(?i)(?:^|[^\w.-])" + _KEY + "=")
_INLINE_END = re.compile(r"""[\s"'&;,]""")
_INLINE_VALUE = re.compile(r"""[^\s"'&;,()\[\]{}]{8,}""")

# A text of words, as a summary or a heading is: the pair may stand anywhere in it, also between the marks of Markdown or of an
# HTML comment. A name behind `?` or `&` is a part of a URL.
_IN_WORDS = re.compile(
    r"""(?i)(?:^|[\s(\[{*`"'>|]|<!--)(?P<key>""" + _KEY + r""")(?:\*\*|`)?[ \t]*(?P<sign>[:=])"""
)
_WORDS_VALUE = re.compile(r"""(?:\*\*|`)?[ \t]*(?:\*\*|[`"'])?(?P<value>[^\s"'`#]+)""")
# What may stand behind `name: value` in a sentence without the value being one word of it.
_GOES_ON_AFTER_A_VALUE = (".", ",", ";", "(", "|", "@", "*", "-->")
_TYPE_WORDS = frozenset({"bool", "boolean", "int", "integer", "float", "bytes", "number", "object"})  # `password: bool` says a type
_PLACEHOLDER = re.compile(r"^(?:\$|\{|<|%|\[|\*{3}|\.{3}|…)")
_DUMMY = re.compile(
    r"(?i)^(?:x+|\*+|\.+|(?:your|my)[-_].*"
    r"|(?:dummy|example|sample|fake|changeme|change[-_]?me|placeholder|redacted|masked|test)"
    r"\d*(?:[-_](?:for|only|me|here|test|value|password|token|secret|key|api|pw|tok)\d*|[-_]\d+)*"
    r"|none|null|nil|true|false|undefined|required|optional|string|str|empty|unset|hidden"
    r"|password|passwd|pass|pwd|secret|token)$"
)
# Where the credential lives, not the credential itself.
_REFERENCE = re.compile(
    r"^(?:[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+"
    r"|(?:op|vault|ssm|ref|arn|k8s|keyring|aws-sm|gcp-sm|secretsmanager):.*"
    r"|/?[a-z0-9_.-]+(?:/[a-z0-9_.-]+){2,}/?|(?:/[a-z0-9_.-]+){2,})$"
)


@dataclass(frozen=True)
class Finding:
    start: int
    end: int
    line: int
    kind: str


@dataclass(frozen=True)
class Refusal:
    table: str
    item: str
    source: str
    where: str
    kind: str
    kept: bool = False  # the item is written, without the words that hold the value
    accept_line: bool = False

    def format(self) -> str:
        said = f"{'masked' if self.kept else 'refused'} {self.source}:{self.where} ({self.kind}) item={self.item}"
        return f"{said}, kept without that text" if self.kept else said


class RefusedContent(ValueError):
    """One remote or imported item was left out; carries where, never what."""

    def __init__(self, refusal: Refusal) -> None:
        super().__init__(refusal.format())
        self.refusal = refusal


def refusal_for(source: str, item: str, where: str, text: str) -> Refusal | None:
    """The refusal for one whole item, citing the first offending line of `text`."""
    found = find_values(text)
    if not found:
        return None
    return Refusal("unit", item, source, f"{where}:{found[0].line}", found[0].kind)


def is_code_path(path: str) -> bool:
    return path.lower().endswith(_CODE_EXTENSIONS)


def _is_value(value: str) -> bool:
    value = value.strip().rstrip("\\")
    return not (_PLACEHOLDER.match(value) or _DUMMY.match(value) or _REFERENCE.match(value))


def _is_numeric_like(value: str) -> bool:
    body = value[1:] if value.startswith("-") else value
    return bool(body) and all(c.isdigit() or c in "_." for c in body)


def _is_dotted_name(value: str) -> bool:
    return "." in value and all(part.isidentifier() for part in value.split("."))


def _is_bare_literal(value: str) -> bool:
    value = value.rstrip(",;")
    if len(value) < 4 or not value.isascii() or not _is_value(value):
        return False
    if any(ch in value for ch in "()[]{}") or _is_numeric_like(value) or value.lower() in _TYPE_WORDS:
        return False
    return not re.match(r"(?:self|this|os|process|env|config|settings|args|ctx)\.", value)


_KEY_HINTS = ("password", "passwd", "pwd", "secret", "token", "key")
_TOKEN_HINTS = Scanner(re.compile(
    r"(?:AKIA|ASIA|gh[pousr]_|github_pat_|glpat-|sk-|[sr]k_live_|figd_|ATATT|xox|AIza|npm_|hf_|pypi-)"
))


def _next_comment_open(line: str, start: int) -> tuple[int, str] | None:
    best_idx, best_tok = -1, ""
    for tok in ("/*", "#", "//"):
        if best_idx == start:
            break
        limit = best_idx + len(tok) - 1 if best_idx >= 0 else None
        pos = start
        while (idx := line.find(tok, pos, limit)) >= 0:
            prev = line[idx - 1] if idx > 0 else ""
            valid = (
                (idx == 0 or prev.isspace() or prev in "{([;,=") if tok == "/*"
                else (idx == 0 or prev.isspace()) if tok == "#"
                else (idx == 0 or prev not in ":/")
            )
            if valid:
                best_idx, best_tok = idx, tok
                break
            pos = idx + 1
    return (best_idx + len(best_tok), best_tok) if best_idx >= 0 else None


def _comments(text: str) -> Iterator[tuple[int, str]]:
    """(where it starts, what it says) for each comment of `text`, one line at a time: `/*` to `*/`, and `#` or `//` behind a blank.

    `/*` opens one only at the start of a word, so `src/**/*.py` does not."""
    at, inside, last_close = 0, False, text.rfind("*/")
    for line in text.split("\n"):
        start = 0
        while start < len(line):
            if inside:
                end = line.find("*/", start)
                yield at + start, line[start:] if end < 0 else line[start:end]
                if end < 0:
                    break
                inside, start = False, end + 2
                continue
            opened = _next_comment_open(line, start)
            if opened is None:
                break
            end_pos, tok = opened
            if tok == "/*":
                if at + end_pos > last_close:
                    start = end_pos
                    continue
                inside, start = True, end_pos
                continue
            yield at + end_pos, line[end_pos:]
            break
        at += len(line) + 1


def _ended(value: str, *, block_comment: bool = False, html_comment: bool = False) -> str:
    """`value` as far as it goes: without comment closers (only when opened) or Korean text written onto its end."""
    if block_comment and (idx := value.find("*/")) >= 0:
        value = value[:idx]
    if html_comment and (idx := value.find("-->")) >= 0:
        value = value[:idx]
    cut_at = -1
    for idx, ch in enumerate(value):
        if ch.isascii():
            cut_at = idx + 1 if ch.isalnum() else -1
        elif cut_at >= 0 and "\uac00" <= ch <= "\ud7a3":
            return value[:cut_at]
    return value


def _value_in_words(
    text: str, key: re.Match[str], found: re.Match[str], *, block_comment: bool = False, html_comment: bool = False,
) -> str:
    """The value of a pair that stands among words, "" when it is none. Behind `:` words go on as often as a value stands, so there it
    has to end the text, stand before a mark that ends it, or look like a key."""
    value = _ended(found["value"], block_comment=block_comment, html_comment=html_comment).rstrip(".,;:!?)]>|*")
    if value.startswith((":", "?", "@")) or not _is_bare_literal(value) or _is_dotted_name(value):
        return ""
    start = key.start("key")
    key_word = text[start:key.start("sign")].strip(" *`\"'").lower()
    if value.lower() == key_word:  # `token = token`: a name, not what it holds
        return ""
    # A literal field in a pipe-delimited template. Inspect only the adjacent pair,
    # never the rest of the comment, which can contain another assignment.
    if (text[start:found.end()] == "token=value" and text.endswith("name=value|", 0, start)
            and (found.end() == len(text) or text[found.end()].isspace())):
        start -= len("name=value|")
        if not start or text[start - 1].isspace() or text[start - 1] == "|":
            return ""
    if key["sign"] == ":" and not (len(value) >= 8 and any(c.isdigit() for c in value) and any(c.isalpha() for c in value)):
        at = found.start("value") + len(value)
        rest = text[at : at + 64].split("\n", 1)[0].lstrip(" \t\r`\"')]}")
        if rest and not rest.startswith(_GOES_ON_AFTER_A_VALUE):
            return ""
    return value


def _word_pairs(text: str) -> Iterator[tuple[re.Match[str], re.Match[str]]]:
    at = end = 0
    while found := _IN_WORDS.search(text, at):
        after = text[found.end("sign"):found.end("sign") + 1]
        invalid = ":=" if found["sign"] == ":" else "=>"
        if found.start("key") >= end and (not after or after not in invalid) and (value := _WORDS_VALUE.match(text, found.end())):
            yield found, value
            end = value.end()
            at = max(found.start() + 1, end - 4)
        else:
            at = found.start() + 1


def _inline_values(text: str) -> Iterator[tuple[int, str]]:
    at = end = 0
    digit = letter = -1
    while found := _UNQUOTED_INLINE.search(text, at):
        start = found.end()
        if start >= end:
            stop = _INLINE_END.search(text, start)
            end = stop.start() if stop else len(text)
            for i in range(start, end):
                if text[i].isdecimal():
                    digit = i
                if text[i].isascii() and text[i].isalpha():
                    letter = i
        if start <= min(digit, letter) and (value := _INLINE_VALUE.match(text, start)):
            yield start, value[0]
            at = value.end() - 1
        else:
            at = found.start() + 1


def _find_in_words(text: str) -> list[tuple[int, int, str]]:
    spans: list[tuple[int, int, str]] = []
    prev, line_start, b_open, b_close, h_open, h_close = 0, 0, -1, -1, -1, -1
    has_block, has_html = "/*" in text, "<!--" in text
    for key, match in _word_pairs(text):
        at = key.start("key")
        if (nl := text.rfind("\n", prev, at)) >= 0:
            line_start = nl + 1
        if has_block:
            if (i := text.rfind("/*", prev, at)) >= 0:
                b_open = i
            if (i := text.rfind("*/", prev, at)) >= 0:
                b_close = i
        if has_html:
            if (i := text.rfind("<!--", prev, at)) >= 0:
                h_open = i
            if (i := text.rfind("-->", prev, at)) >= 0:
                h_close = i
        prev = at
        in_block = b_open >= line_start and b_open > b_close
        in_html = h_open >= line_start and h_open > h_close
        if value := _value_in_words(text, key, match, block_comment=in_block, html_comment=in_html):
            spans.append((match.start("value"), match.start("value") + len(value), "assignment"))
    return spans


def _word_before(text: str, at: int) -> bool:
    return at > 0 and (text[at - 1].isalnum() or text[at - 1] == "_")


def _prefix_places(text: str, prefix: str) -> Iterator[tuple[int, str]]:
    at = -1
    while (at := text.find(prefix, at + 1)) >= 0:
        yield at, prefix


def _token_boundary(text: str, at: int, prefix: str) -> bool:
    if not _word_before(text, at):
        return True
    before = text[at - 1]
    if before.isascii() and before.isalnum() and text[max(0, at - 2):at] not in (r"\n", r"\r", r"\t"):
        return False
    allowed = _CHAT_REST if prefix in _CHAT_PREFIXES else _VENDOR_REST if prefix in _VENDOR_PREFIXES else None
    if allowed is None:
        return True
    tail = text[at + len(prefix):at + len(prefix) + 202]
    run = allowed.match(tail)
    assert run is not None
    # A long run counts regardless of its character mix. A decimal digit
    # immediately after the run also counts, including a non-ASCII digit.
    return run.end() > 200 or _MIXED.search(tail, 0, run.end() + 1) is not None


def _token_spans(text: str) -> Iterator[tuple[int, int]]:
    if _TOKEN is not _DEFAULT_TOKEN:
        candidates = [m.span() for m in _TOKEN.finditer(text)]
        yield from candidates
        return
    candidates = list(_TOKEN_CANDIDATES.spans(text))
    if all(not _word_before(text, start) for start, _ in candidates):
        yield from candidates
        return
    # Rejecting one candidate can uncover another within it. Look for all
    # prefix occurrences, including overlapping ones, before measuring a body.
    end = 0
    for at, prefix in merge(*(_prefix_places(text, prefix) for prefix in _PREFIXES)):
        if at >= end and _token_boundary(text, at, prefix) and (match := _TOKEN.match(text, at)):
            yield match.span()
            end = match.end()


def _private_key_spans(text: str) -> Iterator[tuple[int, int]]:
    at = 0
    while opening := _KEY_BEGIN.search(text, at):
        closing = _KEY_END.search(text, opening.end())
        at = closing.end() if closing else len(text)
        yield opening.start(), at


def find_values(text: str, *, code: bool = False, words: bool = False) -> list[Finding]:
    """Sensitive spans in `text`. In code a bare word is a variable, so only comments count. `words`: a text that is no file, as a
    summary or a heading."""
    if not text:
        return []
    spans: list[tuple[int, int, str]] = []
    if "PRIVATE KEY" in text:
        spans.extend((start, end, "private_key") for start, end in _private_key_spans(text))
    if _TOKEN is not _DEFAULT_TOKEN or (len(text) >= 15 and _TOKEN_HINTS.has_match(text)):
        for start, end in _token_spans(text):
            found_token = text[start:end]
            if not (found_token.endswith("EXAMPLE") or re.search(r"[xX]{12,}", found_token)):
                spans.append((start, end, "token_prefix"))
    if "://" in text and "@" in text:
        for match in _URL_CREDENTIAL.finditer(text):
            if _is_value(match.group("value")):
                spans.append((*match.span("value"), "url_credential"))
    low = text.lower()
    if "identified" in low:
        for match in _SQL_IDENTIFIED.finditer(text):
            if _is_value(match.group("value")):
                spans.append((*match.span("value"), "sql_password"))
    if (":" in text or "=" in text) and any(hint in low for hint in _KEY_HINTS):
        for match in _QUOTED.finditer(text):
            group = "double" if match["double"] is not None else "single"
            if _is_value(match[group]):
                spans.append((*match.span(group), "assignment"))
        for match in _UNQUOTED_LINE.finditer(text):
            lead = match.group("lead")
            if code and "#" not in lead and "//" not in lead:
                continue
            if _is_bare_literal(value := _ended(match.group("value"))):
                spans.append((match.start("value"), match.start("value") + len(value), "assignment"))
        if not code:
            for start, written in _inline_values(text):
                if _is_bare_literal(value := _ended(written)):
                    spans.append((start, start + len(value), "assignment"))
        if "/*" in text or "#" in text or "//" in text:
            for start, said in _comments(text):
                trimmed = said.lstrip(" \t")
                off = (len(said) - len(trimmed) + 1) if trimmed.startswith("!") else 0
                if (held := _UNQUOTED_LINE.match(said[off:])) and _is_bare_literal(value := _ended(held["value"])):
                    spans.append((start + off + held.start("value"), start + off + held.start("value") + len(value), "assignment"))
        if words:
            spans.extend(_find_in_words(text))

    found: list[Finding] = []
    line, at = 1, 0  # the lines are counted on from the find before: from the start each time, the time grows with the square
    for start, end, kind in sorted(spans):
        if found and start < found[-1].end:
            last = found[-1]
            found[-1] = Finding(last.start, max(last.end, end), last.line, last.kind)
            continue
        line, at = line + text.count("\n", at, start), start
        found.append(Finding(start, end, line, kind))
    return found


def mask_values(text: str, *, code: bool = False, words: bool = False) -> str:
    said, at = [], 0
    for finding in find_values(text, code=code, words=words):
        said += [text[at : finding.start], MASK]
        at = finding.end
    return "".join(said) + text[at:] if said else text


# In an output other rows and lines of ours follow. So a key block is its first line and what looks like the lines of a key
# below it, and not all up to an end that may stand in another row, or up to the end of everything.
_KEY_HEADER = re.compile(r"(?:Proc-Type|DEK-Info|Version|Comment|Hash|Charset|MessageID):")
# In a copied log anything may stand before and behind: there a long run counts that is not only hex, as an id is.
_KEY_RUN = Scanner(re.compile(r"[A-Za-z0-9+/=]{48,}"))
_HEX = frozenset("0123456789abcdefABCDEF")
# Without such a run a line may carry only a number, a quote sign, a diff sign or the quotes of code around it.
_BEFORE = r"\+?[^A-Za-z0-9+/=]*+(?:\d+[^A-Za-z0-9+/=]++)?"
_AFTER = r"(?:\\n)?[^A-Za-z0-9+/=]*+(?:\+[ \t\r]*+)?"
_KEY_LINE = re.compile(_BEFORE + r"(?:[A-Za-z0-9+/=]{16,}+" + _AFTER + "|" + _KEY_HEADER.pattern + r".*)", re.DOTALL)
_KEY_REST, _KEY_FRONT, _KEY_BEHIND, _KEY_CHECK, _NO_TEXT = _compile_patterns(
    _BEFORE + r"[A-Za-z0-9+/=]{1,15}+" + _AFTER,
    _BEFORE, _AFTER, r"=[A-Za-z0-9+/]{4}", r"[^\w]*+(?:\d++[^\w]*+)?",
)


def _has_key_run(line: str) -> bool:
    return any(any(ch not in _HEX for ch in line[start:end]) for start, end in _KEY_RUN.spans(line))


def _behind_empty(lines: list[str], at: int, front: str) -> int:
    while at < len(lines) and _NO_TEXT.fullmatch(lines[at].removeprefix(front)):
        at += 1
    return at


def _headers(lines: list[str], at: int, front: str) -> int:
    """The line behind the headers of a key and what is empty below them, or `at` when no line of a key follows."""
    end = at
    while end < len(lines) and _KEY_HEADER.search(lines[end]) and not _KEY_BEGIN.search(lines[end]):
        end += 1
    if end > at:
        for key in (_behind_empty(lines, end, front), end + 1):  # an empty line of a log holds what stands in front
            if key < len(lines) and _has_key_run(lines[key]):
                return key
    return at


def _of_key(lines: list[str], at: int, inside: bool, front: str) -> int:
    """How many lines from here on belong to the key. It looks three lines ahead at most. `inside`: one was found above.

    `front` stands before the first line of the key: signs of a comment such as // could be signs of a key as well."""
    def ways(n: int) -> tuple[str, ...]:
        return (lines[at + n], lines[at + n].removeprefix(front)) if at + n < len(lines) else ()

    def there(n: int, what: re.Pattern[str]) -> bool:
        return at + n < len(lines) and bool(what.search(lines[at + n]))

    def has_run(n: int) -> bool:
        return at + n < len(lines) and _has_key_run(lines[at + n])

    def alone(n: int, what: re.Pattern[str]) -> bool:
        return any(what.fullmatch(line) for line in ways(n))

    def closes(n: int) -> bool:
        return any(
            (end := _KEY_END.search(line)) and _KEY_FRONT.fullmatch(line, 0, end.start()) and _KEY_BEHIND.fullmatch(line, end.end()) for line in ways(n)
        )

    if closes(0) or inside and there(0, _KEY_END):
        return 1
    if has_run(0):  # the short last line and a checksum may stand between it and the end
        for n in (3, 2, 1):
            if there(n, _KEY_END) and not has_run(1) and (n < 3 or there(2, _KEY_CHECK)):
                return n + 1
        return 1
    if alone(0, _KEY_LINE):
        return 1
    if alone(0, _KEY_REST):
        for n in (1, 2):
            if closes(n):
                return n + 1
            if not alone(n, _KEY_REST):
                break
    return 0


def _mask_key_blocks(text: str) -> str:
    """Goes over the lines once. A pattern for the whole block had several ways to read one line, and tried them all."""
    if not _KEY_BEGIN.search(text):
        return text
    lines, out, at = text.split("\n"), [], 0
    while at < len(lines):
        begin = _KEY_BEGIN.search(lines[at])
        if not begin:
            out.append(lines[at])
            at += 1
            continue
        front = lines[at][: begin.start()]
        out.append(front + MASK)
        front = front.rstrip()
        top = at + 1
        at = _headers(lines, top, front)
        while True:
            key = _behind_empty(lines, at, front)  # these belong to the key only when a line of it follows
            many = _of_key(lines, key, at > top, front) if key < len(lines) else 0
            if not many:
                break
            at = key + many
    return "\n".join(out)


_JSON_TEXT = re.compile(r'"(?:[^"\\]|\\.)*"')


def mask_output(text: str) -> str:
    """For what a command prints, whatever it was made of: the last place where a key is seen.

    A name of a variable beside its value stays, as in code; the rows themselves were masked more strictly before.
    JSON stays JSON: each text in it is read, masked and written again, and only when it holds a value.
    """
    if text.lstrip()[:1] in ("{", "["):
        try:
            json.loads(text)
        except (ValueError, RecursionError):  # thousands of brackets are no JSON of ours
            pass
        else:
            return _JSON_TEXT.sub(_mask_json_text, text)
    return mask_values(_mask_key_blocks(text), code=True)


def _mask_json_text(found: re.Match[str]) -> str:
    said = json.loads(found[0], strict=False)
    masked = mask_values(said, code=True)
    return found[0] if masked == said else json.dumps(masked, ensure_ascii=found[0].isascii())


def holds_value(text: str) -> bool:
    return bool(find_values(text, code=True))


def _path_of(data: dict[str, Any]) -> str:
    for key in ("path", "doc_id", "file", "snapshot", "url"):
        if data.get(key):
            return str(data[key])
    return ""


def _load(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _keyed(key: str, value: str) -> bool:
    """A structured pair such as {"password": "..."} whose value alone looks harmless."""
    if len(value) < 4 or "\n" in value or '"' in value:
        return False
    low = key.lower()
    if not any(hint in low for hint in _KEY_HINTS):
        return False
    return bool(find_values(f'{key}="{value}"'))


def mask_tree(value: Any, *, code: bool = False, key: str = "") -> Any:
    """A copy of a JSON-like value with every sensitive value masked."""
    if isinstance(value, dict):
        locator = value.get("locator_json")
        path = _path_of(value)
        if isinstance(locator, str):
            path = _path_of(_load(locator)) or path
        code = code or is_code_path(path) or str(value.get("citation", "")).startswith("code:")
        return {k: mask_tree(v, code=code, key=str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(mask_tree(v, code=code, key=key) for v in value)
    if not isinstance(value, str):
        return value
    masked = mask_values(value, code=code)
    if masked == value and key and _keyed(key, value):
        return MASK
    return masked


_HEADING_KEYS = ("section", "title", "fragment")


def _uses_words(table: str, row: Mapping[str, Any], column: str) -> bool:
    """True only for texts taken by a tool from an original; human/AI rows keep the 0.8.3 rule."""
    if table in _ITEMS and row.get("origin") == "extract" and column in _TAKEN:
        return True
    return table in _HEADINGS and column == "locator_json"


def _json_hits(
    value: Any, key: str = "", *, words: bool = False, word_keys: Collection[str] | None = None,
) -> list[tuple[str, str]]:
    if isinstance(value, dict):
        return [hit for k, v in value.items() for hit in _json_hits(v, str(k), words=words, word_keys=word_keys)]
    if isinstance(value, list):
        return [hit for v in value for hit in _json_hits(v, key, words=words, word_keys=word_keys)]
    if not isinstance(value, str):
        return []
    use_words = (key in word_keys) if word_keys is not None else words
    hits = [(value[f.start : f.end], f.kind) for f in find_values(value, words=use_words)]
    if not hits and key and _keyed(key, value):
        hits = [(value, "assignment")]
    return hits


def column_values(row: dict[str, Any], column: str, table: str = "") -> list[tuple[str, str, int]]:
    """(sensitive value, kind, line inside the column) for one column of one row."""
    text = row.get(column)
    if not isinstance(text, str):
        return []
    use_words = _uses_words(table, row, column)
    if column.endswith("_json"):
        try:
            data = json.loads(text)
        except ValueError:
            data = text
        word_keys = _HEADING_KEYS if (table in _HEADINGS and column == "locator_json") else None
        return [(value, kind, 1) for value, kind in _json_hits(data, words=use_words, word_keys=word_keys)]
    code = column == "text" and is_code_path(_path_of(_load(str(row.get("locator_json", "")))))
    return [(text[f.start : f.end], f.kind, f.line) for f in find_values(text, code=code, words=use_words)]


# What a tool takes from an original into a row beside the passages. The row stays when such a text holds a value: an item does
# not leave the wiki for its comment. What a person or a model wrote is refused as a whole, and they write it again.
_TAKEN = ("summary", "label", "attrs_json")  # what a reader takes into an item or a relation from the words of an original
_ITEMS = ("node", "edge")
_HEADINGS = ("chunk", "evidence")  # their locators say the heading above the cited words, or the title of the article


def _masked_words(
    value: Any, key: str = "", *, words: bool = True, word_keys: Collection[str] | None = None,
) -> Any:
    if isinstance(value, dict):
        return {k: _masked_words(v, str(k), words=words, word_keys=word_keys) for k, v in value.items()}
    if isinstance(value, list):
        return [_masked_words(v, key, words=words, word_keys=word_keys) for v in value]
    if not isinstance(value, str):
        return value
    use_words = (key in word_keys) if word_keys is not None else words
    masked = mask_values(value, words=use_words)
    return MASK if masked == value and key and _keyed(key, value) else masked


def without_values(table: str, row: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
    """(the row as it is written, the column that said a value) for a row whose texts from an original hold one; else None."""
    changed: dict[str, str] = {}
    columns = _TAKEN if table in _ITEMS and row.get("origin") == "extract" else ("locator_json",) if table in _HEADINGS else ()
    for column in columns:
        text = row.get(column)
        if not isinstance(text, str):
            continue
        if not column.endswith("_json"):
            if (masked := mask_values(text, words=True)) != text:
                changed[column] = masked
            continue
        data = _load(text)
        said = {k: mask_values(v, words=True) for k, v in data.items() if k in _HEADING_KEYS and isinstance(v, str)}
        now = {**data, **said} if column == "locator_json" else _masked_words(data)
        if now != data:
            changed[column] = canonical_json(now)
    return ({**row, **changed}, next(iter(changed))) if changed else None


_WORDING = ("summary", "label", "attrs_json", "locator_json", "anchor_json", "text", "phrase", "reason", "settings_json")  # they say words; others hold keys, names and hashes


def without_values_at_all(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """`row` with no value in any column that says words, whoever wrote it: for the line of a row that goes, which nobody can edit."""
    key = TABLE_SPECS[table][1] if table in TABLE_SPECS else ()
    made = dict(row)
    for column in _WORDING:
        text = made.get(column)
        if column in key or not isinstance(text, str) or not column_values(row, column, table):
            continue
        use_words = _uses_words(table, row, column)
        if column.endswith("_json") and (data := _load(text)):
            word_keys = _HEADING_KEYS if (table in _HEADINGS and column == "locator_json") else None
            made[column] = canonical_json(_masked_words(data, words=use_words, word_keys=word_keys))
        elif column == "text":
            code = is_code_path(_path_of(_load(str(row.get("locator_json", "")))))
            made[column] = mask_values(text, code=code, words=False)
        else:
            made[column] = mask_values(text, words=use_words)
    return made


def can_be_masked(rows: Rows, held: Iterable[tuple[str, dict[str, list[dict[str, Any]]]]] = ()) -> bool:
    """Whether `update.py` takes a value out of these rows, or of the lines of a deletion (`held`)."""
    return any(without_values(table, row) for table in (*_ITEMS, *_HEADINGS) for row in rows.table(table)) or any(
        without_values_at_all(table, row) != row for _, tables in held for table, items in tables.items() for row in items)


_MASKED = (*_ITEMS, *_HEADINGS)


def cleaned(rows: Rows, stored: Rows | None = None, kept: dict[tuple[str, tuple[Any, ...]], Refusal] | None = None) -> Rows:
    """`rows` with every such text masked. With `stored`: only in the rows that are new or changed, so that a write leaves the others as
    they are. `kept`: gets what is told of each."""
    changes: dict[tuple[str, tuple[Any, ...]], tuple[dict[str, Any] | None, dict[str, Any] | None]] = {}
    if stored is not None:
        for (table, pk), (_, row) in rows.unlike(stored).items():
            if table not in _MASKED or row is None or (made := without_values(table, row)) is None:
                continue
            key = (table, pk)
            changes[key] = (row, made[0])
            if kept is not None:
                _, kind, line = (column_values(row, made[1], table) or [("", "assignment", 1)])[0]
                kept[key] = replace(describe(rows, table, row, line, kind), kept=True)
    else:
        for table in _MASKED:
            for row in rows.table(table):
                if (made := without_values(table, row)) is None:
                    continue
                key = (table, row_pk_tuple(table, row))
                changes[key] = (row, made[0])
                if kept is not None:
                    _, kind, line = (column_values(row, made[1], table) or [("", "assignment", 1)])[0]
                    kept[key] = replace(describe(rows, table, row, line, kind), kept=True)
    return with_differences(rows, changes) if changes else rows


def describe(rows: Rows, table: str, row: dict[str, Any], line: int, kind: str) -> Refusal:
    """Say where a sensitive value sits without repeating it."""
    pk = row_pk_tuple(table, row)
    item = mask_values(f"{table}:{'|'.join(str(p) for p in pk)}")
    holder = row
    if "locator_json" not in row:
        key = str(row.get("row_key") or "")
        if table in ("node", "edge", "chunk_node", "node_concept", "concept_rel"):
            key = row_key_for_row(table, row)
        cited = rows.find("evidence", row_key=key)
        holder = cited[0] if cited else row
    locator = _load(str(holder.get("locator_json", "")))
    path = mask_values(_path_of(locator))
    source = str(holder.get("source") or (row.get("name") if table == "source" else "") or "-")
    if path:
        start = locator.get("line")
        where = f"{path}:{start + line - 1 if isinstance(start, int) else line}"
    else:
        where = f"dumps/{path_of(table)}"
    return Refusal(table, item, source, where, kind)


def parents(table: str, row: dict[str, Any]) -> list[tuple[str, tuple[Any, ...]]]:
    if table == "edge":
        return [("node", (row["src"],)), ("node", (row["dst"],))]
    if table == "chunk_node":
        return [("chunk", (row["chunk_id"],)), ("node", (row["node_id"],))]
    if table == "node_concept":
        return [("node", (row["node_id"],)), ("concept", (row["concept"],))]
    if table == "concept_rel":
        return [("concept", (row["src"],)), ("concept", (row["dst"],))]
    if table == "term":
        return [("concept", (row["concept"],))]
    if table in ("evidence", "review"):
        try:
            return [parse_row_key(str(row["row_key"]))]
        except ValueError:
            return []
    return []


def refuse_rows(
    rows: Rows, stored: Rows, others: Mapping[tuple[str, tuple[Any, ...]], Refusal] | None = None,
    kept: dict[tuple[str, tuple[Any, ...]], Refusal] | None = None,
) -> tuple[Rows, tuple[Refusal, ...]]:
    """Rows safe to write: a row bringing in a new value keeps its stored version or is left out.

    `others` are changed rows that are refused for another reason; they are treated the same way.

    A value already on disk is not deleted here (check reports it); it only may not spread. In a new or changed row, a text that a
    tool took from an original is masked first (`cleaned`), and the row is no refusal; `kept` gets those rows.
    """
    rows = cleaned(rows, stored, kept)
    after = rows.unlike(stored)  # a row that is taken out of here is as it was stored
    refusals: list[Refusal] = []
    bad: list[tuple[str, tuple[Any, ...]]] = []
    for (table, pk), (old, row) in after.items():
        if row is None:
            continue
        if others and (table, pk) in others:
            refusals.append(others[(table, pk)])
            bad.append((table, pk))
            continue
        for column in every_column(table):
            new = column_values(row, column, table)
            if new and old:
                known = {v for v, _, _ in column_values(old, column, table)}
                new = [hit for hit in new if hit[0] not in known]
            if new:
                _, kind, line = new[0]
                refusals.append(describe(rows, table, row, line, kind))
                bad.append((table, pk))
                break
    if not bad:
        return rows, ()

    # A row and its evidence stay as they were together: a review judged both.
    targets: set[str] = set()
    for table, pk in bad:
        _, row = after.pop((table, pk), (None, None))
        if table == "evidence":
            target_table, target_pk = parse_row_key(str(pk[0]))
            after.pop((target_table, target_pk), None)
            targets.add(format_row_key(target_table, target_pk))
        elif table in REVIEWABLE_TABLES:
            targets.add(format_row_key(table, pk))
    after = {(table, pk): both for (table, pk), both in after.items() if table != "evidence" or pk[0] not in targets}

    def there(table: str, pk: tuple[Any, ...]) -> bool:
        return after[(table, pk)][1] is not None if (table, pk) in after else stored.get(table, pk) is not None

    changed = True
    while changed:
        changed = False
        for (table, pk), (old, row) in list(after.items()):
            if old is None and row is not None and not all(there(*parent) for parent in parents(table, row)):
                del after[(table, pk)]
                changed = True
    return with_differences(stored, after), tuple(refusals)


def stored_values(
    rows: Rows, held: Iterable[tuple[str, dict[str, list[dict[str, Any]]]]] = (), digits: Mapping[str, int] | None = None,
) -> list[str]:
    """Locations (never values) of sensitive values already present in dump rows. `held`: rows in deletions. `digits`: how finely the files
    of a table are divided, where they are."""
    digits = digits or {}
    places = [
        f"dumps/{path_of(file_of_row('deleted_row', {'row_key': key}, digits.get('deleted_row', 0)))}, deletion of {mask_values(key)}: {table}.{column} ({hits[0][1]})"
        for key, tables in held for table, items in tables.items() for row in items
        for column in every_column(table) if (hits := column_values(row, column, table))
    ]
    for table in TABLE_ORDER:
        lines: Counter[str] = Counter()
        for row in rows.table(table):
            lines[file := path_of(file_of_row(table, row, digits.get(table, 0)))] += 1
            for column in every_column(table):
                hits = column_values(row, column, table)
                if hits:
                    _, kind, line = hits[0]
                    found = describe(rows, table, row, line, kind)
                    places.append(
                        f"dumps/{file}:{lines[file]} {column} ({kind}) source={found.source} at {found.where}"
                    )
                    break
    return places
