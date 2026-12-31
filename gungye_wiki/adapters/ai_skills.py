"""The skills, rules and agents that AI tools load everywhere on this computer and in given projects, by name. Only names of files are read.

What only another project has is not found. A skill of a plugin that is switched off counts as there: which ones are on stands in several settings.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.vcs.trust import only_mine

_SKILL = "SKILL.md"
_SKILLS = f"skills/*/{_SKILL}"
# The folder of a tool in the home folder or in a project, the variable that names another one, and what is loaded from it.
_TOOLS = (
    (".claude", "CLAUDE_CONFIG_DIR", (_SKILLS, "rules/**/*.md", "agents/**/*.md", "commands/**/*.md", "CLAUDE.md", f"plugins/cache/*/*/*/{_SKILLS}")),
    (".agents", "", (_SKILLS, "rules/*.md", "agents/*.md", "AGENTS.md")),
    (".codex", "CODEX_HOME", (_SKILLS, f"skills/.system/*/{_SKILL}", "AGENTS.md", f"plugins/cache/*/*/*/{_SKILLS}")),
    (".gemini", "", (_SKILLS, "GEMINI.md", f"extensions/*/{_SKILLS}", f"antigravity*/{_SKILLS}", f"config/{_SKILLS}", f"config/plugins/*/{_SKILLS}")),
)
_OF_A_PROJECT = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")


@dataclass(frozen=True)
class Loaded:
    names: frozenset[str]
    places: tuple[Path, ...]  # the folders of tools in the home folder that had some
    projects: tuple[Path, ...]  # those that were looked at


def loaded_by_ai_tools(inside: Iterable[Path], home: Path | None = None) -> Loaded:
    """What the tools load everywhere, and in the projects that these files or folders lie in."""
    home = (home or Path.home()).resolve()
    everywhere = {folder: names for folder, patterns in _of_the_home(home) if (names := _names(folder, patterns))}
    projects = tuple(dict.fromkeys(project for place in inside if (project := _project_of(place.resolve(), home))))
    of_projects = [_names(project, _OF_A_PROJECT) | _names(project / folder, patterns) for project in projects for folder, _, patterns in _TOOLS]
    return Loaded(frozenset().union(*everywhere.values(), *of_projects), tuple(everywhere), projects)


def _names(folder: Path, patterns: Iterable[str]) -> set[str]:
    """A link to nothing loads nothing."""
    return {one.parent.name if one.name == _SKILL else one.stem for pattern in patterns for one in folder.glob(pattern) if one.is_file()}


def _of_the_home(home: Path) -> Iterator[tuple[Path, tuple[str, ...]]]:
    for folder, variable, patterns in _TOOLS:
        yield home / folder, patterns
        if variable and (elsewhere := os.environ.get(variable)):
            yield Path(elsewhere), patterns


def _project_of(place: Path, home: Path) -> Path | None:
    """The repository that it lies in, else the folder that holds the folder of a tool with it."""
    around = [folder for folder in (place, *place.parents) if folder not in (home, *home.parents)]
    tools = {folder for folder, _, _ in _TOOLS}
    return next((folder for folder in around if (folder / ".git").exists()), None) or next((one.parent for one in around if one.name in tools), None)


@dataclass(frozen=True)
class SkillSource:
    name: str
    path: Path
    owner: Path
    shared: bool


def skill_sources(place: Path, home: Path | None = None) -> tuple[SkillSource, ...]:
    """Only writable source namespaces. Installed plugins and projected copies are outside them."""
    home = (home or Path.home()).resolve()
    shared = home / ".config" / "skillshare"
    project = _project_of(place.resolve(), home)
    roots = [(shared, "skills", _SKILL, True)]
    if project:
        roots.extend(((project, "agent-src/skills", "skill.src.md", False),
                      (project, "skills", _SKILL, False), (project, ".agents/skills", _SKILL, False)))
    found = []
    for owner, folder, filename, is_shared in roots:
        base = owner / folder
        for path in sorted(base.glob(f"*/{filename}")):
            if not _owned_skill(path, owner):
                continue
            found.append(SkillSource(path.parent.name, path, owner, is_shared))
    return tuple(found)


def _owned_skill(path: Path, owner: Path) -> bool:
    if ("plugins", "cache") in zip(path.parts, path.parts[1:]):
        return False
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            return False
        for parent in path.parents:
            if not only_mine(parent):
                return False
            if parent == owner:
                return only_mine(path)
            if (parent / ".git").exists():
                return False
    except (OSError, RuntimeError):
        return False
    return False


def rule_sources(place: Path, home: Path | None = None) -> tuple[Path, ...]:
    """Regular project and home rule files, for read-only audits."""
    home = (home or Path.home()).resolve()
    rules = (".agents/rules/*.md", ".claude/rules/**/*.md")
    candidates = {path for pattern in (*rules, ".claude/CLAUDE.md", ".codex/AGENTS.md", ".gemini/GEMINI.md")
                  for path in home.glob(pattern)}
    here = place.resolve()
    project = _project_of(here, home) or (here if here.is_dir() else here.parent)
    if project != home:
        candidates.update(path for pattern in (*_OF_A_PROJECT, *rules) for path in project.glob(pattern))
    found = []
    for path in sorted(candidates):
        try:
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_size <= 256_000 and path.resolve() == path:
                found.append(path)
        except (OSError, RuntimeError):
            continue
    return tuple(found)
