"""The columns in `kb.toml` whose value is followed: `[values] follow = [...]`. Comments and other settings stay as they are."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Sequence
from pathlib import Path

from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.vcs.inside import refuse_kb_link


def write_follow(kb_dir: Path, columns: Sequence[str]) -> None:
    """Raises ValueError when the list is written in a form that this command does not change."""
    refuse_kb_link(kb_dir, "kb.toml")
    path = kb_dir / "kb.toml"
    text = path.read_text(encoding="utf-8")
    before = tomllib.loads(text)
    wanted = {**before, "values": {**before.get("values", {}), "follow": list(columns)}}
    written = "".join(["follow = [\n", *(f"  {json.dumps(c, ensure_ascii=False)},\n" for c in columns), "]\n"])
    lines = text.splitlines(keepends=True)
    head = next((n for n, line in enumerate(lines) if line.split("#")[0].strip() == "[values]"), None)
    if head is None:
        new = f"{text.rstrip()}\n\n[values]\n{written}"
    else:
        start, end = _list_at(lines, head)
        new = "".join([*lines[:head], lines[head].rstrip() + "\n", *lines[head + 1:start], written, *lines[end:]])
    if _read(new) != wanted:
        raise ValueError(f"{path}: [values] is written in a form this command does not change; add {columns[-1]!r} to follow by hand")
    replace_file(path, new)


def _read(text: str) -> object:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def _list_at(lines: Sequence[str], head: int) -> tuple[int, int]:
    """The lines of `follow = [...]` below the head of the table; two equal numbers: there is none yet. A list with a comment in it is not
    found, so that the comment is never lost."""
    for start in range(head + 1, len(lines)):
        if lines[start].lstrip().startswith("["):
            break
        if lines[start].partition("=")[0].strip() != "follow":
            continue
        for end in range(start + 1, len(lines) + 1):
            if _read("".join(lines[start:end])) is not None:
                return (start, end) if not any("#" in line for line in lines[start:end]) else (head + 1, head + 1)
    return head + 1, head + 1
