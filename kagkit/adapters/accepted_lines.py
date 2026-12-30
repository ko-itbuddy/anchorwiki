"""Machine-local acceptance of particular comment lines."""

from __future__ import annotations

import io
import os
import re
import stat
import tokenize
from collections import defaultdict
from collections.abc import Iterable
from contextlib import ExitStack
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


def _store_parts(kb_dir: str | Path) -> tuple[Path, tuple[str, str, str]]:
    folder = sha256_text(os.path.normcase(str(Path(kb_dir).resolve())))
    return settings_dir(), ("line-acceptances", folder, STORE_NAME)


def _check_type(found: os.stat_result, directory: bool) -> None:
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(found.st_mode) or getattr(found, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("unsafe comment acceptance path")


def _checked_directory(path: Path, *, create: bool, parents: bool = False) -> None:
    try:
        found = path.lstat()
    except FileNotFoundError:
        if not create:
            raise
        try:
            path.mkdir(mode=0o700, parents=parents)
        except FileExistsError:
            pass
        found = path.lstat()
    _check_type(found, directory=True)


def _open_store(kb_dir: str | Path, *, append: bool = False) -> int:
    root, (*folders, name) = _store_parts(kb_dir)
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT if append else os.O_RDONLY
    flags |= no_follow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    _checked_directory(root, create=append, parents=True)
    with ExitStack() as stack:
        if no_follow and os.open in os.supports_dir_fd and os.mkdir in os.supports_dir_fd:
            directory_flags = os.O_RDONLY | os.O_DIRECTORY | no_follow
            parent = os.open(root, directory_flags)
            stack.callback(os.close, parent)
            for part in folders:
                if append:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=parent)
                    except FileExistsError:
                        pass
                parent = os.open(part, directory_flags, dir_fd=parent)
                stack.callback(os.close, parent)
            fd = os.open(name, flags, 0o600, dir_fd=parent)
        else:
            for part in folders:
                root /= part
                _checked_directory(root, create=append)
            path = root / name
            try:
                _check_type(path.lstat(), directory=False)
            except FileNotFoundError:
                if not append:
                    raise
            fd = os.open(path, flags, 0o600)
    try:
        _check_type(os.fstat(fd), directory=False)
    except OSError:
        os.close(fd)
        raise
    return fd


def read_accepted(kb_dir: str | Path) -> frozenset[str]:
    try:
        with os.fdopen(_open_store(kb_dir), encoding="ascii", errors="replace") as stream:
            lines = (line.removesuffix("\n") for line in stream)
            return frozenset(line for line in lines if _DIGEST.fullmatch(line))
    except OSError:
        return frozenset()


def remember_line(kb_dir: str | Path, digest: str) -> None:
    if not _DIGEST.fullmatch(digest):
        raise ValueError("invalid comment digest")
    with os.fdopen(_open_store(kb_dir, append=True), "ab", buffering=0) as stream:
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
