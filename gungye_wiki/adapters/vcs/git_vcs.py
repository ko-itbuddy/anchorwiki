"""Git VersionControl adapter supporting subpaths inside a git repository."""

from __future__ import annotations

import io
import re
import subprocess
import tempfile
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from os.path import isdir, isfile  # those of Path stop with an error below a closed folder
from dataclasses import replace
from pathlib import Path
from typing import IO

from gungye_wiki.adapters.vcs import annex_fill
from gungye_wiki.adapters.fs import is_closed, within_reach
from gungye_wiki.adapters.vcs import git_facts
from gungye_wiki.adapters.vcs.commit_date import from_printed, from_seconds
from gungye_wiki.adapters.vcs.git_env import repository_at, run_git, stream_git
from gungye_wiki.adapters.vcs.inside import honoured_stand_in
from gungye_wiki.adapters.vcs.submodules import pins
from gungye_wiki.adapters.vcs.trust import shown
from gungye_wiki.domain.roblox_project import opaque_asset
from gungye_wiki.domain.unity_project import unity_language, unity_markers, unity_project
from gungye_wiki.domain.model import Source, SourceUnreachableError, unsafe_relpath
from gungye_wiki.domain.not_seen import ClosedByName, closed_name, handed_on, only_open
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.signs import is_commit, is_hex
from gungye_wiki.domain.source_date import EXACT, IGNORE_LIST, NO_GIT, OR_EARLIER, SHALLOW, UNREADABLE, SourceDate, unknown
from gungye_wiki.domain.stand_in import annex_pointer_message


_FETCH_NOTHING = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}  # a git that does not know the first may use no protocol
_MOST_MOVES, _PATHS_AT_ONCE = 20, 200  # how often one file may have been renamed; paths in one question to git
_BLAMED = re.compile(rb"([0-9a-f]{40,64}) \d+ (\d+)(?: \d+)?")


def _blamed_lines(out: bytes) -> dict[int, tuple[int, bool, str]]:
    """Line number -> (commit time, whether the history starts there, the date with its time zone).

    git marks a commit without a readable parent as `boundary`: the first commit of a
    repository, and the last one that a shallow clone has. The lines may be older than it.
    """
    commits: dict[bytes, dict[bytes, bytes]] = {}
    lines: dict[int, bytes] = {}
    current = b""
    for raw in out.split(b"\n"):
        if raw.startswith(b"\t"):
            current = b""
        elif current:
            name, _, value = raw.partition(b" ")
            commits[current][name] = value
        elif match := _BLAMED.fullmatch(raw):
            current = match[1]
            commits.setdefault(current, {})
            lines[int(match[2])] = current
    dated: dict[bytes, tuple[int, bool, str]] = {}
    for commit, facts in commits.items():
        seconds = int(facts[b"committer-time"])
        dated[commit] = (seconds, b"boundary" in facts, from_seconds(seconds, facts[b"committer-tz"].decode("ascii")))
    return {line: dated[commit] for line, commit in lines.items()}


def _newest(lines: list[tuple[int, bool, str]]) -> SourceDate:
    _, starts_there, at = max(lines)
    return SourceDate(at, OR_EARLIER if starts_there else EXACT)


_NOT_IN_REF = frozenset("~^:?*[\\\x7f")


def _may_be_shown(content: bytes, path: str) -> bool:
    try:
        handed_on(content, path)
    except ClosedByName:
        return False
    return True


def _is_ref(name: str) -> bool:
    """A branch, tag or remote branch as `git check-ref-format` allows it, and nothing else: no range,
    no `@{...}`, no `:path`, no option."""
    return not (
        not name or name.startswith("-") or name.endswith((".", "/")) or any(part in name for part in ("..", "@{", "//", "/."))
        or any(c <= " " or c in _NOT_IN_REF for c in name) or any(part.endswith(".lock") for part in name.split("/")))


def plain_ref(name: str) -> str:
    if not _is_ref(name):
        raise RuntimeError(f"{shown(name)!r} is not the name of a branch or a commit")
    return name


def _raw_changes(out: IO[bytes]) -> Iterator[tuple[str, str, bytes]]:
    """(commit, new content id, path) for each file in the output of `git log --raw -z --format=%x01%H`."""
    commit = blob = ""
    rest = b""
    while part := out.read(1 << 16):
        *items, rest = (rest + part).split(b"\0")
        for item in items:
            item = item.lstrip(b"\n")
            if blob:  # the path that belongs to the line before it
                yield commit, blob, item
                blob = ""
                continue
            if item.startswith(b"\1"):
                commit, item = item[1:].partition(b"\n")[0].decode("ascii"), item.partition(b"\n")[2].lstrip(b"\n")
            if item.startswith(b":"):
                blob = item.split()[3].decode("ascii")


def _named_changes(out: str) -> Iterator[tuple[str, str, tuple[str, str], str, str]]:
    """(commit, state, content ids before and after, path, new path) in the output of `git log --raw -z --format=%x01%H`."""
    commit, items = "", iter(out.split("\0"))
    for item in items:
        item = item.lstrip("\n")
        if item.startswith("\1"):
            commit, _, item = item[1:].partition("\n")
            item = item.lstrip("\n")
        if item.startswith(":"):
            _, _, old, new, state = item.split()
            name = next(items, "")
            yield commit, state, (old, new), name, next(items, "") if state[0] in "RC" else ""


def _asked_of(sha: str, full: str) -> tuple[list[str], list[str], list[str]]:
    """What `show`, `blob_sha` and `exists` ask git about one file of a commit."""
    return ["cat-file", "blob", f"{sha}:{full}"], ["rev-parse", f"{sha}:{full}"], ["ls-tree", "--name-only", sha, "--", full]


def know_commit(repo_root: Path, name: str, commit: str) -> None:
    """For this command: `name` means this commit, which who prepared the reading has just asked git."""
    args = ["rev-parse", f"{name}^{{commit}}"]
    git_facts.know(("answer", str(repo_root), *args), subprocess.CompletedProcess(args, 0, f"{commit}\n", ""))


def know_listing(repo_root: Path, commit: str, prefix: str, whole: bytes) -> None:
    """For this command: the files below `prefix`, out of the list of all files of the commit."""
    start = prefix.encode("utf-8", "surrogateescape")
    of_it = whole if not prefix else b"".join(
        entry + b"\0" for entry in whole.split(b"\0") if (path := entry.partition(b"\t")[2]) == start or path.startswith(start + b"/"))
    git_facts.know(("listing", str(repo_root.resolve()), commit, prefix), of_it)


