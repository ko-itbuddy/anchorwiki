"""The `[own_reader]` table in `kb.toml`: `<source> = "<program and why>"`. Comments and other settings stay as they are."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.vcs.inside import refuse_kb_link


def _toml_key(key: str) -> str:
    if key and all(ch.isascii() and (ch.isalnum() or ch in "_-") for ch in key):
        return key
    return json.dumps(key, ensure_ascii=False)


def _read(text: str) -> object:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _table_span(lines: Sequence[str], head: int) -> int:
    """First line after the `[own_reader]` table header (next table header or EOF)."""
    for idx in range(head + 1, len(lines)):
        if lines[idx].lstrip().startswith("["):
            return idx
    return len(lines)


def write_own_reader(kb_dir: Path, readers: Mapping[str, str]) -> None:
    """Rewrites `[own_reader]` in `kb.toml`, keeping comments and all other tables intact.

    Raises ValueError if `[own_reader]` contains comments or cannot be rewritten cleanly.
    """
    refuse_kb_link(kb_dir, "kb.toml")
    path = kb_dir / "kb.toml"
    text = path.read_text(encoding="utf-8")
    before = tomllib.loads(text)
    cleaned = {str(k): str(v).strip() for k, v in readers.items()}
    for source, reason in cleaned.items():
        if not source.strip() or not reason:
            raise ValueError("source name and reason must both be non-empty")
    wanted = dict(before)
    if cleaned:
        wanted["own_reader"] = cleaned
    else:
        wanted.pop("own_reader", None)

    block = ""
    if cleaned:
        rows = [f"{_toml_key(k)} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in sorted(cleaned.items())]
        block = "".join(["[own_reader]\n", *rows])

    lines = text.splitlines(keepends=True)
    head = next((n for n, line in enumerate(lines) if line.split("#")[0].strip() == "[own_reader]"), None)
    if head is None:
        new = f"{text.rstrip()}\n\n{block}" if block else text
    else:
        end = _table_span(lines, head)
        if any("#" in line for line in lines[head:end]):
            raise ValueError(f"{path}: [own_reader] contains comments this command does not change; edit it by hand")
        tail = lines[end:]
        if block:
            sep = "\n" if tail and not block.endswith("\n\n") else ""
            new = "".join([*lines[:head], block, sep, *tail])
        else:
            before_part = "".join(lines[:head]).rstrip("\n")
            after_part = "".join(tail).lstrip("\n")
            new = f"{before_part}\n\n{after_part}" if before_part and after_part else (before_part or after_part) + "\n"
    if _read(new) != wanted:
        raise ValueError(f"{path}: [own_reader] is written in a form this command does not change; edit it by hand")
    replace_file(path, new)
