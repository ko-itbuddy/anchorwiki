"""Opt-in, validated, fast-forward-only auto-pull for wiki-only git repositories.

The switch lives exclusively on this computer (`settings_dir() / "auto-pull.toml"`), never
in a git-tracked file such as `kb.toml`. Incoming commits are validated in a temporary
detached worktree BEFORE `git merge --ff-only` runs, so `git reset` is never needed.
"""

from __future__ import annotations

import os
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.state_lock import state_lock
from kagkit.adapters.vcs.git_env import run_git
from kagkit.adapters.vcs.trust import settings_dir

_CONFIG_NAME = "auto-pull.toml"
_IN_PROGRESS = ("MERGE_HEAD", "REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "BISECT_LOG")
_TOML_ESCAPE = str.maketrans({"\x5c": "\x5c\x5c", '"': '\x5c"'})

Validator = Callable[[Path], str | None]


@dataclass(frozen=True)
class AutoPullResult:
    """Outcome of one auto-pull attempt."""

    pulled: bool
    note: str = ""


def _config_path() -> Path:
    return settings_dir() / _CONFIG_NAME


def _read_enabled() -> set[str]:
    path = _config_path()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return set()
    entries = data.get("wikis")
    if not isinstance(entries, list):
        return set()
    out: set[str] = set()
    for item in entries:
        if isinstance(item, dict) and item.get("enabled") is True and isinstance(item.get("path"), str):
            out.add(str(Path(item["path"]).resolve()))
    return out


def _write_enabled(paths: set[str]) -> None:
    target = _config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for entry in sorted(paths):
        escaped = entry.translate(_TOML_ESCAPE)
        lines.append(f'[[wikis]]\npath = "{escaped}"\nenabled = true\n')
    fd, tmp_name = tempfile.mkstemp(prefix=".auto-pull-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines))
        os.replace(tmp_name, target)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def is_auto_pull_enabled(kb_dir: Path | str) -> bool:
    """True only when this computer explicitly enabled auto-pull for `kb_dir`."""
    return str(Path(kb_dir).resolve()) in _read_enabled()


def set_auto_pull(kb_dir: Path | str, enabled: bool) -> None:
    """Enable or disable local auto-pull for `kb_dir` on this computer."""
    key = str(Path(kb_dir).resolve())
    current = _read_enabled()
    if enabled:
        current.add(key)
    else:
        current.discard(key)
    _write_enabled(current)


def list_auto_pull() -> list[str]:
    """Sorted resolved wiki folders with local auto-pull enabled."""
    return sorted(_read_enabled())


def _git_dir(repo: Path) -> Path | None:
    dot_git = repo / ".git"
    if dot_git.is_dir():
        return dot_git
    if dot_git.is_file():
        try:
            text = dot_git.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if text.startswith("gitdir:"):
            raw = text[len("gitdir:"):].strip()
            candidate = Path(raw)
            return candidate if candidate.is_absolute() else (repo / candidate).resolve()
    return None


def _in_progress(repo: Path) -> str:
    git_dir = _git_dir(repo)
    if git_dir is None:
        return "cannot locate git metadata"
    for name in _IN_PROGRESS:
        if (git_dir / name).exists():
            return f"repository has {name} in progress"
    return ""


def _changed_files(repo: Path, tracking: str) -> list[str] | None:
    cp = run_git(
        repo,
        ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--name-only", "-z", f"HEAD..{tracking}"],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if cp.returncode != 0:
        return None
    return [item for item in cp.stdout.split("\0") if item]


def _check_scope(repo: Path, kb_dir: Path, changed: list[str]) -> str:
    try:
        kb_rel = kb_dir.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return "auto-pull skipped: wiki folder is outside repository root"
    prefix = "" if kb_rel in ("", ".") else f"{kb_rel}/"
    for item in changed:
        norm = item.replace("\\", "/")
        if prefix and not (norm == kb_rel or norm.startswith(prefix)):
            return f"auto-pull skipped: incoming commit modifies {norm} outside the wiki folder"
        name = norm.rsplit("/", 1)[-1]
        if name == "kb.toml":
            return "auto-pull skipped: incoming commit changes kb.toml; pull manually to review source, pack, or visibility changes"
    return ""


def _default_validate(tmp_kb: Path) -> str | None:
    dumps = tmp_kb / "dumps"
    if not dumps.is_dir():
        return None
    try:
        errors = SqlDumpCodec().check_format(str(dumps))
    except (OSError, ValueError) as exc:
        return str(exc)
    return errors[0] if errors else None


def _validate_in_temp_worktree(repo: Path, kb_rel: str, tracking: str, validate: Validator) -> str | None:
    with tempfile.TemporaryDirectory(prefix="anc-autopull-") as tmp:
        target = Path(tmp) / "tree"
        added = run_git(
            repo,
            ["worktree", "add", "--quiet", "--detach", str(target), tracking],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if added.returncode != 0:
            return added.stderr.strip() or "could not create temporary validation worktree"
        try:
            tmp_kb = target if kb_rel in ("", ".") else target / kb_rel
            return validate(tmp_kb)
        finally:
            run_git(repo, ["worktree", "remove", "--force", str(target)], text=True, encoding="utf-8", errors="replace")


def _preconditions(repo: Path, tracking: str) -> str:
    branch = run_git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"], text=True, encoding="utf-8", errors="replace")
    if branch.returncode != 0 or not branch.stdout.strip():
        return "auto-pull skipped: repository is not on a branch (detached HEAD)"
    if busy := _in_progress(repo):
        return f"auto-pull skipped: {busy}"
    status = run_git(
        repo,
        ["status", "--ignore-submodules=all", "--porcelain", "-z", "--untracked-files=all"],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if status.returncode != 0 or status.stdout:
        return "auto-pull skipped: working tree has uncommitted changes"
    ahead = run_git(repo, ["rev-list", "--count", f"{tracking}..HEAD"], text=True, encoding="utf-8", errors="replace")
    if ahead.returncode != 0 or ahead.stdout.strip() != "0":
        return "auto-pull skipped: local branch has unpushed commits or diverged"
    return ""


def try_auto_pull(
    repo: Path,
    kb_dir: Path,
    tracking: str,
    *,
    validate: Validator | None = None,
) -> AutoPullResult:
    """Fast-forward `repo` to `tracking` when locally enabled, wiki-only, clean, and validated."""
    if not is_auto_pull_enabled(kb_dir):
        return AutoPullResult(False, "")
    if reason := _preconditions(repo, tracking):
        return AutoPullResult(False, reason)
    changed = _changed_files(repo, tracking)
    if changed is None:
        return AutoPullResult(False, "auto-pull skipped: could not inspect incoming changes")
    if scope_error := _check_scope(repo, kb_dir, changed):
        return AutoPullResult(False, scope_error)
    kb_rel = kb_dir.resolve().relative_to(repo.resolve()).as_posix()
    check = validate or _default_validate
    if invalid := _validate_in_temp_worktree(repo, kb_rel, tracking, check):
        return AutoPullResult(False, f"auto-pull skipped: fetched SQL failed validation ({invalid})")
    with state_lock(kb_dir.resolve(), shared=False) as locked:
        if not locked:
            return AutoPullResult(False, "auto-pull skipped: wiki is busy")
        if reason := _preconditions(repo, tracking):
            return AutoPullResult(False, reason)
        merged = run_git(
            repo,
            ["merge", "--ff-only", "--no-edit", tracking],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if merged.returncode != 0:
            detail = merged.stderr.strip() or merged.stdout.strip() or f"exit {merged.returncode}"
            return AutoPullResult(False, f"auto-pull skipped: fast-forward failed ({detail})")
    return AutoPullResult(True, "")


__all__ = ["AutoPullResult", "is_auto_pull_enabled", "list_auto_pull", "set_auto_pull", "try_auto_pull"]
