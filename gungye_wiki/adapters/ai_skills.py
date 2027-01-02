"""The skills, rules and agents that AI tools load everywhere on this computer and in given projects, by name. Only `holders` reads what is in a file.

What only another project has is not found. A skill of a plugin that is switched off counts as there: which ones are on stands in several settings.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.system.home_place import config_folder, user_home
from gungye_wiki.adapters.vcs.trust import only_mine
from gungye_wiki.domain.lesson_files import Lesson, named_in
from gungye_wiki.domain.lesson_page import Holding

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
# The folders of a tool that asks, the nearest first.
_OWN = {"claude": (".claude",), "codex": (".codex", ".agents"), "gemini": (".gemini", ".agents"), "agy": (".gemini", ".agents")}
# The one file in that folder of the home folder that a tool puts into every conversation.
_INSTRUCTIONS = {"claude": "CLAUDE.md", "codex": "AGENTS.md", "gemini": "GEMINI.md"}
_CODEX_READS = 32_768  # bytes of its instructions; what stands further down may never arrive
_MANAGED = ("/Library/Application Support/ClaudeCode", "/etc/claude-code", "C:/Program Files/ClaudeCode")  # of macOS, Linux and Windows
_MOST_BYTES = 256_000
# Below a folder of a tool, in the home folder or in a project: where an installer or an update puts copies and writes over them. Plugins and their
# marketplaces (`claude plugin`, `codex plugin`, `agy plugin`), extensions (`gemini extensions`), what ships with a program, what is synced from an
# account, and places for files that pass.
_INSTALLED = ("plugins", "extensions", "config/plugins", "antigravity*/plugins", "antigravity*/builtin", "skills/synced", "skills/.system",
              "skills/.trash", ".tmp", "vendor_imports")


@dataclass(frozen=True)
class Loaded:
    names: frozenset[str]
    places: tuple[Path, ...]  # the folders of tools in the home folder that had some
    projects: tuple[Path, ...]  # those that were looked at


def loaded_by_ai_tools(inside: Iterable[Path], home: Path | None = None) -> Loaded:
    """What the tools load everywhere, and in the projects that these files or folders lie in."""
    home = (home or user_home()).resolve()
    everywhere = {folder: names for folder, patterns in _of_the_home(home) if (names := _names(folder, patterns))}
    projects = tuple(dict.fromkeys(project for place in inside if (project := _project_of(place.resolve(), home))))
    of_projects = [_names(project, _OF_A_PROJECT) | _names(project / folder, patterns) for project in projects for folder, _, patterns in _TOOLS]
    return Loaded(frozenset().union(*everywhere.values(), *of_projects), tuple(everywhere), projects)


def _names(folder: Path, patterns: Iterable[str]) -> set[str]:
    return {name for name, _ in _files(folder, patterns)}


def _files(folder: Path, patterns: Iterable[str]) -> Iterator[tuple[str, Path]]:
    """A link to nothing loads nothing."""
    return ((one.parent.name if one.name == _SKILL else one.stem, one) for pattern in patterns for one in folder.glob(pattern) if one.is_file())


def holders(
    lessons: Collection[Lesson], agent: str, cwd: Path, places: Iterable[Path], home: Path | None = None,
) -> dict[str, tuple[Holding, ...]]:
    """Where the skill or rule that a lesson names really has its mark, by the id of the lesson. A lesson without such a file is not among them.

    `cwd` is where the session is, `places` are the files of the lessons: their projects are looked at too, to say where to read.
    A holding counts as read only where the text is surely in the conversation.
    """
    home = (home or user_home()).resolve()
    named = {one.id: (f"<!-- lesson:{one.id} -->", named_in(one.held_by)) for one in lessons if one.held_by and not one.overruled_by}
    wanted = set().union(*(names for _, names in named.values()))
    if not wanted:
        return {}
    projects = dict.fromkeys(project for place in (cwd, *places) if (project := _project_of(place.resolve(), home)))
    folders = [(own, folder, patterns, True) for (own, _, _), (folder, patterns) in _with_tool(home)]
    folders += [(own, project / own, patterns, False) for project in projects for own, _, patterns in _TOOLS]
    rank = {own: number for number, own in enumerate(_OWN.get(agent, ()))}
    used = _used_by(agent, home)
    began = os.environ.get("CLAUDE_PROJECT_DIR")  # a session opens the skills of that folder too
    starts = [cwd.resolve(), *([Path(began).resolve()] if began else [])]
    texts: dict[Path, str] = {}
    left_out = _left_out(used, starts, home, texts) if agent == "claude" and used else ()
    found: dict[str, list[Holding]] = {}
    for own, folder, patterns, of_home in sorted(folders, key=lambda one: rank.get(one[0], len(rank))):
        for name, file in _files(folder, patterns):
            key = name.casefold()
            if key not in wanted:
                continue
            skill = file.name == _SKILL
            for number, (mark, names) in named.items():
                if key not in names:
                    continue
                text = _text(file, texts)
                if mark in text:
                    always = (of_home and folder == used and _brings(text, mark) and _always(agent, folder, file, text)
                              and not _matches(file, left_out))
                    opened_by = ""
                    if skill and agent == "claude" and used:
                        called = _skill_name(name, file)
                        copies = [_text(one, texts) for one in _openable(called, used, starts, home)]
                        if copies and all(_brings(copy, mark) and not _forked(copy) for copy in copies):
                            opened_by = called.casefold()
                    found.setdefault(number, []).append(Holding(name, str(file), always, opened_by))
                elif skill and (page := next((one for one in sorted(file.parent.rglob("*.md")) if mark in _text(one, texts)), None)):
                    found.setdefault(number, []).append(Holding(name, str(page)))
    return {number: tuple(holdings) for number, holdings in found.items()}


def _left_out(used: Path, starts: Iterable[Path], home: Path, texts: dict[Path, str]) -> tuple[str, ...]:
    """The patterns of `claudeMdExcludes` in the settings of Claude Code, whose layers add up. One layer too many only shows a lesson once more."""
    above = (place / ".claude" for start in starts for place in (start, *start.parents) if place != home)
    files = [folder / name for folder in dict.fromkeys((used, *above)) for name in ("settings.json", "settings.local.json")]
    patterns: list[str] = []
    for file in (*files, *(Path(folder) / "managed-settings.json" for folder in _MANAGED)):
        try:
            listed = json.loads(_text(file, texts)).get("claudeMdExcludes")
        except (ValueError, AttributeError, RecursionError):
            continue  # no such file, or not one that says anything here
        if isinstance(listed, list):
            patterns += (one for one in listed if isinstance(one, str))
    return tuple(dict.fromkeys(widened for one in patterns for widened in _widened(one)))


def _widened(pattern: str) -> tuple[str, str]:
    """For `fnmatch`, which has no braces and wants a folder where `/**/` of a glob may stand for none. A doubt counts as left out."""
    while "}" in pattern.partition("{")[2]:
        front, _, rest = pattern.partition("{")
        pattern = f"{front}*{rest.partition('}')[2]}"
    return pattern, pattern.replace("/**/", "/")


def _matches(file: Path, patterns: Iterable[str]) -> bool:
    """Claude Code compares whole paths, and of a link both its own path and that of its target."""
    return any(fnmatch(str(path), pattern) for path in (file, file.resolve()) for pattern in patterns)


def source_files(name: str, place: Path, home: Path | None = None) -> list[tuple[Path, str]]:
    """The files that a person writes the skill or rule of this name in, with their text: the sources of skills where there are some, else what
    the tools load that lies in no place of installed copies and that no program says it generated. A link counts as its target.
    """
    home = (home or user_home()).resolve()
    wanted = name.rpartition(":")[2].removesuffix(".md").casefold()
    project = _project_of(place.resolve(), home)
    folders = [entry for _, entry in _with_tool(home)] + [(project / own, patterns) for own, _, patterns in _TOOLS if project]
    # Only read here. With umask 0002, usual on Linux, all that a person makes is open to their own group.
    named = [one for one in skill_sources(place, home, shut=0o002) if one.name.casefold() == wanted]
    built_from = {one.owner for one in named if one.path.name == "skill.src.md"}  # the other skills of that name there are made from it
    found = [one.path for one in named if one.path.name == "skill.src.md" or one.owner not in built_from]
    if not found:
        found = [file for folder, patterns in folders for called, file in _files(folder, patterns) if called.casefold() == wanted]
    installed = _installed_places(folder for folder, _ in folders)
    texts: dict[Path, str] = {}
    pages = (page.resolve() for file in found for page in (file.parent.rglob("*.md") if file.name in (_SKILL, "skill.src.md") else (file,)))
    return [(page, text) for page in dict.fromkeys(pages)
            if not any(page.is_relative_to(root) for root in installed) and "<!-- Generated by " not in (text := _text(page, texts))]


def _installed_places(folders: Iterable[Path]) -> set[Path]:
    """The folders of installed copies that are there, as they resolve: a folder of plugins that is a link stays one, and what a linked
    extension of a developer leads to lies outside. The bundle that this program writes for the tools to install is one too.
    """
    elsewhere = os.environ.get("GEMINI_CLI_HOME")  # stands for the home folder of Gemini CLI
    looked = [*folders, *([Path(elsewhere) / ".gemini"] if elsewhere else [])]
    found = {one.resolve() for folder in looked for pattern in _INSTALLED for one in folder.glob(pattern)}
    return found | {(default_cache_dir() / "plugin-bundle").resolve()}


def _brings(text: str, mark: str) -> bool:
    """The file has the lesson itself. A line with the mark that names another file only sends the reader there."""
    return mark in text and not any(".md" in line for line in text.splitlines() if mark in line)


def _openable(called: str, used: Path, starts: Iterable[Path], home: Path) -> Iterator[Path]:
    """Every SKILL.md that Claude Code may open under this name: which of several it takes is not told to a hook."""
    plugin, _, name = called.rpartition(":")
    if plugin:
        yield from used.glob(f"plugins/cache/*/{plugin}/*/skills/{name}/{_SKILL}")
        return
    above = (place / ".claude" for start in starts for place in (start, *start.parents) if place != home)
    yield from (file for folder in dict.fromkeys((used, *above)) if (file := folder / "skills" / name / _SKILL).is_file())


def _used_by(agent: str, home: Path) -> Path | None:
    """The folder of the home folder that the tool reads its own files from: a variable can name another one."""
    own = _OWN.get(agent, ("",))[0]
    return next((Path(os.environ.get(variable) or home / folder) for folder, variable, _ in _TOOLS if folder == own), None)


def _with_tool(home: Path) -> Iterator[tuple[tuple[str, str, tuple[str, ...]], tuple[Path, tuple[str, ...]]]]:
    for tool in _TOOLS:
        folder, variable, patterns = tool
        yield tool, (home / folder, patterns)
        if variable and (elsewhere := os.environ.get(variable)):
            yield tool, (Path(elsewhere), patterns)


def _text(file: Path, texts: dict[Path, str]) -> str:
    if file not in texts:
        try:
            texts[file] = file.read_text(encoding="utf-8", errors="replace") if file.stat().st_size <= _MOST_BYTES else ""
        except OSError:
            texts[file] = ""
    return texts[file]


def _skill_name(name: str, file: Path) -> str:
    """As the tool that opens it calls it: a skill of a plugin is `plugin:skill`."""
    parts = file.parts
    for number, pair in enumerate(zip(parts, parts[1:])):
        if pair == ("plugins", "cache") and len(parts) > number + 3:
            return f"{parts[number + 3]}:{name}"
    return name


def _always(agent: str, folder: Path, file: Path, text: str) -> bool:
    """Whether the tool puts this file of its home folder into every conversation."""
    relative = file.relative_to(folder).parts
    if agent == "codex" and (other := folder / "AGENTS.override.md").is_file() and other.stat().st_size:
        return False  # read instead of AGENTS.md
    if agent == "claude" and relative[0] == "rules":
        return not _only_for_some_paths(text)
    if relative != (_INSTRUCTIONS.get(agent),):
        return False
    return agent != "codex" or len(text.encode("utf-8")) <= _CODEX_READS


def _only_for_some_paths(text: str) -> bool:
    """A rule with `paths:` in its front matter is loaded only beside such a file."""
    return any(line.startswith("paths:") for line in _front_matter(text))


def _forked(text: str) -> bool:
    """A skill with `context: fork` runs in a subagent: its text never reaches the conversation."""
    pairs = (line.partition("#")[0].partition(":") for line in _front_matter(text))
    return any(key == "context" and value.strip().strip("\"'") == "fork" for key, _, value in pairs)


def _front_matter(text: str) -> Iterator[str]:
    lines = text.lstrip("\ufeff").splitlines()
    if lines and lines[0].strip() == "---":
        head = iter(lines[1:])
        yield from iter(lambda: next(head, "---").rstrip(), "---")


def _of_the_home(home: Path) -> Iterator[tuple[Path, tuple[str, ...]]]:
    return (place for _, place in _with_tool(home))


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


@dataclass(frozen=True)
class KeptOut:
    name: str
    writable: tuple[Path, ...]  # the skill file and folders of this user that somebody else may write


def skill_sources(place: Path, home: Path | None = None, shut: int = 0o022) -> tuple[SkillSource, ...]:
    """Only writable source namespaces. Installed plugins and projected copies are outside them. `shut` is who else may not write one."""
    return tuple(source for source, writable in _skills_here(place, home, shut) if not writable)


def skills_kept_out(place: Path, home: Path | None = None) -> tuple[KeptOut, ...]:
    """Those that `skill_sources` leaves out only because others can write what is this user's own, so that `chmod` lets them in."""
    return tuple(KeptOut(source.name, writable) for source, writable in _skills_here(place, home, 0o022)
                 if writable and all(only_mine(path, 0) for path in writable))


