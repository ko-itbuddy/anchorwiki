"""Machine-local acceptance of particular comment lines."""

from __future__ import annotations

import io
import os
import stat
import tokenize
from collections import defaultdict
from collections.abc import Iterable
from contextlib import ExitStack
from pathlib import Path

from kagkit.adapters.route_map.syntax import MissingParsers, ParseFailed, parse
from kagkit.adapters.system.kind import system_name
from kagkit.adapters.system.owner import belongs_to_me, files_have_owners
from kagkit.adapters.vcs.trust import settings_dir
from kagkit.domain._rust_accel import sha256_text
from kagkit.domain.redaction import Refusal
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.signs import is_hex

STORE_NAME = "accepted-comment-lines.txt"
_GRAMMAR = {".java": "java", ".cs": "csharp", ".php": "php", ".js": "typescript", ".ts": "typescript",
            ".jsx": "tsx", ".tsx": "tsx", ".html": "html"}
Spans = dict[int, list[tuple[int, int]]]


def _store_parts(kb_dir: str | Path) -> tuple[Path, tuple[str, str, str]]:
    folder = sha256_text(os.path.normcase(str(Path(kb_dir).resolve())))
    return _settings_path(), ("line-acceptances", folder, STORE_NAME)


def _check_type(found: os.stat_result, directory: bool) -> None:
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(found.st_mode) or getattr(found, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise OSError("unsafe comment acceptance path")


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


def _checked_directory(path: Path, *, create: bool) -> os.stat_result:
    try:
        found = path.lstat()
    except FileNotFoundError:
        if not create:
            raise
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
        found = path.lstat()
    _check_type(found, directory=True)
    return found


def _check_realpath(path: Path) -> None:
    if Path(os.path.realpath(path)) != Path(os.path.abspath(path)):
        raise OSError("unsafe comment acceptance path")


def _open_store_at(anchor: Path, folders: tuple[str, ...], name: str, flags: int, *, append: bool) -> int:
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent = os.open(anchor, directory_flags)
        stack.callback(os.close, parent)
        for part in folders:
            try:
                child = os.open(part, directory_flags, dir_fd=parent)
            except FileNotFoundError:
                if not append:
                    raise
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                child = os.open(part, directory_flags, dir_fd=parent)
            parent = child
            stack.callback(os.close, parent)
        _check_owner(os.fstat(parent))
        return os.open(name, flags, 0o600, dir_fd=parent)


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _open_path_file(path: Path, flags: int, *, append: bool) -> tuple[int, os.stat_result | None]:
    try:
        before = path.lstat()
    except FileNotFoundError:
        if not append:
            raise
        _check_realpath(path)
        try:
            return os.open(path, flags | os.O_EXCL, 0o600), None
        except FileExistsError:
            before = path.lstat()
    _check_type(before, directory=False)
    _check_realpath(path)
    return os.open(path, flags & ~os.O_CREAT, 0o600), before


def _open_store_by_path(anchor: Path, folders: tuple[str, ...], name: str, flags: int, *, append: bool) -> int:
    parent = anchor
    info = _checked_directory(parent, create=False)
    directories = [(parent, _identity(info))]
    for part in folders:
        parent /= part
        info = _checked_directory(parent, create=append)
        directories.append((parent, _identity(info)))
    _check_owner(info)
    path = parent / name
    fd, before = _open_path_file(path, flags, append=append)
    created = before is None
    after = None
    try:
        after = os.fstat(fd)
        for directory, original in directories:
            current = directory.lstat()
            _check_type(current, directory=True)
            if _identity(current) != original:
                raise OSError("comment acceptance path changed while opening it")
        _check_realpath(path)
        current = path.lstat()
        _check_type(current, directory=False)
        if _identity(current) != _identity(after) or (before is not None and _identity(before) != _identity(after)):
            raise OSError("comment acceptance path changed while opening it")
    except OSError:
        os.close(fd)
        if created and after is not None:
            try:
                if _identity(path.lstat()) == _identity(after):
                    path.unlink()
            except OSError:
                pass
        raise
    return fd


def _open_store(kb_dir: str | Path, *, append: bool = False) -> int:
    root, (acceptances, folder, name) = _store_parts(kb_dir)
    anchor = Path(root.anchor)
    folders = (*root.parts[1:], acceptances, folder)
    no_follow = getattr(os, "O_NOFOLLOW", 0)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT if append else os.O_RDONLY
    flags |= no_follow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    if no_follow and getattr(os, "O_DIRECTORY", 0) and os.open in os.supports_dir_fd and os.mkdir in os.supports_dir_fd:
        fd = _open_store_at(anchor, folders, name, flags, append=append)
    else:
        fd = _open_store_by_path(anchor, folders, name, flags, append=append)
    try:
        info = os.fstat(fd)
        _check_type(info, directory=False)
        _check_owner(info)
    except OSError:
        os.close(fd)
        raise
    return fd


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
