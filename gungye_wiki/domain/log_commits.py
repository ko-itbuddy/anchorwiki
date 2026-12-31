"""Own commits as lines of the work log, and what a commit proves about such a line."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from gungye_wiki.domain.log_lessons import files_of
from gungye_wiki.domain.log_lines import DONE, GIT, Line, WrongLine, given_line

MANY = 10  # a commit with more files says little by their names, and an AI reads each line
_PROVEN = {"repo", "commits", "files", "ticket", "by", "on"}


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    email: str
    at: int  # when it was written; an amend, a rebase and a cherry-pick keep that
    day: str  # the same in the zone of its author
    stored: int
    subject: str


def one_line(text: str) -> str:
    """As the log writes every line."""
    return unicodedata.normalize("NFC", " ".join(text.split()))


def root_of(commits: Iterable[Commit]) -> str:
    """The oldest beginning of a repository: another one may be merged in later."""
    return min(((c.stored, c.sha) for c in commits if not c.parents), default=(0, ""))[1]


def id_of(root: str, commit: Commit) -> str:
    """The same for a commit that was only changed or moved, so that it never gives a second line."""
    number = int.from_bytes(hashlib.sha256(f"{root}\0{commit.email.casefold()}\0{commit.at}".encode()).digest(), "big")
    letters = "abcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(letters[number // 36**n % 36] for n in range(12))


def tickets_in(subject: str, prefixes: Iterable[str]) -> list[str]:
    starts = "|".join(map(re.escape, prefixes))
    return list(dict.fromkeys(re.findall(rf"(?<![A-Za-z0-9_-])(?:{starts})-[0-9]+(?![A-Za-z0-9_])", subject))) if starts else []


def line_of(commit: Commit, repo: str, files: Sequence[str], prefixes: Iterable[str]) -> Line:
    """The line of a commit. Raises `WrongLine` when its subject would be read as more than text."""
    said = one_line(commit.subject)
    keys = [f"repo: {repo}", f"commit: {commit.sha[:12]}"]
    if 0 < len(files) <= MANY and not any(set(name) & set(",()") for name in files):
        keys.append(f"files: {', '.join(files)}")
    if found := tickets_in(said, prefixes):
        keys.append(f"ticket: {', '.join(found)}")
    line = given_line(DONE, f"[{repo}] {said} ({', '.join(keys)}, by: {GIT})")
    if line.line_id or line.said != said or line.by != GIT or len(line.keys) != len(keys) + 1 or line.keys["commits"] != (commit.sha[:12],):
        raise WrongLine("its subject would be read as more than text")
    return line


def not_proven(line: Line, commit: Commit, emails: Collection[str], files: Collection[str] | None) -> str:
    """Why this commit does not say what the line says, "" when it does. `files`: of the commit, None = compared before."""
    if commit.email.casefold() not in {e.casefold() for e in emails}:
        return "the commit is by another address"
    if line.project != line.keys["repo"][0]:
        return f"the commit is of the project {line.keys['repo'][0]}"
    if commit.day != line.day:
        return "the commit is of another day"
    if one_line(commit.subject) != one_line(line.said):
        return "it says something else than the commit"
    if line.below or set(line.keys) - _PROVEN:
        return "it says more than the commit"
    if any(ticket.strip() not in line.said for value in line.keys.get("ticket", ()) for ticket in value.split(",")):
        return "the subject of the commit names no such ticket"
    if files is not None and not set(files_of({"files": ", ".join(line.keys.get("files", ()))})) <= set(files):
        return "the commit does not touch these files"
    return ""
