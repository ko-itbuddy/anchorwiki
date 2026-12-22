"""Source files read once per command.

Uses the memory of `git_facts`: nothing is kept outside `command_scope()`, and loading a KB
or fetching drops it. A command therefore sees one state of each file, however many evidence
rows point into it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.git_facts import once


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def read_text(path: Path) -> str:
    return once(("file", str(path)), lambda: path.read_text(encoding="utf-8"))


def text_sha256(text: str) -> str:
    """`sha256_text` of a whole file, remembered."""
    return once(("file_sha256", text), lambda: sha256_text(text))


def read_json(path: Path) -> Any:
    return once(("file_json", str(path)), lambda: json.loads(read_text(path)))


def files_under(base: Path, *patterns: str) -> tuple[Path, ...]:
    """The file itself, or every file below the folder, one pattern after the other."""

    def walk() -> tuple[Path, ...]:
        found = [base] if base.is_file() else [p for pattern in patterns for p in sorted(base.rglob(pattern))]
        return tuple(p for p in found if p.is_file())

    return once(("files", str(base), patterns), walk)
