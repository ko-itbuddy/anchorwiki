"""SourceSnapshotter adapter: fetch origin, then read from a detached temporary worktree.

The user's checkout and branches are never touched. Only the directories created by
this object are ever removed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from kagkit.adapters.vcs import git_facts
from kagkit.adapters.vcs.git_env import SAFE_CONFIG, git_env
from kagkit.domain.model import SourceUnreachableError

_TIMEOUT_SECONDS = 120
# No auto gc/maintenance (it prunes worktrees), no user hooks, full checkout.
_GIT_SAFE_CONFIG = (
    *SAFE_CONFIG,
    "-c", "gc.auto=0",
    "-c", "maintenance.auto=false",
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "core.sparseCheckout=false",
)


_AT_ONCE = 6  # repositories asked at the same time; more could be refused by a git server


def _short(branch: str | None) -> str:
    """The remote branch a source names, "" for the default one."""
    return "" if branch in (None, "", "HEAD") else branch.removeprefix("origin/")


class GitWorktreeSnapshotter:
    def __init__(self, warn: Callable[[str], None]) -> None:
        self._warn = warn
        self._trees: dict[tuple[Path, str], tuple[Path, str, str]] = {}
        self._default_branches: dict[Path, str] = {}
        self._created: list[tuple[Path, Path]] = []
        self._pinned: dict[Path, str] = {}
        self._kb_repo: Path | None = None
        self._kb_notes: dict[str, str | None] = {}
        self._tips: dict[tuple[Path, str], str] = {}  # what origin said in this command
        self._unreachable: dict[Path, str] = {}
        self._read: dict[str, tuple[str, str]] = {}

    def _git(self, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        env = git_env()
        try:
            return subprocess.run(
                ["git", *_GIT_SAFE_CONFIG, *args],
                cwd=str(repo),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return subprocess.CompletedProcess(list(args), 127, "", str(exc))

    def _require(self, name: str, repo: Path, what: str, *args: str) -> str:
        cp = self._git(repo, *args)
        if cp.returncode != 0:
            self._fail(name, f"{what}: {cp.stderr.strip()}")
        return cp.stdout.strip()

    def _fail(self, name: str, reason: str) -> None:
        reason = re.sub(r"://[^/@\s']+@", "://", reason)
        raise SourceUnreachableError(
            f"source {name!r}: cannot read the latest remote state ({reason}); local content was not used"
        )

    def _repo_root(self, name: str, location: Path) -> Path | None:
        probe = location if location.is_dir() else location.parent
        while not probe.exists():
            probe = probe.parent
        cp = self._git(probe, "rev-parse", "--show-toplevel")
        if cp.returncode == 0:
            return Path(cp.stdout.strip()).resolve()
        in_checkout = any((d / ".git").exists() for d in (probe, *probe.parents))
        if in_checkout:
            self._fail(name, f"git cannot open the repository: {cp.stderr.strip()}")
        return None

    def snapshot(
        self, name: str, location: str, branch: str | None, *, kb_dir: str, require_path: bool
    ) -> str | None:
        """Return the path to read instead of `location`, or None when it is not a git/origin source."""
        target = Path(location).resolve()
        repo = self._repo_root(name, target)
        # Sources in the KB's own repository move with the KB: read the working tree.
        if repo is None or repo == self._kb_repo or not self._has_origin(repo):
            return None
        rel = target.relative_to(repo).as_posix()
        tree, commit, remote_branch = self._tree(name, repo, branch)
        if require_path and not (tree / rel).exists():
            self._fail(name, f"path {rel!r} does not exist on origin/{remote_branch}")
        self._warn_unread(name, repo, rel, commit, remote_branch)
        self._read[name] = (commit, git_facts.once(
            ("committed", str(repo), commit), lambda: self._git(repo, "log", "-1", "--format=%cI", commit).stdout.strip()
        ))
        return str(tree / rel)

    def prepare(self, kb_dir: str, places: Sequence[tuple[str, str | None]]) -> None:
        """Ask the remotes of the KB and of every (location, branch) at once.

        Nothing is skipped: each remote is asked for its tips, in one connection for all branches of a
        repository, and a branch is fetched when its tip is not the commit that is already here.
        A failure is kept and raised by the `snapshot` of the source it belongs to.
        """
        jobs: dict[str, list[Callable[[], object]]] = {}
        try:
            self._kb_repo = self._repo_root("KB", Path(kb_dir).resolve())
        except SourceUnreachableError:
            self._kb_repo = None
        if self._kb_repo is not None:
            jobs.setdefault(self._common_dir(self._kb_repo), []).append(lambda: self.check_kb_repo(kb_dir))
        wanted: dict[Path, set[str]] = {}
        for location, branch in places:
            try:
                repo = self._repo_root("", Path(location).resolve())
            except SourceUnreachableError:
                continue  # `snapshot` says it again, with the name of the source
            if repo is not None and repo != self._kb_repo and self._has_origin(repo):
                wanted.setdefault(repo, set()).add(_short(branch))
        for repo, branches in wanted.items():
            jobs.setdefault(self._common_dir(repo), []).append(lambda r=repo, b=sorted(branches): self._read_ahead(r, b))
        if jobs:
            # Worktrees of one repository share its refs, so their jobs run one after another.
            with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(jobs))) as pool:
                list(pool.map(lambda mine: [job() for job in mine], jobs.values()))
        git_facts.forget()

    def _read_ahead(self, repo: Path, branches: list[str]) -> None:
        self._ask(repo, branches)
        for branch in branches:
            try:
                self._tree("", repo, branch)
            except SourceUnreachableError:
                pass  # `snapshot` tries again and names the source

    def _common_dir(self, repo: Path) -> str:
        out = self._git(repo, "rev-parse", "--git-common-dir").stdout.strip()
        return str((repo / out).resolve())

    def _has_origin(self, repo: Path) -> bool:
        return self._git(repo, "config", "--get", "remote.origin.url").returncode == 0

    def _ask(self, repo: Path, branches: Sequence[str]) -> str:
        """Ask origin once for its default branch and the tips of `branches`; the error text, if any."""
        if repo in self._unreachable:
            return self._unreachable[repo]  # do not wait for the same remote twice
        refs = [f"refs/heads/{b}" for b in branches if b]
        cp = self._git(repo, "ls-remote", "--symref", "origin", "HEAD", *refs)
        if cp.returncode != 0:
            self._unreachable[repo] = cp.stderr.strip() or f"git ls-remote exit {cp.returncode}"
            return self._unreachable[repo]
        if match := re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", cp.stdout, re.MULTILINE):
            self._default_branches[repo] = match.group(1)
        for sha, name in re.findall(r"^([0-9a-f]{40,64})\t(\S+)$", cp.stdout, re.MULTILINE):
            if name == "HEAD" and repo in self._default_branches:
                self._tips[(repo, self._default_branches[repo])] = sha
            elif name.startswith("refs/heads/"):
                self._tips[(repo, name.removeprefix("refs/heads/"))] = sha
        return ""

    def _here(self, repo: Path, ref: str) -> str:
        cp = self._git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        return cp.stdout.strip() if cp.returncode == 0 else ""

    def check_kb_repo(self, kb_dir: str) -> str | None:
        """Remember the KB's repository; return a note when it is behind or cannot be checked.

        Warning only: the KB checkout is never pulled or changed. The remote is asked once.
        """
        if kb_dir not in self._kb_notes:
            self._kb_notes[kb_dir] = self._check_kb_repo(kb_dir)
        return self._kb_notes[kb_dir]

    def _check_kb_repo(self, kb_dir: str) -> str | None:
        unchecked = "KB repository: the remote could not be checked; the KB may be out of date"
        try:
            repo = self._repo_root("KB", Path(kb_dir).resolve())
        except SourceUnreachableError:
            return unchecked
        self._kb_repo = repo
        if repo is None:
            return None
        branch = self._git(repo, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
        remote = self._git(repo, "config", "--get", f"branch.{branch}.remote").stdout.strip()
        merge = self._git(repo, "config", "--get", f"branch.{branch}.merge").stdout.strip()
        if not (branch and remote and merge):
            return None
        tracking = self._git(repo, "rev-parse", "--symbolic-full-name", f"{branch}@{{upstream}}").stdout.strip()
        if not tracking:
            return unchecked
        if remote != ".":
            cp = self._git(repo, "ls-remote", remote, merge)
            tip = next((line.split("\t")[0] for line in cp.stdout.splitlines() if line.endswith(f"\t{merge}")), "")
            if cp.returncode == 0 and not (tip and tip == self._here(repo, tracking)):
                cp = self._git(
                    repo, "fetch", "--quiet", "--no-prune", "--no-tags", "--no-recurse-submodules", "--refmap=",
                    remote, f"+{merge}:{tracking}",
                )
            if cp.returncode != 0:
                return unchecked
        behind = self._git(repo, "rev-list", "--count", f"HEAD..{tracking}").stdout.strip()
        if behind in ("", "0"):
            return None
        return f"KB repository is {behind} commit(s) behind its upstream; the answer uses the local checkout"

    def is_kb_repo(self, repo_root: str) -> bool:
        return self._kb_repo == Path(repo_root).resolve()

    def _default_branch(self, name: str, repo: Path) -> str:
        if repo not in self._default_branches and (error := self._ask(repo, ())):
            self._fail(name, f"cannot reach origin: {error}")
        if repo not in self._default_branches:
            self._fail(name, "origin has no default branch")
        return self._default_branches[repo]

    def _tree(self, name: str, repo: Path, branch: str | None) -> tuple[Path, str, str]:
        remote_branch = _short(branch) or self._default_branch(name, repo)
        # Keyed by the remote branch, so "no branch" and its explicit name share one tree.
        if (repo, remote_branch) in self._trees:
            return self._trees[(repo, remote_branch)]
        tracking = f"refs/remotes/origin/{remote_branch}"
        if (repo, remote_branch) not in self._tips:
            if error := self._ask(repo, [remote_branch]):
                self._fail(name, f"cannot reach origin: {error}")
        tip = self._tips.get((repo, remote_branch), "")
        if not tip or tip != self._here(repo, tracking):
            self._require(
                name, repo, f"git fetch of branch {remote_branch!r} failed",
                "fetch", "--quiet", "--no-prune", "--no-tags", "--no-recurse-submodules", "--refmap=",
                "origin", f"+refs/heads/{remote_branch}:{tracking}",
            )
        commit = self._require(
            name, repo, f"origin/{remote_branch} not found", "rev-parse", "--verify", f"{tracking}^{{commit}}"
        )
        tree = Path(tempfile.mkdtemp(prefix="kag-snapshot-")).resolve()
        self._created.append((repo, tree))
        self._require(
            name, repo, "git worktree add failed", "worktree", "add", "--quiet", "--detach", str(tree), commit
        )
        self._pinned[tree] = commit
        self._trees[(repo, remote_branch)] = (tree, commit, remote_branch)
        git_facts.forget()
        return tree, commit, remote_branch

    def _warn_unread(self, name: str, repo: Path, rel: str, commit: str, branch: str) -> None:
        spec = f":(literal){rel}"
        unread = bool(self._git(repo, "--no-optional-locks", "status", "--porcelain", "--", spec).stdout.strip())
        for ref in ("HEAD", f"refs/heads/{branch}"):
            cp = self._git(repo, "log", "-1", "--format=%H", f"{commit}..{ref}", "--", spec)
            unread = unread or (cp.returncode == 0 and bool(cp.stdout.strip()))
        if unread:
            self._warn(f"source {name!r}: uncommitted or unpushed changes under {repo / rel} were not read")
        listing = self._git(repo, "ls-tree", "-r", commit, "--", spec).stdout
        if any(line.startswith("160000 ") for line in listing.splitlines()):
            self._warn(f"source {name!r}: submodule contents under {repo / rel} were not read")

    def commits_read(self) -> dict[str, tuple[str, str]]:
        """Source -> the commit it is read at and when that was committed (ISO 8601)."""
        return dict(self._read)

    def pinned_commit(self, repo_root: str) -> str | None:
        return self._pinned.get(git_facts.once(("resolved", repo_root), Path(repo_root).resolve))

    def close(self) -> None:
        temp_root = Path(tempfile.gettempdir()).resolve()
        mine: dict[Path, list[Path]] = {}
        while self._created:
            repo, tree = self._created.pop()
            mine.setdefault(repo, []).append(tree)

        def remove(repo: Path) -> None:
            for tree in mine[repo]:
                self._git(repo, "worktree", "remove", "--force", str(tree))

        if mine:
            with ThreadPoolExecutor(max_workers=min(_AT_ONCE, len(mine))) as pool:
                list(pool.map(remove, mine))
        for tree in (t for trees in mine.values() for t in trees):
            if tree.exists() and tree.parent == temp_root:
                shutil.rmtree(tree, ignore_errors=True)
            if tree.exists():
                self._warn(f"temporary worktree could not be removed: {tree}")
        self._trees.clear()
        self._default_branches.clear()
        self._kb_notes.clear()
        self._tips.clear()
        self._unreachable.clear()
        self._read.clear()
        self._pinned.clear()
