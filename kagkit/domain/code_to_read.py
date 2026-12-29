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
    every = [f for f in lists[0] if all(f in other for other in lists[1:])] if len(lists) > 1 else []
    turns = [one[i] for i in range(max(map(len, lists), default=0)) for one in lists if i < len(one)]
    return list(dict.fromkeys([*every, *turns]))[:most]


def shorter(source: str, keep: Collection[str]) -> str:
    """Python without imports and blank lines, one space for each level of indent; a long function that `keep` does not
    name shows only its first and last lines. Anything else loses its blank lines."""
    lines = source.split("\n")
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return "\n".join(line for line in lines if line.strip())
    gone: set[int] = set()
    said: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            gone.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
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
        elif number not in gone and line.strip():
            rest = line.lstrip(" ")
            out.append(" " * ((len(line) - len(rest)) // 4) + rest.rstrip())
    return "\n".join(out)
