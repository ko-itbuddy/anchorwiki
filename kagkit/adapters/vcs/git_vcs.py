"""Git VersionControl adapter supporting subpaths inside a git repository."""

from __future__ import annotations

import io
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from kagkit.adapters.vcs import git_facts
from kagkit.adapters.vcs.git_env import SAFE_CONFIG, git_env
from kagkit.domain.model import Source, unsafe_relpath
from kagkit.domain.source_date import COMMIT_GONE, EXACT, NO_GIT, OR_EARLIER, UNREADABLE, SourceDate, unknown


_BLAMED = re.compile(rb"([0-9a-f]{40,64}) \d+ (\d+)(?: \d+)?")


def _blamed_lines(out: bytes) -> dict[int, tuple[int, bool, str]]:
    """Line number -> (author time, whether the history starts there, the date with its time zone).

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
        seconds, zone = int(facts[b"author-time"]), facts[b"author-tz"].decode("ascii")
        minutes = int(f"{zone[0]}1") * (int(zone[1:3]) * 60 + int(zone[3:5]))
        when = datetime.fromtimestamp(seconds, timezone(timedelta(minutes=minutes)))
        dated[commit] = (seconds, b"boundary" in facts, when.isoformat())
    return {line: dated[commit] for line, commit in lines.items()}


def _newest(lines: list[tuple[int, bool, str]]) -> SourceDate:
    _, starts_there, at = max(lines)
    return SourceDate(at, OR_EARLIER if starts_there else EXACT)


class GitVersionControl:
    name = "git"

    def __init__(
        self,
        pinned_commit: Callable[[str], str | None] | None = None,
        is_kb_repo: Callable[[str], bool] | None = None,
    ) -> None:
        self._pinned_commit = pinned_commit
        self._is_kb_repo = is_kb_repo

    def _pinned(self, repo_root: Path) -> str | None:
        return self._pinned_commit(str(repo_root)) if self._pinned_commit else None

    def _ref(self, repo_root: Path, src: Source, ref: str | None = None) -> str:
        """Resolve a ref name; in a snapshot the source branch means the fetched remote commit.

        A worktree shares refs with the user's repository, so the branch name there
        would still resolve to the stale local branch.
        """
        pinned = self._pinned(repo_root)
        if pinned and ref in (None, "", "HEAD", src.main_branch):
            return pinned
        return ref or src.main_branch or "HEAD"

    def _run(self, cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        if args[0] == "fetch":
            git_facts.forget()
            return self._spawn(cwd, args)
        # Every other call here only reads, and the arguments name exactly what is read.
        return git_facts.once(("git", str(cwd), *args), lambda: self._spawn(cwd, args))

    def _spawn(self, cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *SAFE_CONFIG, *args],
            cwd=str(cwd),
            env=git_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def _repo_and_prefix(self, src: Source) -> tuple[Path, str]:
        return git_facts.once(("repo", src.location), lambda: self._locate(src))

    def _locate(self, src: Source) -> tuple[Path, str]:
        loc = Path(src.location).resolve()
        search_dir = loc if loc.is_dir() else loc.parent
        cp = self._run(search_dir, ["rev-parse", "--show-toplevel"])
        if cp.returncode != 0:
            raise RuntimeError(f"not a git repository: {src.location} ({cp.stderr.strip()})")
        repo_root = Path(cp.stdout.strip()).resolve()
        try:
            rel = loc.relative_to(repo_root).as_posix()
        except ValueError:
            rel = ""
        if rel == ".":
            rel = ""
        return repo_root, rel

    def _full_repo_path(self, prefix: str, rel_path: str) -> str:
        if unsafe_relpath(rel_path):
            raise ValueError(f"path leaves the source: {rel_path!r}")
        clean = rel_path.replace("\\", "/")
        while clean.startswith("./"):
            clean = clean[2:]
        clean = clean.lstrip("/")
        if not prefix:
            return clean
        if clean == prefix or clean.startswith(prefix + "/"):
            return clean
        return f"{prefix}/{clean}" if clean else prefix

    def fetch(self, src: Source) -> tuple[bool, str]:
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError as exc:
            return False, str(exc)
        pinned = self._pinned(repo_root)
        if pinned:
            return True, pinned  # already fetched when the snapshot was made
        # The KB's own repository is read from its working tree and needs no network.
        local = self._is_kb_repo is not None and self._is_kb_repo(str(repo_root))
        remotes = self._run(repo_root, ["remote"])
        if not local and remotes.returncode == 0 and remotes.stdout.strip():
            # Best-effort fetch from origin if configured.
            cp = self._run(repo_root, ["fetch", "--quiet", "--refmap=", "origin", "+refs/heads/*:refs/remotes/origin/*"])
            if cp.returncode != 0:
                return False, f"git fetch failed: {cp.stderr.strip()}"
        branch = src.main_branch or "HEAD"
        rev = self._run(repo_root, ["rev-parse", "--verify", f"{branch}^{{commit}}"])
        if rev.returncode != 0:
            return False, f"branch/commit {branch!r} not found in {repo_root}"
        return True, rev.stdout.strip()

    def head(self, src: Source, branch: str | None = None) -> str:
        repo_root, _ = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, branch)
        cp = self._run(repo_root, ["rev-parse", "--verify", f"{ref}^{{commit}}"])
        if cp.returncode != 0:
            raise RuntimeError(f"cannot resolve {ref!r}: {cp.stderr.strip()}")
        return cp.stdout.strip()

    def settled_head(self, src: Source) -> str | None:
        """The commit `head` names and the subfolder read from it (`<commit>[:<folder>]`).

        None in a shallow clone: its history may still grow.
        """
        repo_root, prefix = self._repo_and_prefix(src)
        name = f"{self._ref(repo_root, src)}^{{commit}}"
        cp = self._run(repo_root, ["rev-parse", "--is-shallow-repository", name])
        shallow, _, commit = cp.stdout.strip().partition("\n")
        if cp.returncode != 0 or shallow != "false" or not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            return None
        # The rest of the command must read this commit, even if the branch moves meanwhile.
        args = ["rev-parse", "--verify", name]
        git_facts.know(("git", str(repo_root), *args), subprocess.CompletedProcess(args, 0, commit + "\n", ""))
        if self.head(src) != commit:
            return None
        return f"{commit}:{prefix}" if prefix else commit

    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool:
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError:
            return False
        ref = self._ref(repo_root, src, branch)
        cp = self._run(repo_root, ["merge-base", "--is-ancestor", sha, ref])
        return cp.returncode == 0

    def ancestry(self, src: Source, sha: str, branch: str | None = None) -> bool | None:
        """True/False when git can decide, None when it cannot (shallow clone, git error)."""
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError:
            return None
        ref = self._ref(repo_root, src, branch)
        cp = self._run(repo_root, ["merge-base", "--is-ancestor", sha, ref])
        if cp.returncode == 0:
            return True
        if self._run(repo_root, ["rev-parse", "--is-shallow-repository"]).stdout.strip() != "false":
            return None
        unknown_commit = "Not a valid" in cp.stderr or "bad object" in cp.stderr
        return False if cp.returncode == 1 or unknown_commit else None

    def exists(self, src: Source, sha: str, rel_path: str) -> bool:
        repo_root, prefix = self._repo_and_prefix(src)
        cp = self._run(repo_root, ["ls-tree", "--name-only", sha, "--", self._full_repo_path(prefix, rel_path)])
        if cp.returncode != 0:
            raise RuntimeError(f"git ls-tree failed: {cp.stderr.strip()}")
        return bool(cp.stdout.strip())

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        repo_root, prefix = self._repo_and_prefix(src)
        full_rel = self._full_repo_path(prefix, rel_path)
        cp = self._run(repo_root, ["show", f"{sha}:{full_rel}"])
        if cp.returncode != 0:
            raise FileNotFoundError(f"git show {sha}:{full_rel} failed: {cp.stderr.strip()}")
        return cp.stdout

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        repo_root, prefix = self._repo_and_prefix(src)
        full_rel = self._full_repo_path(prefix, rel_path)
        cp = self._run(repo_root, ["rev-parse", f"{sha}:{full_rel}"])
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
        return self._run(repo_root, ["cat-file", "-e", f"{sha}^{{commit}}"]).returncode == 0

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
        full_rel = self._full_repo_path(prefix, rel_path)
        args = ["log", "--full-history", "-m", "--no-renames", "--format=%H", self._ref(repo_root, src)]
        commits = dict.fromkeys(self._read(repo_root, [*args, "--", full_rel]).split())
        by_content: dict[str, str] = {}
        for commit in commits:
            if blob := self.blob_at(src, commit, rel_path):
                by_content.setdefault(blob, commit)
        return list(by_content.values())

    def blob_at(self, src: Source, sha: str, rel_path: str) -> str | None:
        repo_root, prefix = self._repo_and_prefix(src)
        spec = f"{sha}:{self._full_repo_path(prefix, rel_path)}"
        cp = self._run(repo_root, ["rev-parse", "--verify", "--quiet", spec])
        return cp.stdout.strip() if cp.returncode == 0 else None

    def versions(self, src: Source, rel_path: str) -> list[str]:
        try:
            repo_root, prefix = self._repo_and_prefix(src)
        except RuntimeError:
            return []
        full_rel = prefix if Path(src.location).is_file() else self._full_repo_path(prefix, rel_path)
        log = self._run(repo_root, ["log", "-n", "30", "--format=%H", "--", full_rel])
        shown = (self._run(repo_root, ["show", f"{sha}:{full_rel}"]) for sha in log.stdout.split())
        return [cp.stdout for cp in shown if cp.returncode == 0]

    def line_dates(
        self, src: Source, sha: str, rel_path: str, ranges: list[tuple[int, int]]
    ) -> dict[tuple[int, int], SourceDate]:
        """`git blame` of all ranges in one process: the newest author date in each range."""
        wanted = sorted(set(ranges))
        try:
            repo_root, prefix = self._repo_and_prefix(src)
        except RuntimeError:
            return dict.fromkeys(wanted, unknown(NO_GIT))
        if not wanted:
            return {}
        # A hidden first commit and a user's list of commits to skip would both change the date.
        args = ["-c", "blame.showRoot=false", "blame", "--porcelain", "--no-textconv", "--ignore-revs-file="]
        args += [part for start, end in wanted for part in ("-L", f"{start},{end}")]
        try:
            out = self._bytes(repo_root, [*args, sha, "--", self._full_repo_path(prefix, rel_path)])
        except (RuntimeError, OSError):
            if len(wanted) > 1:  # one range outside the file must not hide the others
                return {r: self.line_dates(src, sha, rel_path, [r])[r] for r in wanted}
            return {wanted[0]: unknown(UNREADABLE if self.has_commit(src, sha) else COMMIT_GONE)}
        by_line = _blamed_lines(out)
        found = {}
        for start, end in wanted:
            lines = [by_line[n] for n in range(start, end + 1) if n in by_line]
            found[start, end] = _newest(lines) if lines else unknown(UNREADABLE)
        return found

    def read_files(self, src: Source, sha: str, paths: list[str]) -> dict[str, bytes]:
        """Contents of many files of one commit from two git processes; symlinks are left out."""
        return {path: content for path, (_, content) in self._read_blobs(src, sha, paths).items()}

    def prefetch(self, src: Source, sha: str, paths: list[str]) -> None:
        """Read these files of one commit at once, so that `exists`, `show` and `blob_sha` need no
        process of their own in this command. What cannot be read here is left to them."""
        if not git_facts.active():
            return
        try:
            repo_root, prefix = self._repo_and_prefix(src)
            found = self._read_blobs(src, sha, sorted(set(paths)))
        except (RuntimeError, ValueError, OSError):
            return
        for path, (blob, content) in found.items():
            full = self._full_repo_path(prefix, path)
            # As `_spawn` decodes it: UTF-8, every line end as "\n".
            text = io.TextIOWrapper(io.BytesIO(content), encoding="utf-8", errors="replace").read()
            for args, out in (
                (["show", f"{sha}:{full}"], text),
                (["rev-parse", f"{sha}:{full}"], f"{blob}\n"),
                (["ls-tree", "--name-only", sha, "--", full], f"{full}\n"),
            ):
                git_facts.know(("git", str(repo_root), *args), subprocess.CompletedProcess(args, 0, out, ""))

    def entries(self, src: Source, sha: str) -> dict[str, str]:
        """Mode, type and content id of every path below the source at one commit."""
        repo_root, prefix = self._repo_and_prefix(src)
        found: dict[str, str] = {}
        for entry in self._listing(repo_root, sha, prefix).split(b"\0"):
            meta, tab, raw = entry.partition(b"\t")
            path = raw.decode("utf-8", "replace")
            if tab and "\ufffd" not in path and (not prefix or path.startswith(prefix + "/")):
                found[path[len(prefix) + 1 :] if prefix else path] = meta.decode("ascii")
        return found

    def _listing(self, repo_root: Path, ref: str, prefix: str) -> bytes:
        args = ["ls-tree", "-r", "-z", ref, *(["--", prefix] if prefix else [])]
        return git_facts.once(("listing", str(repo_root), ref, prefix), lambda: self._bytes(repo_root, args))

    def _read_blobs(self, src: Source, sha: str, paths: list[str]) -> dict[str, tuple[str, bytes]]:
        if not paths:
            return {}
        repo_root, prefix = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, sha)
        blobs: dict[str, bytes] = {}
        for entry in self._listing(repo_root, ref, prefix).split(b"\0"):
            meta, tab, path = entry.partition(b"\t")
            if tab and meta.startswith(b"100"):  # regular files only
                blobs[path.decode("utf-8", "replace")] = meta.split()[2]
        wanted = [(p, blobs[full]) for p in paths if (full := self._full_repo_path(prefix, p)) in blobs]
        out = self._bytes(repo_root, ["cat-file", "--batch"], b"".join(blob + b"\n" for _, blob in wanted))
        found: dict[str, tuple[str, bytes]] = {}
        at = 0
        for path, blob in wanted:
            end = out.index(b"\n", at)
            header = out[at:end].split()
            if len(header) != 3 or header[0] != blob:
                raise RuntimeError(f"git cat-file could not read {path}")
            size = int(header[2])
            found[path] = blob.decode("ascii"), out[end + 1 : end + 1 + size]
            at = end + size + 2
        return found

    @staticmethod
    def _bytes(cwd: Path, args: list[str], given: bytes = b"") -> bytes:
        cp = subprocess.run(
            ["git", *SAFE_CONFIG, *args], cwd=str(cwd), env=git_env(), input=given, capture_output=True, check=False
        )
        if cp.returncode != 0:
            raise RuntimeError(f"git {args[0]} failed: {cp.stderr.decode('utf-8', 'replace').strip()}")
        return cp.stdout

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        repo_root, prefix = self._repo_and_prefix(src)
        ref = self._ref(repo_root, src, sha)
        args = ["git", *SAFE_CONFIG, "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "-z", ref]
        if prefix:
            args.extend(["--", prefix])
        cp = subprocess.run(args, cwd=str(repo_root), env=git_env(), capture_output=True, check=False)
        if cp.returncode != 0:
            raise RuntimeError(f"git ls-tree {ref} failed: {cp.stderr.decode('utf-8', 'replace').strip()}")
        files: list[str] = []
        for raw_part in cp.stdout.split(b"\0"):
            p = raw_part.decode("utf-8", errors="replace").strip()
            if not p:
                continue
            if prefix and p.startswith(prefix + "/"):
                files.append(p[len(prefix) + 1 :])
            else:
                files.append(p)
        return sorted(files)
