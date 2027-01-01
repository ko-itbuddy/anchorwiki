"""The hook that git starts before a push, in the repository of a KB, and what such a push holds."""

from __future__ import annotations

import os
import shlex
import tomllib
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import quote

from gungye_wiki.adapters.system.on_path import FULL_FOLDERS
from gungye_wiki.adapters.vcs.git_env import NotAccepted, run_git
from gungye_wiki.adapters.vcs.trust import trust_file
from gungye_wiki.domain.model import UntrustedRepositoryError
from gungye_wiki.domain.peers import identity_of, identity_problems
from gungye_wiki.domain.publicity import kb_configs
from gungye_wiki.domain.signs import is_commit
from gungye_wiki.ports.push_check import NO_ID, NotSeen, PushedKB

MARK = "# Gungye Wiki push check 1"
BESIDE = "gungye-wiki-pre-push"  # our file in the shared git folder when `pre-push` belongs to someone else

# What to add to another pre-push hook written for sh. Such a hook (git-lfs has one) reads the same
# input, so it is kept and given back. On a computer without our file the line does nothing.
LINE = (
    f'f="$(git rev-parse --git-common-dir)/{BESIDE}"; if [ -f "$f" ]; then t=$(mktemp); cat >"$t"; '
    'sh "$f" "$@" <"$t" || { rm -f "$t"; exit 1; }; exec <"$t"; rm -f "$t"; fi'
)
LEGACY_BESIDE = "anchorwiki-pre-push"
LEGACY_LINE = LINE.replace(BESIDE, LEGACY_BESIDE)

_TEXT = """#!/bin/sh
{mark}
# Stops a push that would bring a knowledge base into a public repository.
# To switch it off, in the folder of Gungye Wiki: uv run scripts/push_check.py --off --kb <dir>
root={root}
why='uv or Gungye Wiki was not found'
# The pushed repository may hold a file named uv; an empty or relative entry of PATH leads there.
{full_folders}if [ -f "$root/scripts/push_check.py" ] && command -v uv >/dev/null 2>&1; then
  # The two names keep git for Windows from rewriting an address that looks like a path.
  MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' uv run --quiet --project "$root" "$root/scripts/push_check.py" --hook "$1" "$2"
  code=$?
  [ "$code" -eq 0 ] && exit 0
  [ "$code" -eq 3 ] && exit 1
  why="it ended with $code"
else
  case "$root" in
    */versions/[0-9]*)
      if command -v gye >/dev/null 2>&1; then
        MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' gye push_check --hook "$1" "$2"
        code=$?
        [ "$code" -eq 0 ] && exit 0
        [ "$code" -eq 3 ] && exit 1
        why="it ended with $code"
      fi
      ;;
  esac
fi
echo "Gungye Wiki WARN: 공개 저장소로 올리는지 확인하지 못했습니다($why). push는 그대로 진행합니다." >&2
echo "Gungye Wiki WARN: this push was not checked ($why); it goes on." >&2
exit 0
"""


def hook_text(root: str) -> str:
    return _TEXT.format(mark=MARK, root=shlex.quote(root), full_folders=FULL_FOLDERS)


def _legacy_text(root: str) -> str:
    return (
        _TEXT.replace("Gungye Wiki", "AnchorWiki").replace("command -v gye", "command -v anc")
        .replace("' gye push_check", "' anc push_check")
        .format(mark="# AnchorWiki push check 1", root=shlex.quote(root), full_folders=FULL_FOLDERS)
    )


def _exact_hook_root(text: str) -> str:
    assignment = text.partition("\nroot=")[2].partition("\nwhy=")[0]
    try:
        words = shlex.split(assignment)
    except ValueError:
        return ""
    return words[0] if len(words) == 1 else ""


def _legacy_owned(path: Path, *, moved: bool = False) -> bool:
    """Match the whole generated file, including its line endings. A marker alone is insufficient."""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        return False
    root = _exact_hook_root(text)
    return bool(root and (text == _legacy_text(root) or (moved and text == hook_text(root))))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _is_bare(folder: Path) -> bool:
    return folder.name != ".git" and (folder / "HEAD").is_file() and (folder / "objects").is_dir()


