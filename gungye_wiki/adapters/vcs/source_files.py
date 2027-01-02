"""Source files read once per command.

Uses the memory of `git_facts`: nothing is kept outside `command_scope()`, and loading a KB
or fetching drops it. A command therefore sees one state of each file, however many evidence
rows point into it.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system import names_here
from gungye_wiki.adapters.vcs.git_facts import once
from gungye_wiki.adapters.doc_formats import extract_document_text, normalize_text_doc
from gungye_wiki.adapters.vcs.inside import inside
from gungye_wiki.domain.doc_formats import is_binary_doc, is_extra_doc
from gungye_wiki.domain.not_seen import handed_on, only_open


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def read_text(path: Path, opens: bool = False) -> str:
    """The text of a file of a source on this disk. ClosedByName when its name, or that of the file a link leads to, says that nobody may read it."""
    names = str(path), str(path.resolve())
    only_open(*names, opens=opens)
    names_here.refuse(path)
    return handed_on(once(("file", str(path)), lambda: path.read_text(encoding="utf-8")), *names)


def read_text_limited(path: Path, most_bytes: int, opens: bool = False) -> str | None:
    """Read at most `most_bytes` UTF-8 bytes from a file on disk; None when the file exceeds that limit."""
    names = str(path), str(path.resolve())
    only_open(*names, opens=opens)
    names_here.refuse(path)

    def _load() -> str | None:
        with path.open("rb") as fh:
            raw = fh.read(most_bytes + 1)
        return None if len(raw) > most_bytes else raw.decode("utf-8")

    text = once(("file_limited", str(path), most_bytes), _load)
    return None if text is None else handed_on(text, *names)


def read_bytes(path: Path, opens: bool = False) -> bytes:
    """The raw bytes of a file of a source on this disk with the same name and link guards as `read_text`."""
    names = str(path), str(path.resolve())
    only_open(*names, opens=opens)
    names_here.refuse(path)
    return handed_on(once(("file_bytes", str(path)), lambda: path.read_bytes()), *names)


def doc_text(name: str, data: bytes) -> str:
    """The Markdown text of the bytes of a document: the only way a document becomes text, today's file and an
    old version in git alike. ValueError when they cannot be read."""
    if is_binary_doc(name):
        return extract_document_text(name, data)
    text = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    return normalize_text_doc(name, text) if is_extra_doc(name) else text


def read_doc_text(path: Path, opens: bool = False) -> str:
    """Read a document file, extracting Markdown text for supported education and office formats."""
    return doc_text(path.name, read_bytes(path, opens))


def text_sha256(text: str) -> str:
    """`sha256_text` of a whole file, remembered."""
    return once(("file_sha256", text), lambda: sha256_text(text))


def with_text(files: Sequence[Path], sha256: str) -> list[Path]:
    """Those of these files whose text has this hash. A file that cannot be read is none of them."""

    def by_hash() -> dict[str, list[Path]]:
        found: dict[str, list[Path]] = {}
        for file in files:
            try:
                found.setdefault(text_sha256(read_text(file)), []).append(file)
            except (OSError, ValueError):
                continue
        return found

    return once(("files_by_hash", *map(str, files)), by_hash).get(sha256, [])


def read_json(path: Path) -> Any:
    return once(("file_json", str(path)), lambda: json.loads(read_text(path)))


STATE_LIMIT = 64_000_000


def content_state(*places: Path) -> str | None:
    """Hash of every file at or below `places`. Always read from disk, never remembered.

    None when something cannot be read, when there is a link (what is behind it may lie outside,
    or change without a change here), or when reading it all would cost more than it saves.
    """
    try:
        return _content_state(places)
    except OSError:
        return None


def _unreadable(error: OSError) -> None:
    raise error


def _content_state(places: tuple[Path, ...]) -> str | None:
    h = hashlib.sha256()
    size = 0
    for place in places:
        h.update(b"place\0")
        found = [place] if place.is_file() else []
        # A place that does not exist is a state of its own; one that cannot be listed is not.
        for folder, below, names in os.walk(place, onerror=_unreadable) if place.is_dir() else ():
            if any(is_link(Path(folder, name)) for name in (*below, *names)):
                return None
            below[:] = [d for d in below if d != ".git"]
            found += [Path(folder, name) for name in names if name != ".git"]
        for path in sorted(found):
            if path.is_file():
                size += path.stat().st_size
                if size > STATE_LIMIT:
                    return None
                h.update(path.relative_to(place).as_posix().encode("utf-8", "surrogateescape") + b"\0")
                h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def files_under(base: Path, *patterns: str) -> tuple[Path, ...]:
    """The file itself, or every file below the folder, one pattern after the other."""

    def walk() -> tuple[Path, ...]:
        found = [base] if base.is_file() else [p for pattern in patterns for p in sorted(inside(base, base.rglob(pattern)))]
        return tuple(p for p in found if p.is_file())

    return once(("files", str(base), patterns), walk)
