"""Machine-local acceptance of particular comment lines."""

from __future__ import annotations

import io
import os
import tokenize
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from gungye_wiki.adapters.route_map.syntax import MissingParsers, ParseFailed, parse
from gungye_wiki.adapters.system.kind import system_name
from gungye_wiki.adapters.system.owner import belongs_to_me, files_have_owners
from gungye_wiki.adapters.system.pinned_file import open_pinned_file
from gungye_wiki.adapters.vcs.trust import settings_dir
from gungye_wiki.domain.redaction import Refusal
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.signs import is_hex
from gungye_wiki.domain.text_hash import sha256_text

STORE_NAME = "accepted-comment-lines.txt"
_GRAMMAR = {".java": "java", ".cs": "csharp", ".php": "php", ".js": "typescript", ".ts": "typescript",
            ".jsx": "tsx", ".tsx": "tsx", ".html": "html"}
Spans = dict[int, list[tuple[int, int]]]


def _store_parts(kb_dir: str | Path) -> tuple[Path, tuple[str, str, str]]:
    folder = sha256_text(os.path.normcase(str(Path(kb_dir).resolve())))
    return _settings_path(), ("line-acceptances", folder, STORE_NAME)


def _settings_path() -> Path:
    path = settings_dir().absolute()
    if path.anchor == "/" and path.parts[1:2] in {("var",), ("tmp",), ("etc",)} and system_name() == "Darwin":
        if Path("/", path.parts[1]).lstat().st_uid == 0:
            path = Path("/private", *path.parts[1:])
    if ".." in path.parts:
        raise OSError("unsafe comment acceptance path")
    return path


def _check_owner(found: os.stat_result) -> None:
    if files_have_owners() and not belongs_to_me(found, 0o022):
        raise OSError("unsafe comment acceptance ownership or permissions")


def _open_store(kb_dir: str | Path, *, append: bool = False) -> int:
    root, (acceptances, folder, name) = _store_parts(kb_dir)
    anchor = Path(root.anchor)
    folders = (*root.parts[1:], acceptances, folder)
    return open_pinned_file(anchor, folders, name, append=append, check_owner=_check_owner)


def read_accepted(kb_dir: str | Path) -> frozenset[str]:
    try:
        with os.fdopen(_open_store(kb_dir), encoding="ascii", errors="replace") as stream:
            lines = (line.removesuffix("\n") for line in stream)
            return frozenset(line for line in lines if is_hex(line, 64))
    except OSError:
        return frozenset()


def remember_line(kb_dir: str | Path, digest: str) -> None:
    if not is_hex(digest, 64):
        raise ValueError("invalid comment digest")
    with os.fdopen(_open_store(kb_dir, append=True), "ab", buffering=0) as stream:
        stream.write((digest + "\n").encode("ascii"))


def advice(refused: Iterable[Refusal], kb_dir: str) -> Iterable[str]:
    named = dict.fromkeys(f"{item.source}:{item.where}" for item in refused if item.accept_line)
    for line in named:
        yield f"gye trust --accept-line {quoted(line)} --kb {quoted(kb_dir)}{in_powershell(line, kb_dir)}"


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