class GitVersionControl:
    name = "git"

    def __init__(
        self,
        pinned_commit: Callable[[str], str | None] | None = None,
        is_kb_repo: Callable[[str], bool] | None = None,
        pinned_branch: Callable[[str], str | None] | None = None,
        *, offline: bool = False,
    ) -> None:
        self._pinned_commit = pinned_commit
        self._pinned_branch = pinned_branch
        self._is_kb_repo = is_kb_repo
        self._offline = offline

    def cited_commit_state(self, src: Source, sha: str) -> str:
        return ""

    def closed_folders(self, src: Source) -> Collection[str]:
        return ()

    def offline_reader(self) -> GitVersionControl:
        return GitVersionControl(self._pinned_commit, self._is_kb_repo, self._pinned_branch, offline=True)

    def _pinned(self, repo_root: Path) -> str | None:
        """Asked for every piece of evidence; the answer ends with the command, and when a snapshot begins (`git_facts.forget`)."""
        if (ask := self._pinned_commit) is None:
            return None
        return git_facts.once(("pinned", repo_root), lambda: ask(str(repo_root)))

    def _holds_the_kb(self, repo_root: Path) -> bool:
        return self._is_kb_repo is not None and self._is_kb_repo(str(repo_root))

    def _branch(self, repo_root: Path, src: Source, name: str) -> str:
        """`name` as git is asked for it. A clone made by tag has no local branch: in the repository of the knowledge base
        itself the source's branch is then the one fetched from origin."""
        if name != src.main_branch or name == "HEAD" or not self._holds_the_kb(repo_root):
            return name
        local, fetched = f"refs/heads/{name}", f"refs/remotes/origin/{name}"
        if self._run(repo_root, ["rev-parse", f"{local}^{{commit}}"]).returncode == 0:
            return name
        return fetched if self._run(repo_root, ["rev-parse", f"{fetched}^{{commit}}"]).returncode == 0 else name

    def _how_to_get(self, repo_root: Path, src: Source, name: str) -> str:
        """What to run when the repository of the knowledge base has the source's branch in neither place."""
        if name != src.main_branch or name == "HEAD" or not self._holds_the_kb(repo_root):
            return ""
        return f"; run: git -C {quoted(str(repo_root))} fetch origin {quoted(f'+refs/heads/{name}:refs/remotes/origin/{name}')}"

    def _ref(self, repo_root: Path, src: Source, ref: str | None = None) -> str:
        """Resolve a ref name; in a snapshot the source branch means the fetched remote commit.

        A worktree shares refs with the user's repository, so the branch name there
        would still resolve to the stale local branch.
        """
        pinned = self._pinned(repo_root)
        if pinned and ref in (None, "", "HEAD", src.main_branch):
            return pinned
        return self._branch(repo_root, src, plain_ref(ref or src.main_branch or "HEAD"))

    def _at(self, src: Source, sha: str) -> str:
        """A recorded commit is an id (old rows may hold a short one), or the name the source is read at."""
        if is_hex(sha, 7, 64):
            return sha
        if sha in ("HEAD", src.main_branch):
            return self._branch(self._repo_and_prefix(src)[0], src, plain_ref(sha))
        raise RuntimeError(f"{shown(sha)!r} is not a commit id")

    def _run(self, cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        if args[0] == "fetch":
            git_facts.forget()
            return self._spawn(cwd, args)
        # Every other call here only reads, and the arguments name exactly what is read.
        return git_facts.once(("answer", str(cwd), *args), lambda: self._spawn(cwd, args))

    def _spawn(self, cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        # The bytes of a file are kept as they are, so that `show` can tell that they are not UTF-8.
        errors = "surrogateescape" if args[:2] == ["cat-file", "blob"] else "replace"
        return run_git(cwd, args, offline=self._offline, text=True, encoding="utf-8", errors=errors)

    def _repo_and_prefix(self, src: Source) -> tuple[Path, str]:
        return git_facts.once(("repo", src.location), lambda: self._locate(src))

    def _locate(self, src: Source) -> tuple[Path, str]:
        loc = Path(src.location).resolve()
        search_dir = loc if isdir(loc) else loc.parent
        if is_closed(loc) or not within_reach(search_dir):
            raise RuntimeError(f"not a git repository: {src.location} (it is not on this computer, or closed to this user)")
        try:
            known = repository_at(search_dir)
            told = known.top if known else self._run(search_dir, ["rev-parse", "--show-toplevel"])
        except FileNotFoundError as exc:  # git itself is not here
            if any((d / ".git").exists() for d in (search_dir, *search_dir.parents)):
                raise SourceUnreachableError(f"source {src.name!r}: {exc}, and its folder lies in a repository") from exc
            raise RuntimeError(f"not a git repository: {src.location} ({exc})") from exc
        if isinstance(told, Path):
            repo_root = told.resolve()
        else:
            if told.returncode != 0:
                why = told.stderr.strip() if within_reach(loc) else "it is not on this computer"
                way = "; put a clone of its repository there, or run `git init`, `git add -A` and `git commit` in it" if "not a git repository" in why else ""
                raise RuntimeError(f"not a git repository: {src.location} ({why}){way}")
            repo_root = Path(told.stdout.strip()).resolve()
        try:
            rel = loc.relative_to(repo_root).as_posix()
        except ValueError:
            rel = ""
        if rel == ".":
            rel = ""
        return repo_root, rel

    @staticmethod
    def _readings(prefix: str, rel_path: str) -> tuple[str, str]:
        """The repository path of a source path, and the one it has if it was written from the
        root of the repository, as an old KB may have it ("" when it cannot be read that way)."""
        if unsafe_relpath(rel_path):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        clean = rel_path.replace("\\", "/")
        while clean.startswith("./"):
            clean = clean[2:]
        clean = clean.lstrip("/")
        if not prefix:
            return clean, ""
        from_root = clean if clean == prefix or clean.startswith(prefix + "/") else ""
        return (f"{prefix}/{clean}" if clean else prefix), from_root

    def _tree_files(self, repo_root: Path, sha: str, folder: str) -> dict[str, str]:
        """Path -> mode, type and id of every file below `folder` (or of the file of that name)."""

        def read() -> dict[str, str]:
            entries = (e.partition("\t") for e in self._read(repo_root, ["ls-tree", "-r", "-z", sha, "--", folder]).split("\0"))
            return {path: meta for meta, tab, path in entries if tab}

        return git_facts.once(("tree", str(repo_root), sha, folder), read)

    def _nested(self, repo_root: Path, prefix: str, sha: str) -> dict[str, str]:
        """Files whose source path starts with the name of the source folder: only they can be
        taken for another file (`code/app.py` of the source `code`, next to its `app.py`)."""
        return self._tree_files(repo_root, sha, f"{prefix}/{prefix}") if prefix else {}

    def resolve(self, src: Source, sha: str, rel_path: str) -> str:
        """The one rule for what a recorded path names. The file of the source wins; the path from
        the root of the repository counts only at a commit where the source has no such file."""
        repo_root, prefix = self._repo_and_prefix(src)
        own, from_root = self._readings(prefix, rel_path)
        if not from_root or own in self._nested(repo_root, prefix, self._ref(repo_root, src, sha)):
            return own
        return from_root

    def _path_at(self, src: Source, sha: str, rel_path: str) -> str:
        """`resolve` for reading: at an unknown commit the read itself fails and says so."""
        try:
            return self.resolve(src, sha, rel_path)
        except RuntimeError:
            return self._readings(self._repo_and_prefix(src)[1], rel_path)[0]

    def has_nested(self, src: Source, sha: str) -> bool:
        repo_root, prefix = self._repo_and_prefix(src)
        nested = self._nested(repo_root, prefix, self._ref(repo_root, src, sha))
        if not nested:
            return False
        files = self._tree_files(repo_root, self._ref(repo_root, src, sha), prefix)
        return any(files.get(path[len(prefix) + 1 :]) != entry for path, entry in nested.items())

    def is_misread(self, src: Source, sha: str, rel_path: str, blob: str) -> bool:
        repo_root, prefix = self._repo_and_prefix(src)
        own, from_root = self._readings(prefix, rel_path)
        if not from_root or not blob:
            return False
        try:
            entry = self._nested(repo_root, prefix, self._ref(repo_root, src, sha)).get(own)
        except RuntimeError:
            return False
        return entry is not None and entry.split()[2] != blob

    def fetch(self, src: Source) -> tuple[bool, str]:
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError as exc:
            return False, str(exc)
        pinned = self._pinned(repo_root)
        if pinned:
            return True, pinned  # already fetched when the snapshot was made
        # The KB's own repository is read at the commit here and needs no network.
        local = self._holds_the_kb(repo_root)
        remotes = None if local else self._run(repo_root, ["remote"])
        if remotes and remotes.returncode == 0 and remotes.stdout.strip():
            # Best-effort fetch from origin if configured.
            cp = self._run(repo_root, ["fetch", "--quiet", "--refmap=", "origin", "+refs/heads/*:refs/remotes/origin/*"])
            if cp.returncode != 0:
                return False, f"git fetch failed: {cp.stderr.strip()}"
        try:
            branch = plain_ref(src.main_branch or "HEAD")
        except RuntimeError as exc:
            return False, str(exc)
        ref = self._branch(repo_root, src, branch)
        self._commit(repo_root, f"{ref}^{{commit}}")  # `settled_head` asks for it next, and whether the clone is shallow
        rev = self._run(repo_root, ["rev-parse", f"{ref}^{{commit}}"])
        if rev.returncode != 0:
            return False, f"branch/commit {branch!r} not found in {repo_root}{self._how_to_get(repo_root, src, branch)}"
        return True, rev.stdout.strip()

    def prefix(self, src: Source) -> str:
        """The path of the source from the root of its repository, "" for the root itself."""
        return self._repo_and_prefix(src)[1]

    def submodules(self, src: Source, sha: str) -> dict[str, str]:
        repo_root, prefix = self._repo_and_prefix(src)
        listed = self._listing(repo_root, self._ref(repo_root, src, sha), prefix).decode("utf-8", "replace")
        below = f"{prefix}/" if prefix else ""
        return {path.removeprefix(below): commit for path, commit in pins(listed).items() if path.startswith(below)}

    def tracked(self, folder: str) -> bool:
        """Whether git keeps any file of this folder. False outside a repository."""
        place = Path(folder)
        return isdir(place) and bool(self._run(place, ["ls-files", "-z", "--", "."]).stdout)

    def head(self, src: Source, branch: str | None = None) -> str:
        repo_root, _ = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, branch)
        cp = self._run(repo_root, ["rev-parse", f"{ref}^{{commit}}"])
        if cp.returncode != 0:
            raise RuntimeError(f"cannot resolve {ref!r}: {cp.stderr.strip()}{self._how_to_get(repo_root, src, ref)}")
        return cp.stdout.strip()

    def branch_read(self, src: Source) -> str:
        """The branch whose newest commit `head` gives, "" when it is not known.

        The repository of the KB is read as it is checked out unless the source names a branch. That one is not told: each
        branch somebody works on would write itself into all evidence.
        """
        repo_root, _ = self._repo_and_prefix(src)
        if self._pinned(repo_root):
            return (self._pinned_branch(str(repo_root)) or "") if self._pinned_branch else ""
        if src.main_branch not in (None, "", "HEAD"):
            return src.main_branch.removeprefix("refs/heads/").removeprefix("origin/")
        if self._holds_the_kb(repo_root):
            return ""
        return self._run(repo_root, ["symbolic-ref", "--quiet", "--short", "HEAD"]).stdout.strip()

    def settled_head(self, src: Source) -> str | None:
        """The commit `head` names and the subfolder read from it (`<commit>[:<folder>]`).

        None in a shallow clone: its history may still grow.
        """
        repo_root, prefix = self._repo_and_prefix(src)
        name = f"{self._ref(repo_root, src)}^{{commit}}"
        shallow, commit = self._commit(repo_root, name)
        if shallow != "false" or not commit or self.head(src) != commit:
            return None
        return f"{commit}:{prefix}" if prefix else commit

    def _commit(self, repo_root: Path, name: str) -> tuple[str, str]:
        """(whether the clone is shallow, the commit), from one start of git; ("", "") when the name says no commit."""
        cp = self._run(repo_root, ["rev-parse", "--is-shallow-repository", name])
        shallow, _, commit = cp.stdout.strip().partition("\n")
        if cp.returncode != 0 or not is_commit(commit):
            return "", ""
        # The rest of the command must read this commit, even if the branch moves meanwhile.
        for args, out in (["rev-parse", name], commit), (["rev-parse", f"{commit}^{{commit}}"], commit), (["rev-parse", "--is-shallow-repository"], shallow):
            git_facts.know(("answer", str(repo_root), *args), subprocess.CompletedProcess(args, 0, out + "\n", ""))
        return shallow, commit

    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool:
        try:
            repo_root, _ = self._repo_and_prefix(src)
            commit = self._at(src, sha)
        except RuntimeError:
            return False
        ref = self._ref(repo_root, src, branch)
        if (history := self._history(repo_root, src, ref)) is not None and is_commit(commit):
            return commit in history
        cp = self._run(repo_root, ["merge-base", "--is-ancestor", commit, ref])
        return cp.returncode == 0

    def _history(self, repo_root: Path, src: Source, ref: str) -> frozenset[str] | None:
        """Every commit in the history of the source's branch, from one process per command.

        None for another ref, and outside a command, where nothing would be remembered.
        """
        if not git_facts.active():
            return None
        tip, asked = (
            self._run(repo_root, ["rev-parse", f"{name}^{{commit}}"]) for name in (self._ref(repo_root, src), ref)
        )
        if tip.returncode != 0 or asked.stdout != tip.stdout:
            return None
        commit = tip.stdout.strip()

        def read() -> frozenset[str] | None:
            try:
                out = self._bytes(repo_root, ["rev-list", commit, "--"], offline=self._offline)
                return frozenset(out.decode("ascii").split())
            except (RuntimeError, OSError):
                return None

        return git_facts.once(("history", str(repo_root), commit), read)

    def ancestry(self, src: Source, sha: str, branch: str | None = None) -> bool | None:
        """True/False when git can decide, None when it cannot (shallow clone, git error)."""
        try:
            repo_root, _ = self._repo_and_prefix(src)
            commit = self._at(src, sha)
        except RuntimeError:
            return None
        ref = self._ref(repo_root, src, branch)
        history = self._history(repo_root, src, ref) if is_commit(commit) else None
        if history is not None and commit in history:
            return True
        complete = self._run(repo_root, ["rev-parse", "--is-shallow-repository"]).stdout.strip() == "false"
        if history is not None:
            return False if complete else None
        cp = self._run(repo_root, ["merge-base", "--is-ancestor", commit, ref])
        if cp.returncode == 0:
            return True
        if not complete:
            return None
        unknown_commit = "Not a valid" in cp.stderr or "bad object" in cp.stderr
        return False if cp.returncode == 1 or unknown_commit else None

    def last_changes(self, src: Source, sha: str, blobs: dict[str, str]) -> dict[str, str]:
        """One log for all paths, read only until the last of them is found.

        Along the first parents, with each merge compared to its first parent: only then does the
        commit that is named really hold the content, also after a conflict solved in a merge.
        """
        repo_root, prefix = self._repo_and_prefix(src)
        if self._run(repo_root, ["rev-parse", "--is-shallow-repository"]).stdout.strip() != "false":
            return {}  # its oldest commit seems to change every file
        waiting: dict[bytes, list[str]] = {}
        for path in blobs:
            waiting.setdefault(self._path_at(src, sha, path).encode("utf-8", "surrogateescape"), []).append(path)
        args = ["log", "--first-parent", "-m", "--no-renames", "--raw", "--no-abbrev", "-z", "--format=%x01%H"]
        args += [self._at(src, sha), "--", *([prefix] if prefix else [])]
        found: dict[str, str] = {}
        with stream_git(repo_root, args, offline=self._offline) as log:
            for commit, blob, full in _raw_changes(log.out):
                for path in waiting.pop(full, ()):
                    if blob == blobs[path]:
                        found[path] = commit
                if not waiting:
                    break
        return found

    def dated_versions(
        self, src: Source, sha: str, rel_path: str, *, blobs: bool = False,
    ) -> Iterator[tuple[str, str | None]]:
        """(commit date, text) of each version of a file on the way to `sha`, the newest first.

        The text is None where the file was gone. They are read some at a time: most callers stop early.
        """
        repo_root, _ = self._repo_and_prefix(src)
        full = self._path_at(src, sha, rel_path)
        args = ["log", "--first-parent", "-m", "--no-renames", "--format=%H %cI"]
        commits = [line.split(" ", 1) for line in self._read(repo_root, [*args, self._at(src, sha), "--", full]).splitlines() if line]
        for start in range(0, len(commits), 50):
            part = commits[start : start + 50]
            self.prefetch_all(src, {commit: [rel_path] for commit, _ in part})
            for commit, at in part:
                try:
                    yield from_printed(at), (
                        self.blob_sha(src, commit, rel_path) if blobs else self.show(src, commit, rel_path)
                    )
                except FileNotFoundError:
                    yield from_printed(at), None
                except UnicodeDecodeError:
                    continue  # nobody can say what this version held

    def annex_message(self, src: Source, rel_path: str, stand_in: str, from_a_file: bool) -> str:
        base = Path(src.location)
        folder, file = (base.parent, base) if base.is_file() else (base, base / rel_path)
        said = annex_pointer_message(rel_path, stand_in, from_a_file, annex_fill.why_left(file), annex_fill.real_place(folder))
        return said if honoured_stand_in(folder, stand_in) else str(said)

    def file_versions(self, src: Source, sha: str, rel_path: str) -> Iterator[bytes | None]:
        """The bytes of each version of a file on the way to `sha`, the newest first; None where git does not have them."""
        repo_root, _ = self._repo_and_prefix(src)
        args = ["log", "--first-parent", "-m", "--no-renames", "--format=%H"]
        for commit in self._read(repo_root, [*args, self._at(src, sha), "--", self._path_at(src, sha, rel_path)]).split():
            try:
                self.blob_sha(src, commit, rel_path)
            except FileNotFoundError:
                continue  # the file was not there
            try:
                yield self.show_bytes(src, commit, rel_path)
            except FileNotFoundError:
                yield None

    def went(self, src: Source, paths: Collection[str]) -> dict[str, str | None]:
        """Path -> its new path in the source, or None when a commit deleted it or took it out of the source.

        A path that no commit took away is not named, and neither is any in a folder outside git.
        """
        try:
            repo_root, prefix = self._repo_and_prefix(src)
            at = self._ref(repo_root, src, "HEAD")
            if self._run(repo_root, ["rev-parse", f"{at}^{{commit}}"]).returncode != 0:
                return {}
        except RuntimeError:
            return {}
        below = f"{prefix}/" if prefix else ""
        found: dict[str, str | None] = {}
        there = self._tree_files(repo_root, at, prefix or ".")
        now = {name: name for path in paths if (name := below + path) not in there}  # path -> the name it has so far on the way
        for _ in range(_MOST_MOVES):
            if not now:
                break
            steps = self._taken_away(repo_root, at, sorted(set(now.values())))
            moved = {path: steps[name] for path, name in now.items() if name in steps}
            now = {}
            for path, new in moved.items():
                if new is None or not new.startswith(below) or new in there:
                    found[path] = new if new in there and new.startswith(below) else None
                else:
                    now[path] = new
        return {path.removeprefix(below): new and new.removeprefix(below) for path, new in found.items()}

    def folders_went(self, src: Source, paths: Collection[str]) -> dict[str, int]:
        """Folder -> how many of these files of the source commits moved there, for a source whose own folder is gone."""
        gone = Path(src.location)
        try:
            if gone.exists():
                return {}
            near = next(d for d in gone.parents if d.exists())
        except PermissionError:
            return {}  # closed, not gone
        try:
            repo_root, _ = self._repo_and_prefix(replace(src, location=str(near)))
            old = (near.resolve() / gone.relative_to(near)).relative_to(repo_root).as_posix()
        except (RuntimeError, ValueError):
            return {}
        found: dict[str, int] = {}
        for name, new in self.went(replace(src, location=str(repo_root)), [f"{old}/{path}" for path in paths]).items():
            tail = name[len(old):]
            if new and f"/{new}".endswith(tail):
                folder = str(repo_root / f"/{new}"[: -len(tail)].lstrip("/"))
                found[folder] = found.get(folder, 0) + 1
        return found

    def _taken_away(self, repo_root: Path, at: str, names: list[str]) -> dict[str, str | None]:
        """Name -> the one that the last commit without it gave the file, None: that commit deleted it."""
        last: dict[str, str] = {}
        for start in range(0, len(names), _PATHS_AT_ONCE):
            part = names[start : start + _PATHS_AT_ONCE]
            out = self._read(repo_root, ["log", "--no-renames", "--raw", "-z", "--no-abbrev", "--format=%x01%H", at, "--", *part])
            for commit, state, _, name, _ in _named_changes(out):
                if state == "D":
                    last.setdefault(name, commit)
        found: dict[str, str | None] = {}
        for commit in sorted(set(last.values())):
            changes = list(_named_changes(self._read(repo_root, ["log", "-1", "--raw", "-z", "--no-abbrev", "--format=%x01%H", commit])))
            added: dict[str, list[str]] = {}
            for _, state, (_, new), name, _ in changes:
                if state == "A":
                    added.setdefault(new, []).append(name)
            for _, state, (old, _), name, new_name in changes:
                if last.get(name) != commit:
                    continue
                if state.startswith("R"):
                    found[name] = new_name
                elif state == "D":  # whoever switched off that git looks for renames still has the same content
                    same = added.get(old, [])
                    found[name] = same[0] if len(same) == 1 else None
        return found

    def exists(self, src: Source, sha: str, rel_path: str) -> bool:
        repo_root, _ = self._repo_and_prefix(src)
        cp = self._run(repo_root, ["ls-tree", "--name-only", self._at(src, sha), "--", self._path_at(src, sha, rel_path)])
        if cp.returncode != 0:
            raise RuntimeError(f"git ls-tree failed: {cp.stderr.strip()}")
        return bool(cp.stdout.strip())

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        """The text of a file at a commit. UnicodeDecodeError when it is not UTF-8, ClosedByName when its name says that nobody may read it."""
        only_open(rel_path, opens=src.opens_by_name)
        repo_root, _ = self._repo_and_prefix(src)
        full_rel = self._path_at(src, sha, rel_path)
        only_open(full_rel, opens=src.opens_by_name)
        cp = self._run(repo_root, ["cat-file", "blob", f"{self._at(src, sha)}:{full_rel}"])
        if cp.returncode != 0:
            raise FileNotFoundError(f"git cannot read {sha}:{full_rel}: {cp.stderr.strip()}")
        text = cp.stdout
        return handed_on(text if text.isascii() else text.encode("utf-8", "surrogateescape").decode("utf-8"), rel_path, full_rel)

    def show_limited(self, src: Source, sha: str, rel_path: str, most_bytes: int) -> str | None:
        """Read a blob at a commit only when its raw byte size stays within `most_bytes`; None otherwise."""
        only_open(rel_path, opens=src.opens_by_name)
        repo_root, _ = self._repo_and_prefix(src)
        full_rel = self._path_at(src, sha, rel_path)
        only_open(full_rel, opens=src.opens_by_name)
        target = f"{self._at(src, sha)}:{full_rel}"
        size_cp = self._run(repo_root, ["cat-file", "-s", target])
        if size_cp.returncode != 0:
            raise FileNotFoundError(f"git cannot read {sha}:{full_rel}: {size_cp.stderr.strip()}")
        if int(size_cp.stdout.strip()) > most_bytes:
            return None
        return self.show(src, sha, rel_path)

    def show_bytes(self, src: Source, sha: str, rel_path: str) -> bytes:
        """The raw bytes of a file at a commit, with the same name guards as `show`."""
        only_open(rel_path, opens=src.opens_by_name)
        repo_root, _ = self._repo_and_prefix(src)
        full_rel = self._path_at(src, sha, rel_path)
        only_open(full_rel, opens=src.opens_by_name)
        target = f"{self._at(src, sha)}:{full_rel}"
        cp = git_facts.once(("answer_bytes", str(repo_root), target),
                            lambda: run_git(repo_root, ["cat-file", "blob", target], offline=self._offline))
        if cp.returncode != 0:
            err = cp.stderr.decode("utf-8", "replace").strip()
            raise FileNotFoundError(f"git cannot read {sha}:{full_rel}: {err}")
        return handed_on(cp.stdout, rel_path, full_rel)

    def show_doc(self, src: Source, sha: str, rel_path: str) -> str:
        """Read a document at a commit, extracting Markdown text for supported education and office formats."""
        from gungye_wiki.adapters.doc_formats import extract_document_text, normalize_text_doc
        from gungye_wiki.domain.doc_formats import is_binary_doc, is_extra_doc

        if is_binary_doc(rel_path):
            raw = self.show_bytes(src, sha, rel_path)
            if raw.startswith(b"version https://git-lfs.github.com/spec/v1"):
                return raw.decode("utf-8", "replace")
            return extract_document_text(rel_path, raw)
        content = self.show(src, sha, rel_path)
        return normalize_text_doc(rel_path, content) if is_extra_doc(rel_path) else content

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        repo_root, _ = self._repo_and_prefix(src)
        full_rel = self._path_at(src, sha, rel_path)
        cp = self._run(repo_root, ["rev-parse", f"{self._at(src, sha)}:{full_rel}"])
        if cp.returncode != 0:
            raise FileNotFoundError(f"blob not found: {sha}:{full_rel}")
        return cp.stdout.strip()

    def _read(self, cwd: Path, args: list[str]) -> str:
        cp = self._run(cwd, args)
        if cp.returncode != 0:
            raise RuntimeError(f"git {args[0]} failed: {cp.stderr.strip()}")
        return cp.stdout

    def has_commit(self, src: Source, sha: str) -> bool:
        repo_root, _ = self._repo_and_prefix(src)
        try:
            commit = self._at(src, sha)
        except RuntimeError:
            return False
        return self._run(repo_root, ["cat-file", "-e", f"{commit}^{{commit}}"]).returncode == 0

    def has_any_commit(self, src: Source) -> bool:
        """False in a new repository. RuntimeError when git cannot say."""
        repo_root, _ = self._repo_and_prefix(src)
        cp = self._run(repo_root, ["rev-parse", "--quiet", "HEAD"])
        if cp.returncode not in (0, 1):
            raise RuntimeError(f"git cannot tell the latest commit: {cp.stderr.strip()}")
        return cp.returncode == 0

    def is_shallow(self, src: Source) -> bool:
        repo_root, _ = self._repo_and_prefix(src)
        return self._read(repo_root, ["rev-parse", "--is-shallow-repository"]).strip() != "false"

    def paths_ever(self, src: Source) -> list[str]:
        repo_root, prefix = self._repo_and_prefix(src)
        args = ["log", "--full-history", "-m", "--no-renames", "--name-only", "-z", "--format=%x00"]
        out = self._read(repo_root, [*args, self._ref(repo_root, src), "--", prefix or "."])
        cut = len(prefix) + 1 if prefix else 0
        return sorted({part.strip("\n")[cut:] for part in out.split("\0") if part.strip("\n")})

    def commits_of(self, src: Source, rel_path: str) -> list[str]:
        repo_root, prefix = self._repo_and_prefix(src)
        args = ["log", "--full-history", "-m", "--no-renames", "--format=%H", self._ref(repo_root, src)]
        by_content: dict[str, str] = {}
        for full_rel in self._readings(prefix, rel_path):
            if not full_rel or by_content:
                break  # the file of the source has a history of its own; the other one is not part of it
            for commit in dict.fromkeys(self._read(repo_root, [*args, "--", full_rel]).split()):
                cp = self._run(repo_root, ["rev-parse", "--quiet", f"{commit}:{full_rel}"])
                if cp.returncode == 0:
                    by_content.setdefault(cp.stdout.strip(), commit)
        return [commit for commit in by_content.values() if self._is_text(src, commit, rel_path)]

    def _is_text(self, src: Source, sha: str, rel_path: str) -> bool:
        """False for a version that is not UTF-8, and for a file that is closed by its name: nobody can say what it held."""
        try:
            self.show(src, sha, rel_path)
        except (UnicodeDecodeError, ClosedByName):
            return False
        except FileNotFoundError:
            pass  # who reads it says so
        return True

    def blob_at(self, src: Source, sha: str, rel_path: str) -> str | None:
        repo_root, _ = self._repo_and_prefix(src)
        try:
            spec = f"{self._at(src, sha)}:{self._path_at(src, sha, rel_path)}"
        except RuntimeError:
            return None
        cp = self._run(repo_root, ["rev-parse", "--quiet", spec])
        return cp.stdout.strip() if cp.returncode == 0 else None

    def versions(self, src: Source, rel_path: str) -> list[str]:
        try:
            repo_root, prefix = self._repo_and_prefix(src)
        except RuntimeError:
            return []
        paths = (prefix,) if isfile(src.location) else self._readings(prefix, rel_path)
        if any(closed_name(path, src.opens_by_name) for path in (rel_path, *paths)):
            return []
        log = self._run(repo_root, ["log", "-n30", "--format=%H", "--", *filter(None, paths)])
        shown = (
            self._run(repo_root, ["cat-file", "blob", f"{sha}:{paths[0] if len(paths) == 1 else self._path_at(src, sha, rel_path)}"])
            for sha in log.stdout.split()
        )
        return [cp.stdout for cp in shown if cp.returncode == 0]

    def line_dates(
        self, src: Source, sha: str, rel_path: str, ranges: list[tuple[int, int]]
    ) -> dict[tuple[int, int], SourceDate]:
        """`git blame` of all ranges in one process: the newest commit date in each range."""
        wanted = sorted(set(ranges))
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError:
            return dict.fromkeys(wanted, unknown(NO_GIT))
        if not wanted:
            return {}
        args = ["blame", *(f"-L{start},{end}" for start, end in wanted)]
        try:
            out = self._bytes(
                repo_root, [*args, self._at(src, sha), "--", self._path_at(src, sha, rel_path)], offline=self._offline,
            )
        except (RuntimeError, OSError) as exc:
            if "object name list" in str(exc):  # missing, or outside: then nothing can be blamed
                return dict.fromkeys(wanted, unknown(IGNORE_LIST))
            if len(wanted) > 1:  # one range outside the file must not hide the others
                return {r: self.line_dates(src, sha, rel_path, [r])[r] for r in wanted}
            shallow = self._run(repo_root, ["rev-parse", "--is-shallow-repository"]).stdout.strip() == "true"
            return {wanted[0]: unknown(SHALLOW if shallow else UNREADABLE)}
        by_line = _blamed_lines(out)
        found = {}
        for start, end in wanted:
            lines = [by_line[n] for n in range(start, end + 1) if n in by_line]
            found[start, end] = _newest(lines) if lines else unknown(UNREADABLE)
        return found

    def read_files(self, src: Source, sha: str, paths: list[str]) -> dict[str, bytes]:
        """Contents of many files of one commit from two git processes; symlinks and files that are closed by their name are left out."""
        return {path: content for path, content in self._read_blobs(src, sha, paths).items() if content is not None}

    def read_map_files(self, src: Source, sha: str, paths: list[str], most_bytes: int) -> dict[str, bytes | None]:
        """Read committed text candidates, retaining contents only within the text limit."""
        return self._read_blobs(src, sha, paths, most_bytes)

    def prefetch(self, src: Source, sha: str, paths: list[str]) -> None:
        self.prefetch_all(src, {sha: paths})

    def prefetch_all(self, src: Source, files: dict[str, list[str]]) -> None:
        """Read these files (commit -> paths) at once, so that `exists`, `show` and `blob_sha` need
        no process of their own in this command. What cannot be read here is left to them.

        Two processes, however many commits there are: one names the contents, one reads them. Where several
        files are missing at one commit, its list of files says so for all of them.
        """
        if not git_facts.active():
            return
        try:
            repo_root, _ = self._repo_and_prefix(src)
            # Unity candidates may need bounded streaming or legacy text; leave the read to the caller.
            places = [(sha, self._path_at(src, sha, path),
                       opaque_asset(path) or (src.kind in {"code", "unity"} and unity_language(path) is not None))
                      for sha, paths in files.items() for path in sorted(set(paths))]
            places = [
                (sha, full, asset) for sha, full, asset in places
                if "\n" not in full and "\n" not in sha and not closed_name(full, src.opens_by_name)
                and not all(git_facts.known(("answer", str(repo_root), *args))
                            for args in _asked_of(sha, full)[1 if asset else 0:])
            ]
            if not places:
                return  # this command has read them all
            asked = "".join(f"{sha}:{full}\n" for sha, full, _ in places).encode("utf-8", "surrogateescape")
            said = self._bytes(
                repo_root, ["cat-file", "--batch-check=%(objecttype) %(objectname)"], asked, offline=self._offline,
            )
            blobs: dict[tuple[str, str], bytes] = {}
            headers: dict[tuple[str, str], bytes] = {}
            missing: dict[str, list[str]] = {}
            for (sha, full, asset), line in zip(places, said.split(b"\n"), strict=False):
                kind, _, blob = line.partition(b" ")
                if kind == b"blob":
                    (headers if asset else blobs)[sha, full] = blob
                elif line.endswith(b" missing"):  # also said of a submodule, and of every file of a commit that is not here
                    missing.setdefault(sha, []).append(full)
            self._know_missing(src, repo_root, missing)
            contents = self._contents(repo_root, sorted(set(blobs.values())))
        except (RuntimeError, ValueError, OSError):
            return
        # As `_spawn` decodes it: UTF-8, every line end as "\n".
        texts = {b: io.TextIOWrapper(io.BytesIO(c), encoding="utf-8", errors="surrogateescape").read() for b, c in contents.items()}
        for (sha, full), blob in blobs.items():
            if blob not in texts:
                continue
            for args, out in zip(_asked_of(sha, full), (texts[blob], f"{blob.decode('ascii')}\n", f"{full}\n"), strict=True):
                git_facts.know(("answer", str(repo_root), *args), subprocess.CompletedProcess(args, 0, out, ""))
        for (sha, full), blob in headers.items():
            for args, out in zip(_asked_of(sha, full)[1:], (f"{blob.decode('ascii')}\n", f"{full}\n"), strict=True):
                git_facts.know(("answer", str(repo_root), *args), subprocess.CompletedProcess(args, 0, out, ""))

    def _know_missing(self, src: Source, repo_root: Path, missing: dict[str, list[str]]) -> None:
        """Answers `exists` for the files that a commit does not have. What its list names, a folder or a submodule, is left out,
        and so is a name beyond ASCII, which git may read in another form."""
        prefix = self._repo_and_prefix(src)[1]
        for sha, paths in missing.items():
            if len(paths) < 2 or not is_commit(sha):
                continue
            try:
                listed = [e.partition(b"\t")[2] for e in self._listing(repo_root, sha, prefix).split(b"\0")]
            except RuntimeError:
                continue  # no such commit: git has to say so for each file
            there = {b"/".join(parts[:n]) for path in listed for parts in (path.split(b"/"),) for n in range(1, len(parts) + 1)}
            for full in paths:
                plain = full.isascii() and not {"", ".", ".."} & set(full.split("/")) and (not prefix or full.startswith(f"{prefix}/"))
                if plain and full.encode("utf-8", "surrogateescape") not in there:
                    args = _asked_of(sha, full)[2]
                    git_facts.know(("answer", str(repo_root), *args), subprocess.CompletedProcess(args, 0, "", ""))

    def entries(self, src: Source, sha: str) -> dict[str, str]:
        """Repository path -> mode, type and content id of every file of the source at one commit."""
        repo_root, prefix = self._repo_and_prefix(src)
        found: dict[str, str] = {}
        for entry in self._listing(repo_root, sha, prefix).split(b"\0"):
            meta, tab, raw = entry.partition(b"\t")
            path = raw.decode("utf-8", "replace")
            if tab and "\ufffd" not in path:
                found[path] = meta.decode("ascii")
        return found

    def _listing(self, repo_root: Path, ref: str, prefix: str) -> bytes:
        args = ["ls-tree", "-r", "-z", ref, *(["--", prefix] if prefix else [])]
        return git_facts.once(
            ("listing", str(repo_root), ref, prefix), lambda: self._bytes(repo_root, args, offline=self._offline),
        )

    def _read_blobs(
        self, src: Source, sha: str, paths: list[str], most_bytes: int | None = None,
    ) -> dict[str, bytes | None]:
        if not paths:
            return {}
        repo_root, prefix = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, sha)
        blobs: dict[str, bytes] = {}
        for entry in self._listing(repo_root, ref, prefix).split(b"\0"):
            meta, tab, path = entry.partition(b"\t")
            if tab and meta.startswith(b"100"):  # regular files only
                blobs[path.decode("utf-8", "replace")] = meta.split()[2]
        wanted = [(p, blobs[full]) for p in paths if (full := self._path_at(src, sha, p)) in blobs and not closed_name(full, src.opens_by_name)]
        ids = sorted({blob for _, blob in wanted})
        contents = (self._contents(repo_root, ids) if most_bytes is None else
                    self._limited_contents(repo_root, ids, most_bytes))
        found = {path: contents.get(blob) for path, blob in wanted}
        return {path: content for path, content in found.items() if content is None or _may_be_shown(content, path)}

    def _limited_contents(
        self, repo_root: Path, blobs: list[bytes], most_bytes: int,
    ) -> dict[bytes, bytes]:
        if not blobs:
            return {}
        found: dict[bytes, bytes] = {}
        with tempfile.TemporaryFile() as asked:
            asked.writelines(blob + b"\n" for blob in blobs)
            asked.seek(0)
            with stream_git(repo_root, ["cat-file", "--batch"], asked, offline=self._offline) as answer:
                for blob in blobs:
                    header = answer.out.readline(256).split()
                    if header == [blob, b"missing"]:
                        continue
                    if len(header) != 3 or header[:2] != [blob, b"blob"] or not header[2].isdigit():
                        raise RuntimeError(f"git cat-file could not read {blob.decode('ascii')}")
                    size = int(header[2])
                    if size <= most_bytes:
                        found[blob] = answer.out.read(size)
                        if len(found[blob]) != size:
                            raise RuntimeError("git cat-file truncated the blob")
                    else:
                        while size:
                            chunk = answer.out.read(min(size, 64 * 1024))
                            if not chunk:
                                raise RuntimeError("git cat-file truncated the blob")
                            size -= len(chunk)
                    if answer.out.read(1) != b"\n":
                        raise RuntimeError("git cat-file omitted the blob delimiter")
        return found

    def map_objects(self, src: Source, sha: str, paths: Collection[str]) -> dict[str, tuple[str, str]]:
        """Modes and blob IDs of wanted regular files and links in the commit."""
        if not paths:
            return {}
        repo_root, prefix = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, sha)
        by_full = {
            full: path for path in paths
            if (full := self._path_at(src, sha, path)) and not closed_name(full, src.opens_by_name)
        }
        found = {}
        for entry in self._listing(repo_root, ref, prefix).split(b"\0"):
            meta, tab, name = entry.partition(b"\t")
            if not tab or not (path := by_full.get(name.decode("utf-8", "replace"))):
                continue
            mode, kind, blob = meta.decode("ascii").split()
            if kind == "blob":
                found[path] = mode, blob
        return found

    def is_unity_project(self, src: Source, sha: str, paths: set[str] | None = None) -> bool:
        """Check project markers and script pairs in the pinned tree, using regular files only."""
        def detect() -> bool:
            names = set(self.list_files(src, sha)) if paths is None else paths
            markers = self.map_objects(src, sha, unity_markers(names))
            return unity_project({path for path, (mode, _) in markers.items() if mode.startswith("100")})

        return git_facts.once(("unity_project", id(self), src.name, src.location, sha), detect)

    def map_blob_size(self, src: Source, blob: str) -> int:
        if not is_commit(blob):
            raise ValueError("expected a full blob ID")
        repo_root, _ = self._repo_and_prefix(src)
        size = self._bytes(repo_root, ["cat-file", "-s", blob], offline=self._offline)
        return int(size)

    @contextmanager
    def stream_blob(self, src: Source, blob: str) -> Iterator[IO[bytes]]:
        """Open an object from Git without resolving a filesystem link."""
        if not is_commit(blob):
            raise ValueError("expected a full blob ID")
        repo_root, _ = self._repo_and_prefix(src)
        with stream_git(repo_root, ["cat-file", "blob", blob], offline=self._offline) as answer:
            yield answer.out
            # A reader may stop after a header. Check Git's status once the pipe reaches EOF.
            if not answer.out.closed and not answer.out.read(1) and answer.failed:
                raise OSError(f"git cat-file could not read blob {blob}")

    def _contents(self, repo_root: Path, blobs: list[bytes]) -> dict[bytes, bytes]:
        out = self._bytes(
            repo_root, ["cat-file", "--batch"], b"".join(blob + b"\n" for blob in blobs), offline=self._offline,
        ) if blobs else b""
        found: dict[bytes, bytes] = {}
        at = 0
        for blob in blobs:
            end = out.index(b"\n", at)
            header = out[at:end].split()
            if header == [blob, b"missing"]:
                at = end + 1
                continue
            if len(header) != 3 or header[0] != blob:
                raise RuntimeError(f"git cat-file could not read {blob.decode('ascii')}")
            size = int(header[2])
            found[blob] = out[end + 1 : end + 1 + size]
            at = end + size + 2
        return found

    def contents_here(self, src: Source, blobs: Iterable[str]) -> tuple[dict[str, bytes], list[str]]:
        """(the content of each of these blobs, those that are not in this repository). Nothing is fetched for them.

        What is no whole id of a blob counts as not there: git would take it for the name of something else.
        """
        repo_root, _ = self._repo_and_prefix(src)
        wanted = list(dict.fromkeys(blobs))
        asked = [blob for blob in wanted if is_commit(blob)]

        def answers() -> bytes:
            return self._bytes(
                repo_root, ["cat-file", "--batch"], "".join(f"{blob}\n" for blob in asked).encode("ascii"),
                _FETCH_NOTHING, offline=self._offline,
            )

        try:
            out = io.BytesIO(answers() if asked else b"")
        except RuntimeError:  # git before 2.44 stops at the first that a partial clone lacks
            listed = self._bytes(
                repo_root, ["cat-file", "--batch-all-objects", "--batch-check=%(objecttype) %(objectname)"],
                b"", _FETCH_NOTHING, offline=self._offline,
            )
            here = set(listed.decode("ascii").splitlines())
            asked = [blob for blob in asked if f"blob {blob}" in here]
            out = io.BytesIO(answers() if asked else b"")
        found: dict[str, bytes] = {}
        for blob in asked:
            match out.readline().decode("ascii", "replace").split():
                case [name, "missing"] if name == blob:
                    continue
                case [name, kind, size] if name == blob:
                    content = out.read(int(size))
                    out.readline()
                    if kind == "blob":
                        found[blob] = content
                case _:
                    raise RuntimeError(f"git cat-file gave no answer about {blob}")
        return found, [blob for blob in wanted if blob not in found]

    def blobs_ever(self, src: Source, paths: Collection[str]) -> dict[str, list[str]]:
        """Path -> the ids of the contents that the file has had up to the commit that is read, the newest first. Nothing is fetched."""
        repo_root, prefix = self._repo_and_prefix(src)
        alone = isfile(src.location)  # the source is this one file
        full = {
            (prefix if alone else f"{prefix}/{path}" if prefix else path).encode("utf-8", "surrogateescape"): path
            for path in paths if not unsafe_relpath(path)}
        found: dict[str, dict[str, None]] = {}
        args = ["log", "--full-history", "-m", "--no-renames", "--raw", "--no-abbrev", "-z", "--format=%x01%H", self._ref(repo_root, src), "--"]
        names = sorted(full)
        for start in range(0, len(names), _PATHS_AT_ONCE):
            part = [name.decode("utf-8", "surrogateescape") for name in names[start : start + _PATHS_AT_ONCE]]
            out = self._bytes(repo_root, [*args, *part], env=_FETCH_NOTHING, offline=self._offline)
            for _, blob, name in _raw_changes(io.BytesIO(out)):
                if name in full and set(blob) != {"0"}:  # those are of a commit that took the file away
                    found.setdefault(full[name], {})[blob] = None
        return {path: list(blobs) for path, blobs in found.items()}

    @staticmethod
    def _bytes(
        cwd: Path, args: list[str], given: bytes = b"", env: dict[str, str] | None = None, *, offline: bool = False,
    ) -> bytes:
        cp = run_git(cwd, args, env, offline=offline, input=given)
        if cp.returncode != 0:
            raise RuntimeError(f"git {args[0]} failed: {cp.stderr.decode('utf-8', 'replace').strip()}")
        return cp.stdout

    def not_committed(self, src: Source, files: Collection[str]) -> list[str]:
        """Those of these files of the source that the commit checked out does not hold as they are here: new, changed
        or ignored."""
        repo, prefix = self._repo_and_prefix(src)
        status = run_git(
            repo, ["status", "--porcelain", "-z", "--untracked-files=all", "--ignored=matching", "--", prefix or "."],
            env={"GIT_OPTIONAL_LOCKS": "0"},  # nothing of the user is written, the index neither
            offline=self._offline,
            text=True, encoding="utf-8", errors="replace")
        if status.returncode:
            raise RuntimeError(status.stderr.strip())
        differs, entries = [], iter(status.stdout.split("\0"))
        for entry in entries:
            if "R" in entry[:2] or "C" in entry[:2]:
                next(entries, None)  # the name it had before
            if entry:
                differs.append(entry[3:])  # a folder, with "/" at its end, stands for all in it
        placed = {name: f"{prefix}/{name}" if prefix else name for name in files}
        return sorted(name for name, path in placed.items() if any(path == one or one.endswith("/") and path.startswith(one) for one in differs))

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        repo_root, prefix = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, sha)
        args = ["ls-tree", "-r", "--name-only", "-z", ref]
        if prefix:
            args.extend(["--", prefix])
        names = git_facts.once(
            ("names", str(repo_root), ref, prefix), lambda: self._bytes(repo_root, args, offline=self._offline),
        )
        files: list[str] = []
        for raw_part in names.split(b"\0"):
            p = raw_part.decode("utf-8", errors="replace").strip()
            if not p:
                continue
            if prefix and p.startswith(prefix + "/"):
                files.append(p[len(prefix) + 1 :])
            else:
                files.append(p)
        return sorted(files)
