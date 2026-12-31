"""Commit visibility for cited evidence."""

from __future__ import annotations

from pathlib import Path

from gungye_wiki.adapters.vcs.git_env import repository_at, run_git
from gungye_wiki.adapters.vcs.git_facts import once
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.signs import is_commit


def _origin_tips(repo: Path) -> tuple[str, ...] | None:
    found = run_git(repo, ["for-each-ref", "refs/remotes/origin/"], offline=True)
    if found.returncode:
        return None
    return tuple(sorted(set(found.stdout.decode("ascii").split())))


def _commit_state(repo: Path, sha: str, has_origin: bool) -> str:
    if run_git(repo, ["cat-file", "-e", f"{sha}^{{commit}}"], offline=True).returncode:
        return "missing"
    tips = once(("origin-commits", str(repo)), lambda: _origin_tips(repo))
    if tips is None or not (tips or has_origin):
        return ""
    results = set()
    for tip in tips:
        status = run_git(repo, ["merge-base", "--is-ancestor", sha, tip], offline=True).returncode
        if status == 0:
            return "reachable"
        results.add(status)
    shallow = run_git(repo, ["rev-parse", "--is-shallow-repository"], offline=True)
    if results <= {1} and shallow.stdout.strip() == b"false":
        return "local_only"
    return ""


class CitedGit(GitVersionControl):
    def cited_commit_state(self, src: Source, sha: str) -> str:
        if not is_commit(sha):
            return ""
        folder = Path(src.location)
        if not folder.is_dir() or (repo := repository_at(folder)) is None:
            return ""
        return once(("cited-commit", str(repo.top), sha), lambda: _commit_state(repo.top, sha, bool(repo.settings.get("remote.origin.url"))))
