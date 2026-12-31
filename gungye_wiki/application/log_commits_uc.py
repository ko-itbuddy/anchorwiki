"""Own commits for the work log: collected as lines, and looked up again for each line that says `by: git`."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from gungye_wiki.domain.log_commits import Commit, id_of, line_of, not_proven, root_of
from gungye_wiki.domain.log_lines import Line, WrongLine
from gungye_wiki.domain.model import SourceUnreachableError

FOUND, WRONG, UNKNOWN, AWAY = "found", "wrong", "unknown", "away"
_AWAY = (OSError, RuntimeError, ValueError, SourceUnreachableError)  # one clone that cannot be read stops no other


class Clone(Protocol):
    """A clone on this computer. Raises RuntimeError when it cannot say everything."""

    @property
    def name(self) -> str: ...
    @property
    def emails(self) -> tuple[str, ...]: ...
    @property
    def tickets(self) -> tuple[str, ...]: ...

    def commits(self) -> list[Commit]: ...
    def commit(self, sha: str) -> Commit | None: ...
    def files(self, sha: str) -> list[str]: ...


@dataclass(frozen=True)
class Look:
    """What the clone of a line says about it today."""

    kind: str
    why: str = ""
    sha: str = ""


@dataclass
class _Read:
    clone: Clone
    all: list[Commit]
    root: str = ""
    by_id: dict[str, list[Commit]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.root = root_of(self.all)
        own = {e.casefold() for e in self.clone.emails}
        for commit in self.all:
            if commit.email.casefold() in own:
                self.by_id.setdefault(id_of(self.root, commit), []).append(commit)

    def find(self, line: Line) -> Commit | None:
        """By its hash; after an amend or a rebase by the id of the line."""
        sha = line.keys["commits"][0]
        found = next((c for c in self.all if c.sha.startswith(sha)), None)
        if found := found or next(iter(self.by_id.get(line.line_id, ())), None):
            return found
        named = self.clone.commit(sha)  # git takes a branch of that name first
        return named if named and named.sha.startswith(sha) else None


def look_up(lines: Iterable[Line], clones: Sequence[Clone], known: Collection[str]) -> dict[str, Look]:
    """`known`: lines whose files were compared before and that say the same still; a commit never changes."""
    read: dict[str, _Read | None] = {}
    found = {}
    for line in lines:
        name = line.keys["repo"][0]
        clone = next((c for c in clones if c.name == name), None)
        if len(line.keys["commits"]) != 1 or not line.keys["commits"][0].isalnum():
            found[line.node] = Look(WRONG, "a commit proves one line of what was done")
            continue
        if clone is None:
            found[line.node] = Look(AWAY, f"no folder named {name} on this computer")
            continue
        try:
            if name not in read:
                read[name] = None
                read[name] = _Read(clone, clone.commits())
            if (all_of_it := read[name]) is None:
                raise RuntimeError
            commit = all_of_it.find(line)
            if commit is None:
                found[line.node] = Look(UNKNOWN, f"no such commit in {name}")
                continue
            files = None if line.node in known or "files" not in line.keys else clone.files(commit.sha)
        except _AWAY:
            found[line.node] = Look(AWAY, f"the folder named {name} cannot be read")
            continue
        why = not_proven(line, commit, clone.emails, files)
        moved = "" if commit.sha.startswith(line.keys["commits"][0]) else commit.sha[:12]
        found[line.node] = Look(WRONG, why) if why else Look(FOUND, sha=moved)
    return found


@dataclass
class Collected:
    lines: dict[str, list[tuple[Line, str]]] = field(default_factory=dict)  # day -> lines with their ids
    there: int = 0  # in the log already, or deleted from it
    left_out: list[str] = field(default_factory=list)


def collect(clones: Iterable[Clone], first: str, last: str, *, ids: Collection[str], shas: Collection[str]) -> Collected:
    """The own commits of these days that the log does not know yet. `ids`, `shas`: of the lines it has or had."""
    out = Collected()
    for clone in clones:
        try:
            read = _Read(clone, clone.commits())
        except _AWAY as exc:
            out.left_out.append(f"{clone.name}: {exc}")
            continue
        for line_id, same in sorted(read.by_id.items(), key=lambda item: item[1][0].at):
            commit = same[0]
            if not first <= commit.day <= last:
                continue
            if line_id in ids or any(c.sha.startswith(sha) for c in same for sha in shas):
                out.there += 1
            elif len({c.subject for c in same}) > 1:
                out.left_out.append(f"{clone.name} {', '.join(c.sha[:12] for c in same)}: written in the same second; add them by hand")
            else:
                try:
                    out.lines.setdefault(commit.day, []).append((line_of(commit, clone.name, clone.files(commit.sha), clone.tickets), line_id))
                except WrongLine as exc:
                    out.left_out.append(f"{clone.name} {commit.sha[:12]}: {exc}")
                except _AWAY as exc:
                    out.left_out.append(f"{clone.name} {commit.sha[:12]}: {exc}")
    return out
