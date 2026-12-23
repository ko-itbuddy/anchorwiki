"""The hook that git starts before a push, in the repository of a KB, and what such a push holds."""

from __future__ import annotations

import os
import re
import shlex
import tomllib
from pathlib import Path

from kagkit.adapters.vcs.git_env import run_git
from kagkit.domain.publicity import kb_folders
from kagkit.ports.push_check import PushedKB

MARK = "# AnchorWiki push check 1"
BESIDE = "anchorwiki-pre-push"  # our file in the shared git folder when `pre-push` belongs to someone else

# What to add to another pre-push hook written for sh. Such a hook (git-lfs has one) reads the same
# input, so it is kept and given back. On a computer without our file the line does nothing.
LINE = (
    f'f="$(git rev-parse --git-common-dir)/{BESIDE}"; if [ -f "$f" ]; then t=$(mktemp); cat >"$t"; '
    'sh "$f" "$@" <"$t" || { rm -f "$t"; exit 1; }; exec <"$t"; rm -f "$t"; fi'
)

_TEXT = """#!/bin/sh
{mark}
# Stops a push that would bring a knowledge base into a public repository.
# To take it out, in the folder of AnchorWiki: uv run scripts/push_check.py --remove --kb <dir>
root={root}
why='uv or AnchorWiki was not found'
if [ -f "$root/scripts/push_check.py" ] && command -v uv >/dev/null 2>&1; then
  # The two names keep git for Windows from rewriting an address that looks like a path.
  MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' uv run --quiet --project "$root" "$root/scripts/push_check.py" --hook "$1" "$2"
  code=$?
  [ "$code" -eq 0 ] && exit 0
  [ "$code" -eq 3 ] && exit 1
  why="it ended with $code"
fi
echo "AnchorWiki WARN: 공개 저장소로 올리는지 확인하지 못했습니다($why). push는 그대로 진행합니다." >&2
echo "AnchorWiki WARN: this push was not checked ($why); it goes on." >&2
exit 0
"""


def hook_text(root: str) -> str:
    return _TEXT.format(mark=MARK, root=shlex.quote(root))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


class GitPushHook:
    """See `PushHook`."""

    def __init__(self, kb_dir: Path, root: Path) -> None:
        self.kb_dir, self.root = kb_dir, root.as_posix()
        said = self._lines("rev-parse", "--git-common-dir")
        self.common = (kb_dir / said[0]).resolve() if said else None
        self.repository = str(self.common or "")

    def _lines(self, *args: str) -> list[str]:
        done = run_git(self.kb_dir, list(args), text=True, encoding="utf-8", errors="surrogateescape")
        return done.stdout.splitlines() if done.returncode == 0 else []

    def _hooks(self) -> Path:
        """Where git looks for hooks."""
        assert self.common is not None
        named = self._lines("config", "--get-all", "--type=path", "core.hooksPath")[:-1]  # the last one is our own, see `git_env`
        if not named:
            return self.common / "hooks"
        top = self._lines("rev-parse", "--show-toplevel")
        return (Path(top[0] if top else self.kb_dir) / named[-1]).resolve()

    def _own(self, path: Path) -> bool:
        return not path.is_symlink() and MARK in _read(path).splitlines()[:3]

    def state(self) -> str:
        assert self.common is not None
        hook = self._hooks() / "pre-push"
        if hook.parent == self.common / "hooks":
            if self._own(hook):
                return "there"
            if not os.path.lexists(hook):
                return "missing"
        # husky starts `.husky/pre-push` from a file of the same name in `.husky/_`.
        return "there" if any(BESIDE in _read(path) for path in (hook, hook.parent.parent / "pre-push")) else "foreign"

    def put(self) -> None:
        assert self.common is not None
        hook, text = self.common / "hooks" / "pre-push", hook_text(self.root)
        if self._hooks() != hook.parent or os.path.lexists(hook) and not self._own(hook):
            hook = self.common / BESIDE
        there = _read(hook)
        if there == text or self._of_another_clone(there):
            return
        hook.parent.mkdir(exist_ok=True)
        new = hook.with_name(f"{hook.name}.{os.getpid()}")
        try:
            new.write_text(text, encoding="utf-8", newline="\n")
            new.chmod(0o755)
            os.replace(new, hook)
        finally:
            new.unlink(missing_ok=True)

    @staticmethod
    def _of_another_clone(text: str) -> bool:
        """The same hook of another AnchorWiki folder that is still there does the same."""
        named = re.search(r"^root=(.*)$", text, re.MULTILINE)
        try:
            root = "".join(shlex.split(named[1])) if named else ""
        except ValueError:
            return False
        return bool(root) and text == hook_text(root) and (Path(root) / "scripts" / "push_check.py").is_file()

    def take_out(self) -> bool:
        assert self.common is not None
        ours = [path for path in (self.common / "hooks" / "pre-push", self.common / BESIDE) if self._own(path)]
        for path in ours:
            path.unlink()
        return bool(ours)

    def push_addresses(self) -> list[str]:
        """As they are written in the settings: `url.<base>.insteadOf` is not followed. (A push itself names the real address.)"""
        return [
            address for name in self._lines("remote")
            for address in self._lines("config", "--get-all", f"remote.{name}.pushurl") or self._lines("config", "--get-all", f"remote.{name}.url")
        ]


def kbs_in_checkout(top: Path) -> list[Path]:
    """The KBs that lie here now, found without git."""
    found = []
    for folder, below, files in os.walk(top):
        below[:] = sorted(name for name in below if not name.startswith(".") and name != "node_modules")
        if "kb.toml" in files and "dumps" in below:
            found.append(Path(folder))
            below.clear()
    return found


class GitPushedTrees:
    """See `PushedTrees`."""

    def __init__(self, repository: Path) -> None:
        self.repository = repository

    def _bytes(self, *args: str) -> bytes:
        done = run_git(self.repository, list(args))
        if done.returncode != 0:
            raise RuntimeError(f"git {args[0]} could not read what is pushed")
        return done.stdout

    def kbs(self, commit: str) -> list[PushedKB]:
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise ValueError("git named something that is no commit")
        names = self._bytes("ls-tree", "-r", "-z", "--name-only", commit).decode("utf-8", "surrogateescape").split("\0")
        return [PushedKB(folder, self._config(commit, folder)) for folder in kb_folders(names)]

    def _config(self, commit: str, folder: str) -> dict | None:
        text = self._bytes("cat-file", "blob", f"{commit}:{folder}{'/' if folder else ''}kb.toml")
        try:
            return tomllib.loads(text.decode("utf-8"))
        except ValueError:
            return None
