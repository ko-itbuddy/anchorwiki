"""Which files a reader gets after several SELECTs, how their code is shortened for that, and what the reader is asked."""

from __future__ import annotations

import ast
from collections.abc import Collection, Sequence
from typing import TypeVar

MOST_FILES = 35  # candidates that one question hands to readers
_LONG = 3  # lines of a body above which a function that no row names loses its middle
_FILE = TypeVar("_FILE")

ASK = """Question: {question}
Below stand files of one program: `=== number path`, sentences of the wiki about the file, then its code behind `|`
(imports and blank lines left out; `... N lines` = the middle of a function that the search did not name).
Give every file a mark for its part in the job that the question asks about. Judge by the code of the file, never by
its name, and judge every file as if it were the only one that you had.
3 = this file does the job, or the main part of it.
2 = code in this file does a part of the job: it decides, computes, checks, writes, reads or shows something that the
question names, even if only in a few lines.
1 = it only calls the code that does it, only passes values on, or only holds something near the subject.
0 = it has nothing to do with it.
Answer with one line `number:mark number:mark ...` for every file of this part, and nothing else.
"""


def candidates(lists: Sequence[Sequence[_FILE]], most: int = MOST_FILES) -> list[_FILE]:
    """Files that every list names come first, then the others, one from each list in turn."""
    if not lists or most <= 0:
        return []
    out: list[_FILE] = []
    seen: set[_FILE] = set()
    if len(lists) > 1:
        others = [set(other) for other in lists[1:]]
        for item in lists[0]:
            if item not in seen and all(item in other for other in others):
                seen.add(item)
                out.append(item)
                if len(out) >= most:
                    return out
    active = [iter(one) for one in lists if one]
    while active and len(out) < most:
        next_active = []
        for it in active:
            try:
                candidate = next(it)
            except StopIteration:
                continue
            next_active.append(it)
            if candidate not in seen:
                seen.add(candidate)
                out.append(candidate)
                if len(out) >= most:
                    return out
        active = next_active
    return out


def cap_utf8(text: str, limit: int, note: str = "\n| ... shortened to byte limit") -> str:
    """Trim `text` so its UTF-8 byte length stays within `limit` without breaking characters."""
    if limit <= 0:
        return ""
    raw = text.encode("utf-8", "surrogateescape")
    if len(raw) <= limit:
        return text
    note_raw = note.encode("utf-8", "surrogateescape")
    if len(note_raw) >= limit:
        return note_raw[:limit].decode("utf-8", "surrogateescape")[:limit]
    keep_bytes = limit - len(note_raw)
    cut = raw[:keep_bytes]
    # Trim at a line boundary when possible so the reader receives whole lines.
    if (nl := cut.rfind(b"\n")) > 0:
        cut = cut[:nl]
    while cut:
        try:
            return cut.decode("utf-8", "surrogateescape") + note
        except UnicodeDecodeError:
            cut = cut[:-1]
    return note.lstrip("\n")


def _strip_import_spans(line: str, spans: list[tuple[int, int]]) -> str:
    """Remove single-line import AST spans while keeping sibling statements on the same line."""
    raw = line.encode("utf-8")
    pieces: list[bytes] = []
    pos = 0
    for start, end in sorted(spans):
        if start < pos:
            continue
        pieces.append(raw[pos:start])
        after = end
        while after < len(raw) and raw[after : after + 1] in (b" ", b"\t"):
            after += 1
        if after < len(raw) and raw[after : after + 1] == b";":
            after += 1
            while after < len(raw) and raw[after : after + 1] in (b" ", b"\t"):
                after += 1
        pos = after
    pieces.append(raw[pos:])
    return b"".join(pieces).decode("utf-8", errors="replace")


def shorter(source: str, keep: Collection[str]) -> str:
    """Python without imports and blank lines, one space for each level of indent; a long function that `keep` does not
    name shows only its first and last lines. Anything else loses its blank lines."""
    lines = source.split("\n")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return "\n".join(line for line in lines if line.strip())
    other_lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.stmt) and not isinstance(node, (ast.Import, ast.ImportFrom)):
            other_lines.add(node.lineno)
            if not hasattr(node, "body"):
                other_lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    gone: set[int] = set()
    line_cuts: dict[int, list[tuple[int, int]]] = {}
    said: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            end_line = node.end_lineno or node.lineno
            span_lines = range(node.lineno, end_line + 1)
            if not other_lines.intersection(span_lines):
                gone.update(span_lines)
            elif node.lineno == end_line and node.end_col_offset is not None:
                line_cuts.setdefault(node.lineno, []).append((node.col_offset, node.end_col_offset))
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name in keep:
            continue
        if any(isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)) for part in node.body for inner in ast.walk(part)):
            continue
        first, last = node.body[0], node.end_lineno or node.lineno
        start = first.lineno
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):  # the docstring stays
            start = (first.end_lineno or first.lineno) + 1
        if last - start + 1 <= _LONG:
            continue
        head = _LONG * 2 // 3
        cut = range(start + head, last - (_LONG - head) + 1)
        gone.update(cut)
        said[cut.start] = " " * (node.col_offset // 4 + 1) + f"... {len(cut)} lines"
    out: list[str] = []
    for number, line in enumerate(lines, 1):
        if number in said:
            out.append(said[number])
        elif number not in gone:
            if number in line_cuts:
                line = _strip_import_spans(line, line_cuts[number])
            if line.strip():
                rest = line.lstrip(" ")
                out.append(" " * ((len(line) - len(rest)) // 4) + rest.rstrip())
    return "\n".join(out)
