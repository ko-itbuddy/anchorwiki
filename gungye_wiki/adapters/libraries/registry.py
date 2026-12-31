"""The list of known libraries, and what the readers declare that they read.

A reader module says in `READS` which libraries it reads: language -> names as the list writes them.
"""

from __future__ import annotations

import functools
import importlib
import pkgutil
import tomllib
from pathlib import Path

from gungye_wiki.adapters import route_map, table_access
from gungye_wiki.domain.libraries import Library

LIST = Path(__file__).with_name("known.toml")


@functools.cache
def known() -> tuple[Library, ...]:
    found = []
    for eco, kinds in tomllib.loads(LIST.read_text(encoding="utf-8")).items():
        for does, names in kinds.items():
            for name, given in names.items():
                code, manifest = (given.get("code", ()), given.get("manifest", ())) if isinstance(given, dict) else (given, given)
                found.append(Library(name, eco, does, tuple(code), tuple(manifest)))
    return tuple(found)


@functools.cache
def declared() -> dict[str, frozenset[str]]:
    """language -> everything that some reader module declares."""
    found: dict[str, set[str]] = {}
    for package in (route_map, table_access):
        for info in pkgutil.iter_modules(package.__path__):
            try:
                module = importlib.import_module(f"{package.__name__}.{info.name}")
            except ModuleNotFoundError as exc:
                top = (exc.name or "").split(".", 1)[0]
                if top != "sqlglot" and top != "tree_sitter" and not top.startswith("tree_sitter_"):
                    raise
                continue
            for eco, names in getattr(module, "READS", {}).items():
                found.setdefault(eco, set()).update(names)
    return {eco: frozenset(names) for eco, names in found.items()}
