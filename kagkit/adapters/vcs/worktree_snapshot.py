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
from collections.abc import Callable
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


class GitWorktreeSnapshotter:
    def __init__(self, warn: Callable[[str], None]) -> None:
        self._warn = warn
        self._trees: dict[tuple[Path, str], tuple[Path, str, str]] = {}
        self._default_branches: dict[Path, str] = {}
        self._created: list[tuple[Path, Path]] = []
        self._pinned: dict[Path, str] = {}
        self._kb_repo: Path | None = None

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
        if repo is None or repo == self._kb_repo or self._git(repo, "config", "--get", "remote.origin.url").returncode != 0:
            return None
        rel = target.relative_to(repo).as_posix()
        tree, commit, remote_branch = self._tree(name, repo, branch)
        if require_path and not (tree / rel).exists():
            self._fail(name, f"path {rel!r} does not exist on origin/{remote_branch}")
        self._warn_unread(name, repo, rel, commit, remote_branch)
        return str(tree / rel)

    def check_kb_repo(self, kb_dir: str) -> str | None:
        """Remember the KB's repository; return a note when it is behind or cannot be checked.

        Warning only: the KB checkout is never pulled or changed.
        """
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
        out = self._require(name, repo, "cannot reach origin", "ls-remote", "--symref", "origin", "HEAD")
        match = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", out, re.MULTILINE)
        if not match:
            self._fail(name, "origin has no default branch")
        return match.group(1)

    def _tree(self, name: str, repo: Path, branch: str | None) -> tuple[Path, str, str]:
        if branch in (None, "", "HEAD"):
            if repo not in self._default_branches:
                self._default_branches[repo] = self._default_branch(name, repo)
            remote_branch = self._default_branches[repo]
        else:
            remote_branch = branch.removeprefix("origin/")
        # Keyed by the remote branch, so "no branch" and its explicit name share one tree.
        if (repo, remote_branch) in self._trees:
            return self._trees[(repo, remote_branch)]
        tracking = f"refs/remotes/origin/{remote_branch}"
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

    def pinned_commit(self, repo_root: str) -> str | None:
        return self._pinned.get(git_facts.once(("resolved", repo_root), Path(repo_root).resolve))

    def close(self) -> None:
        temp_root = Path(tempfile.gettempdir()).resolve()
        while self._created:
            repo, tree = self._created.pop()
            self._git(repo, "worktree", "remove", "--force", str(tree))
            if tree.exists() and tree.parent == temp_root:
                shutil.rmtree(tree, ignore_errors=True)
            if tree.exists():
                self._warn(f"temporary worktree could not be removed: {tree}")
        self._trees.clear()
        self._default_branches.clear()
        self._pinned.clear()