def _skills_here(place: Path, home: Path | None, shut: int) -> Iterator[tuple[SkillSource, tuple[Path, ...]]]:
    home = (home or user_home()).resolve()
    shared = config_folder(home) / "skillshare"
    project = _project_of(place.resolve(), home)
    roots = [(shared, "skills", _SKILL, True)]
    if project:
        roots.extend(((project, "agent-src/skills", "skill.src.md", False),
                      (project, "skills", _SKILL, False), (project, ".agents/skills", _SKILL, False)))
    for owner, folder, filename, is_shared in roots:
        for path in sorted((owner / folder).glob(f"*/{filename}")):
            if (writable := _writable_by_others(path, owner, shut)) is not None:
                yield SkillSource(path.parent.name, path, owner, is_shared), writable


def _writable_by_others(path: Path, owner: Path, shut: int) -> tuple[Path, ...] | None:
    """What of the file and the folders up to `owner` is not only this user's; a source has none. None: it is no source whatever its rights."""
    if ("plugins", "cache") in zip(path.parts, path.parts[1:]):
        return None
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
            return None
        open_to: list[Path] = []
        for parent in path.parents:
            if not only_mine(parent, shut):
                open_to.append(parent)
            if parent == owner:
                if not only_mine(path, shut):
                    open_to.append(path)
                return tuple(open_to)
            if (parent / ".git").exists():
                return None
    except (OSError, RuntimeError):
        return None
    return None


def rule_sources(place: Path, home: Path | None = None) -> tuple[Path, ...]:
    """Regular project and home rule files, for read-only audits."""
    home = (home or user_home()).resolve()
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