def checkout_of(folder: Path) -> tuple[Path, Path] | None:
    """The top of the repository around `folder`, and the git folder that all its worktrees share. Read without git,
    so that a person can switch the check off, and it stays off, also where git may not be started yet."""
    folder = folder.resolve()
    if _is_bare(folder):
        return folder, folder  # one that lies inside of another repository is not that one
    for top in (folder, *folder.parents):
        entry = top / ".git"
        if entry.is_dir():
            return top, entry.resolve()
        if (said := _read(entry)).startswith("gitdir: "):
            git_dir = (top / said.removeprefix("gitdir: ").rstrip("\r\n")).resolve()
            return top, (git_dir / _read(git_dir / "commondir").strip()).resolve()
    return None


def shared_git_folder(folder: Path) -> Path | None:
    found = checkout_of(folder)
    return found and found[1]


def refresh_owned_hooks(kb_dirs: Iterable[Path], root: Path) -> list[Path]:
    """Refreshes existing Gungye Wiki-owned pre-push hooks to `root`, skipping repos without one or with errors."""
    refreshed: list[Path] = []
    seen: set[Path] = set()
    for kb_dir in kb_dirs:
        try:
            resolved = kb_dir.resolve()
            if resolved in seen or not resolved.is_dir():
                continue
            seen.add(resolved)
            hook = GitPushHook(resolved, root)
            if hook.refresh_if_owned():
                refreshed.append(resolved)
        except OSError:
            continue
    return refreshed


def _id_in(config: dict | None) -> str:
    said = (config or {}).get("kb")
    return "" if identity_problems(said) else identity_of(said).id


def by_id(kbs: Iterable[PushedKB]) -> dict[str, str]:
    """Id -> folder. The answers keep these names on one line, between commas and before a space."""
    named = ((kb.config, kb.folder or ".") for kb in kbs)
    return {_id_in(config) or NO_ID + quote(folder, errors="surrogateescape"): folder for config, folder in named}


def _starts_ours(path: Path) -> bool:
    return any(BESIDE in line and not line.lstrip().startswith("#") for line in _read(path).splitlines())


