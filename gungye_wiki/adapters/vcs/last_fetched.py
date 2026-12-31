"""The state of a source as this machine last fetched it, for a KB that is only looked at: no server is asked."""

from __future__ import annotations

from collections.abc import Iterable
from os.path import exists, isdir  # those of Path stop with an error below a closed folder
from pathlib import Path

from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl, plain_ref

UNSETTLED = "it is read from a remote, and that state is not on this machine"


def _said(folder: Path, *args: str) -> str:
    done = run_git(folder, list(args), text=True, encoding="utf-8", errors="replace")
    return done.stdout.strip() if done.returncode == 0 else ""


def last_fetched(kb_dir: Path, places: Iterable[tuple[str, Path, str | None, bool]]) -> tuple[GitVersionControl, dict[str, str]]:
    """Reads each repository with an origin at its last fetched commit, never at local work.

    `places` are (source, folder, branch, whether it is read through git). Also returned: the sources that
    cannot be read that way, with the reason.
    """
    own = _said(kb_dir, "rev-parse", "--show-toplevel")
    pinned: dict[str, str] = {}
    closed: dict[str, str] = {}
    for name, place, branch, through_git in places:
        if not exists(place):
            closed[name] = "it is not on this machine"
            continue
        folder = place if isdir(place) else place.parent
        root = _said(folder, "rev-parse", "--show-toplevel")
        if not root or root == own or not _said(folder, "config", "--get", "remote.origin.url"):
            continue
        short = (branch or "").removeprefix("refs/heads/").removeprefix("origin/")
        ref = f"refs/remotes/origin/{plain_ref(short)}" if short else "refs/remotes/origin/HEAD"
        commit = _said(folder, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
        key = str(Path(root).resolve())
        if not through_git or not commit or pinned.get(key, commit) != commit:
            closed[name] = UNSETTLED
        else:
            pinned[key] = commit
    here = str(Path(own).resolve()) if own else ""
    return GitVersionControl(lambda root: pinned.get(str(Path(root).resolve())), lambda root: str(Path(root).resolve()) == here), closed
