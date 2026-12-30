"""Machine-local acceptance of particular comment lines."""

from __future__ import annotations

import io
import os
import re
import tokenize
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from kagkit.adapters.route_map.syntax import MissingParsers, ParseFailed, parse
from kagkit.adapters.vcs.trust import settings_dir
from kagkit.domain._rust_accel import sha256_text
from kagkit.domain.redaction import Refusal
from kagkit.domain.shell_words import in_powershell, quoted

STORE_NAME = "accepted-comment-lines.txt"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_GRAMMAR = {".java": "java", ".cs": "csharp", ".php": "php", ".js": "typescript", ".ts": "typescript",
            ".jsx": "tsx", ".tsx": "tsx", ".html": "html"}
Spans = dict[int, list[tuple[int, int]]]


def _store(kb_dir: str | Path) -> Path:
    folder = sha256_text(os.path.normcase(str(Path(kb_dir).resolve())))
    return settings_dir() / "line-acceptances" / folder / STORE_NAME


def read_accepted(kb_dir: str | Path) -> frozenset[str]:
    try:
        with _store(kb_dir).open(encoding="ascii", errors="replace") as stream:
            lines = (line.removesuffix("\n") for line in stream)
            return frozenset(line for line in lines if _DIGEST.fullmatch(line))
    except OSError:
        return frozenset()


def remember_line(kb_dir: str | Path, digest: str) -> None:
    if not _DIGEST.fullmatch(digest):
        raise ValueError("invalid comment digest")
    store = _store(kb_dir)
    store.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(store, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "ab", buffering=0) as stream:
        stream.write((digest + "\n").encode("ascii"))


def advice(refused: Iterable[Refusal], kb_dir: str) -> Iterable[str]:
    named = dict.fromkeys(f"{item.source}:{item.where}" for item in refused if item.accept_line)
    for line in named:
        yield f"anc trust --accept-line {quoted(line)} --kb {quoted(kb_dir)}{in_powershell(line, kb_dir)}"


def _python_comments(text: str) -> Spans:
    spans: Spans = defaultdict(list)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.ERRORTOKEN:
                return {}
            if token.type == tokenize.COMMENT:
                spans[token.start[0]].append((token.start[1], token.end[1]))
    except (SyntaxError, tokenize.TokenError):
        return {}
    return spans


def comment_spans(path: str, text: str) -> Spans:
    ending = Path(path).suffix.lower()
    if ending == ".py":
        return _python_comments(text)
    if (grammar := _GRAMMAR.get(ending)) is None:
        return {}
    try:
        stack = [parse(grammar, text)]
    except (MissingParsers, ParseFailed):
        return {}
    lines = [line.encode("utf-8") for line in text.split("\n")]
    spans: Spans = defaultdict(list)
    while stack:
        node = stack.pop()
        if node.type not in {"comment", "line_comment", "block_comment"}:
            stack.extend(node.named_children)
            continue
        first, start = node.start_point
        last, end = node.end_point
        for line in range(first, last + 1):
            a = len(lines[line][:start].decode("utf-8")) if line == first else 0
            b = len(lines[line][:end].decode("utf-8")) if line == last else len(lines[line].decode("utf-8"))
            spans[line + 1].append((a, b))
    return spans