class GitPushHook:
    """See `PushHook`."""

    def __init__(self, kb_dir: Path, root: Path) -> None:
        self.kb_dir, self.root = kb_dir, root.as_posix()
        self.top: Path
        self.common: Path | None
        self.top, self.common = checkout_of(kb_dir) or (kb_dir, None)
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
        return not path.is_symlink() and path.is_file() and (
            MARK in _read(path).splitlines()[:3] or _legacy_owned(path)
        )

    def _legacy_side(self, hook: Path) -> Path | None:
        assert self.common is not None
        side = self.common / LEGACY_BESIDE
        if not _legacy_owned(side, moved=True):
            return None
        if any(LEGACY_LINE in _read(path).splitlines() for path in (hook, hook.parent.parent / "pre-push")):
            return side
        return None

    def state(self) -> str:
        assert self.common is not None
        hook = self._hooks() / "pre-push"
        if hook.parent == self.common / "hooks":
            if self._own(hook):
                return "legacy" if _legacy_owned(hook) else "there"
            if not os.path.lexists(hook):
                return "missing"
        # husky starts `.husky/pre-push` from a file of the same name in `.husky/_`.
        if any(_starts_ours(path) for path in (hook, hook.parent.parent / "pre-push")):
            return "there" if self._own(self.common / BESIDE) else "companion"
        if side := self._legacy_side(hook):
            return "legacy" if _legacy_owned(side) else "there"
        return "foreign"

    def put(self) -> None:
        assert self.common is not None
        active = self._hooks() / "pre-push"
        hook = self.common / "hooks" / "pre-push"
        if active != hook or os.path.lexists(hook) and not self._own(hook):
            hook = self._legacy_side(active) or self.common / BESIDE
        self._put(hook)

    def _put(self, hook: Path) -> bool:
        text = hook_text(self.root)
        there = _read(hook)
        if there == text or self._of_another_clone(there):
            return False
        hook.parent.mkdir(exist_ok=True)
        new = hook.with_name(f"{hook.name}.{os.getpid()}")
        try:
            new.write_text(text, encoding="utf-8", newline="\n")
            new.chmod(0o755)
            os.replace(new, hook)
        finally:
            new.unlink(missing_ok=True)
        return True

    def _of_another_clone(self, text: str) -> bool:
        """Keep a hook of another Gungye Wiki folder only when it is not an older or pinned version folder."""
        named = next((line.removeprefix("root=") for line in text.split("\n") if line.startswith("root=")), "")
        try:
            root = "".join(shlex.split(named))
        except ValueError:
            return False
        if not root or text != hook_text(root):
            return False
        old_path, new_path = Path(root), Path(self.root)
        if not (old_path / "scripts" / "push_check.py").is_file():
            return False
        from gungye_wiki.adapters import installation
        from gungye_wiki.adapters.program import version_in

        if installation.home_of(old_path) is not None and old_path.resolve() != new_path.resolve():
            return False
        old_ver = installation.number(version_in(old_path))
        new_ver = installation.number(version_in(new_path))
        if old_ver is not None and new_ver is not None and old_ver < new_ver:
            return False
        return True

    def refresh_if_owned(self) -> bool:
        """Refresh existing managed hooks in place, including the old side file a foreign hook calls."""
        changed = False
        for path in self._owned_files():
            changed = self._put(path) or changed
        return changed

    def _owned_files(self) -> list[Path]:
        if self.common is None:
            return []
        ours = [path for path in (self.common / "hooks" / "pre-push", self.common / BESIDE) if self._own(path)]
        side = self.common / LEGACY_BESIDE
        if _legacy_owned(side, moved=True):
            ours.append(side)
        return ours

    def take_out(self) -> bool:
        assert self.common is not None
        ours = self._owned_files()
        for path in ours:
            path.unlink()
        return bool(ours)

    def kbs(self) -> dict[str, str]:
        return by_id(kbs_here(self.top, self.kb_dir))

    def push_addresses(self) -> list[str]:
        """As they are written in the settings: `url.<base>.insteadOf` is not followed. (A push itself names the real address.)"""
        return [
            address for name in self._lines("remote")
            for address in self._lines("config", "--get-all", f"remote.{name}.pushurl") or self._lines("config", "--get-all", f"remote.{name}.url")
        ]

    def has_remote(self) -> bool:
        """Raises OSError when git does not answer, so that this is not taken for having none."""
        done = run_git(self.kb_dir, ["remote"], text=True, encoding="utf-8", errors="surrogateescape")
        if done.returncode != 0:
            raise OSError(f"git does not say where {self.top} can be pushed to")
        return bool(done.stdout.split())

    def known_push_addresses(self) -> list[str]:
        """`push_addresses`, but raises OSError when git does not answer, so that this is not taken for having none."""
        self.has_remote()
        return self.push_addresses()


def has_a_remote(kb_dir: Path) -> bool:
    """Whether others can have a copy: the KB lies in a git repository that names a remote."""
    return checkout_of(kb_dir) is not None and GitPushHook(kb_dir, kb_dir).has_remote()


def kbs_in_checkout(top: Path) -> list[Path]:
    """The KBs that lie here now, found without git."""
    found = []
    for folder, below, files in os.walk(top):
        below[:] = sorted(name for name in below if not name.startswith(".") and name != "node_modules")
        if "kb.toml" in files and ("dumps" in below or "dumps" in files and os.path.islink(os.path.join(folder, "dumps"))):
            found.append(Path(folder))
            below.clear()
    return found


def kbs_here(top: Path, *known: Path) -> list[PushedKB]:
    """The same with what each states of itself; `known`: folders that are a KB in any case."""
    return [
        PushedKB(os.path.relpath(kb, top).replace("\\", "/"), _toml(_read(kb / "kb.toml").encode("utf-8")))
        for kb in dict.fromkeys([*kbs_in_checkout(top), *known])
    ]


def pushed_repository() -> Path:
    """The checkout whose hook runs. Git starts a hook at its top, but `git --git-dir=... push` and a push from
    inside `.git` start it elsewhere, and then say in GIT_DIR where the repository is."""
    here = Path.cwd()
    named = os.environ.get("GIT_DIR")
    for git_dir in [(here / named).resolve()] if named else [here, *here.parents]:
        if git_dir.name == ".git" and git_dir.is_dir():
            return git_dir.parent
        if named and (back := _read(git_dir / "gitdir").strip()):  # of a linked worktree
            return (git_dir / back).resolve().parent
        if named and _is_bare(git_dir):
            return git_dir
    return (here / os.environ.get("GIT_WORK_TREE", "")).resolve()


