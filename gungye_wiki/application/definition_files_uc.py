"""Which files of a repository define tables, told from their names alone, and the folders that hold them."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from gungye_wiki.application.db_kb_uc import SqlFiles

_SHOWN = 5


@dataclass(frozen=True)
class Found:
    count: int
    folders: tuple[str, ...]  # the shortest ones that hold the files; "." is the top
    more: int  # folders that are not named


@dataclass(frozen=True)
class DefinitionFiles:
    sql: Found
    migrations: Found  # of Laravel


def _found(files: list[str]) -> Found:
    held = {path.rpartition("/")[0] for path in files}

    def below_another(folder: str) -> bool:
        parts = folder.split("/") if folder else []
        return any("/".join(parts[:end]) in held for end in range(len(parts)))

    top = sorted(folder or "." for folder in held if not below_another(folder))
    return Found(len(files), tuple(top[:_SHOWN]), len(top[_SHOWN:]))


def definition_files(files: Iterable[str]) -> DefinitionFiles:
    """`files`: paths inside a source. What counts is what the reader of the definitions would open.

    The SQL files of a wiki inside the source hold its rows and define no table of the project."""
    files = list(files)
    wikis = [path.removesuffix("kb.toml") for path in files if path == "kb.toml" or path.endswith("/kb.toml")]
    rows_of_wikis = tuple(folder + "dumps/" for folder in wikis)
    language = SqlFiles().language
    by_language: dict[str, list[str]] = {"sql": [], "migration": []}
    for path in files:
        if not path.startswith(rows_of_wikis) and (kind := language(path)) in by_language:
            by_language[kind].append(path)
    return DefinitionFiles(_found(by_language["sql"]), _found(by_language["migration"]))