class GitPushedTrees:
    """See `PushedTrees`. Reads each folder once, however many commits hold it, and all of one depth in one process."""

    def __init__(self, repository: Path) -> None:
        self.repository = repository

    def kbs(self, pushed: list[str]) -> list[PushedKB]:
        try:
            return self._kbs(pushed) if pushed else []
        except NotAccepted as exc:
            line = exc.question.line
            raise NotSeen(exc.question.why, f"        {trust_file()}\n        {line}" if line else exc.question.UNSHOWABLE) from exc
        except (UntrustedRepositoryError, RuntimeError, ValueError, OSError) as exc:
            raise NotSeen(str(exc) or type(exc).__name__) from exc

    def _kbs(self, pushed: list[str]) -> list[PushedKB]:
        if not all(is_commit(name) for name in pushed):
            raise ValueError("git named something that is no commit")
        roots: list[str] = []
        commits: list[str] = []
        said = self._cat("--batch-check=%(objecttype) %(objectname)", [f"{name}^{{}}" for name in pushed]).decode("ascii", "replace")
        for name, line in zip(pushed, said.splitlines(), strict=True):
            kind, _, peeled = line.partition(" ")
            if kind not in ("commit", "tree", "blob"):
                raise RuntimeError(f"git could not read {name[:12]}, which is pushed")
            if kind != "blob":  # a tag can stand for one file, which is no KB
                (commits if kind == "commit" else roots).append(peeled)
        roots += [text.split(b"\n", 1)[0].removeprefix(b"tree ").decode("ascii") for text in self._contents(commits).values()]
        found: dict[str, str] = {}  # path of a kb.toml -> its content id
        seen: set[str] = set()
        level = dict.fromkeys(roots, "")
        while level:
            seen.update(level)
            below: dict[str, str] = {}
            for tree, text in self._contents(level).items():
                entries = _entries(text, len(tree) // 2)
                for name in kb_configs(((name, mode == _FOLDER) for name, mode, _ in entries), {name for name, mode, _ in entries if mode == _LINK}):
                    config = next(content for entry, _, content in entries if entry == name)
                    found.setdefault(f"{level[tree]}{name}\0{config}", config)
                for name, mode, content in entries:
                    if mode == _FOLDER and content not in seen:
                        below.setdefault(content, f"{level[tree]}{name}/")
            level = below
        texts = self._contents(found.values())
        return [PushedKB(place.split("\0")[0].rpartition("/")[0], _toml(texts[config])) for place, config in found.items()]

    def _cat(self, option: str, names: Iterable[str]) -> bytes:
        done = run_git(self.repository, ["cat-file", option], input="".join(f"{name}\n" for name in names).encode("ascii"))
        if done.returncode != 0:
            raise RuntimeError("git could not read what is pushed")
        return done.stdout

    def _contents(self, names: Iterable[str]) -> dict[str, bytes]:
        names = list(dict.fromkeys(names))
        out, at, found = self._cat("--batch", names) if names else b"", 0, {}
        for name in names:
            end = out.find(b"\n", at)
            header = out[at:end].split()
            if end < 0 or len(header) != 3:
                raise RuntimeError(f"git could not read {name[:12]}, which is pushed")
            found[name] = out[end + 1:end + 1 + int(header[2])]
            at = end + int(header[2]) + 2
        return found


_FOLDER, _LINK = b"40000", b"120000"  # as git writes them


def _entries(tree: bytes, size: int) -> list[tuple[str, bytes, str]]:
    """Name, mode and content id of what lies in a folder, as git stores it. Submodules are left out."""
    found, at = [], 0
    while at < len(tree):
        end = tree.index(b"\0", at)
        mode, _, name = tree[at:end].partition(b" ")
        at = end + 1 + size
        if mode != b"160000":
            found.append((name.decode("utf-8", "surrogateescape"), mode, tree[end + 1:at].hex()))
    return found


def _toml(text: bytes) -> dict | None:
    try:
        return tomllib.loads(text.decode("utf-8"))
    except ValueError:
        return None
