"""Opt-in, validated, fast-forward-only auto-pull for wiki-only git repositories.

The switch lives exclusively on this computer (`settings_dir() / "auto-pull.toml"`), never
in a git-tracked file such as `kb.toml`. Incoming commits are resolved to a full commit ID
once, restricted to the row files of the wiki and its kept questions, and validated by building SQLite in a
temporary detached worktree BEFORE `git merge --ff-only` runs, so `git reset` is never needed.
"""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.moved_mark import MovedAway, refuse_moved
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.adapters.questions_file import QUESTIONS_FILE
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.trust import make_settings_dir, settings_dir
from gungye_wiki.domain.signs import is_commit

_CONFIG_NAME = "auto-pull.toml"
_IN_PROGRESS = ("MERGE_HEAD", "REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "BISECT_LOG")
# Files beside `kb.toml` that travel with the rows: data that is only read. `.gitattributes` is not one: it says what git does.
_EXTRA_WIKI_FILES: frozenset[str] = frozenset({QUESTIONS_FILE})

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
    if not path.exists():
        return set()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if "wikis" not in data:
        return set()
    entries = data["wikis"]
    if not isinstance(entries, list):
        raise ValueError(f"invalid {path}: 'wikis' must be a list")
    out: set[str] = set()
    for item in entries:
        if isinstance(item, dict) and item.get("enabled") is True and isinstance(item.get("path"), str):
            out.add(str(Path(item["path"]).resolve()))
    return out


def _write_enabled(paths: set[str]) -> None:
    make_settings_dir()
    target = _config_path()
    lines = [f"[[wikis]]\npath = {json.dumps(entry, ensure_ascii=False)}\nenabled = true\n" for entry in sorted(paths)]
    fd, tmp_name = tempfile.mkstemp(prefix=".auto-pull-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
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


def _resolve_commit(repo: Path, ref: str) -> str | None:
    cp = run_git(repo, ["rev-parse", "--quiet", ref], text=True, encoding="utf-8", errors="replace")
    sha = cp.stdout.strip()
    return sha if cp.returncode == 0 and is_commit(sha) else None


def _changed_files(repo: Path, commit: str) -> list[str] | None:
    cp = run_git(repo, ["diff", "--name-only", "-z", f"HEAD..{commit}"], text=True, encoding="utf-8", errors="replace")
    if cp.returncode != 0:
        return None
    return [item for item in cp.stdout.split("\0") if item]


def _check_scope(repo: Path, kb_dir: Path, changed: list[str]) -> str:
    """Why the incoming changes are not taken by themselves: only row files and the kept questions are."""
    try:
        kb_rel = kb_dir.resolve().relative_to(repo.resolve()).as_posix()
    except ValueError:
        return "auto-pull skipped: wiki folder is outside repository root"
    base = "" if kb_rel in ("", ".") else f"{kb_rel}/"
    dumps_prefix = f"{base}dumps/"
    extra = {f"{base}{name}" for name in _EXTRA_WIKI_FILES}
    for item in changed:
        rows = item.startswith(dumps_prefix) and item.endswith(".sql") and "\\" not in item
        if not (rows or item in extra):
            where = "" if item.startswith(dumps_prefix) else f" outside {dumps_prefix}"
            return (f"auto-pull skipped: incoming commit modifies {item}{where}, and only {dumps_prefix}**/*.sql and "
                    f"{', '.join(sorted(extra))} come by themselves; pull manually to review")
    return ""


def _check_files(repo: Path, kb_dir: Path, commit: str) -> str:
    """Why a file of the incoming wiki is not taken: everything in its dumps and the kept questions are regular files. A link or a
    submodule is none."""
    kb_rel = kb_dir.resolve().relative_to(repo.resolve()).as_posix()
    base = "" if kb_rel in ("", ".") else f"{kb_rel}/"
    wanted = [f"{base}dumps", *(f"{base}{name}" for name in sorted(_EXTRA_WIKI_FILES))]
    cp = run_git(repo, ["ls-tree", "-r", "-z", commit, "--", *wanted], text=True, encoding="utf-8", errors="replace")
    if cp.returncode != 0:
        return "auto-pull skipped: could not inspect the incoming files"
    for entry in filter(None, cp.stdout.split("\0")):
        head, _, name = entry.partition("\t")
        if head.split(" ", 1)[0] not in ("100644", "100755"):
            return f"auto-pull skipped: incoming commit has {name}, which is not a regular file; pull manually to review"
    return ""


def _resolve_pack(pack_ref: str, kb_dir: Path, repo_root: Path) -> Path:
    for top in (repo_root, kb_dir, kb_dir.parent, Path.cwd()):
        if (place := (top / pack_ref).resolve()).exists():
            return place
    raise FileNotFoundError(f"pack directory not found: {pack_ref}")


def _default_validate(tmp_kb: Path, kb_dir: Path) -> str | None:
    tmp_dumps = tmp_kb / "dumps"
    if not tmp_dumps.is_dir():
        return None
    import sqlite3

    from gungye_wiki.adapters.clock import SystemClock
    from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec
    from gungye_wiki.adapters.fs import LocalFS
    from gungye_wiki.adapters.pack_toml import TomlPackLoader
    from gungye_wiki.adapters.store.first import RowsFirst
    from gungye_wiki.adapters.store.living import NotLiving
    from gungye_wiki.adapters.store.living_codec import LivingCodec
    from gungye_wiki.adapters.store.sqlite_store import SqliteStore
    from gungye_wiki.domain.derived import compute_fingerprint
    from gungye_wiki.domain.faults import RowsRefused
    from gungye_wiki.domain.model import StoreDivergedError
    from gungye_wiki.domain.pack_merge import merge_packs
    from gungye_wiki.domain.record_date import all_times

    repo_root = Path(__file__).resolve().parents[3]
    try:
        cfg = LocalFS(repo_root).read_kb_config(str(kb_dir))
        loader = TomlPackLoader()
        places = [_resolve_pack(ref, kb_dir, repo_root) for ref in cfg.pack]
        pack = merge_packs([loader.load(str(place), beside=len(places) > 1) for place in places], loader.catalogue())
        clock = SystemClock()
        files_codec = SqlDumpCodec(cfg.codec, clock=clock)
        files_codec.refuse_newer(str(tmp_dumps))
        if errors := files_codec.check_format(str(tmp_dumps)):
            return errors[0]
        tmp_codec = LivingCodec(files_codec, RowsFirst(lambda: None, pack), clock)
        with tmp_codec.look(str(tmp_dumps)) as seen:
            if form_errors := seen.format_errors():
                return form_errors[0]
            if refused := seen.refused():
                return refused[0][2]
            rows, state, uids, times = seen.everything(), seen.mark(), seen.uids(), seen.times()
        fp = compute_fingerprint(pack.raw_fingerprint, state)
        with tempfile.TemporaryDirectory(prefix="gye-autopull-db-") as db_tmp:
            SqliteStore(str(Path(db_tmp) / "kb.db")).rebuild(
                rows, pack, fp, discard=False, uids=uids, dates=all_times(rows, times)
            )
    except RowsRefused as exc:
        return "; ".join(exc.faults)
    except (OSError, ValueError, StoreDivergedError, NotLiving, sqlite3.Error) as exc:
        return str(exc)
    return None


def _validate_in_temp_worktree(
    repo: Path, kb_dir: Path, kb_rel: str, commit: str, validate: Validator
) -> str | None:
    with tempfile.TemporaryDirectory(prefix="gye-autopull-") as tmp:
        target = Path(tmp) / "tree"
        added = run_git(
            repo,
            ["worktree", "add", "--quiet", "--detach", str(target), commit],
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if added.returncode != 0:
            return added.stderr.strip() or "could not create temporary validation worktree"
        try:
            tmp_kb = target if kb_rel in ("", ".") else target / kb_rel
            if (kb_dir / "dumps").is_dir() and not (tmp_kb / "dumps").is_dir():
                return "incoming commit removes the dumps folder"
            return validate(tmp_kb)
        finally:
            run_git(repo, ["worktree", "remove", "--force", str(target)], text=True, encoding="utf-8", errors="replace")


def _preconditions(repo: Path, commit: str) -> str:
    branch = run_git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"], text=True, encoding="utf-8", errors="replace")
    if branch.returncode != 0 or not branch.stdout.strip():
        return "auto-pull skipped: repository is not on a branch (detached HEAD)"
    if busy := _in_progress(repo):
        return f"auto-pull skipped: {busy}"
    status = run_git(
        repo,
        ["status", "--porcelain", "-z", "--untracked-files=all"],
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if status.returncode != 0 or status.stdout:
        return "auto-pull skipped: working tree has uncommitted changes"
    ahead = run_git(repo, ["rev-list", "--count", f"{commit}..HEAD"], text=True, encoding="utf-8", errors="replace")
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
    """Fast-forward `repo` to the resolved `tracking` commit when locally enabled, dumps-only, clean, and validated."""
    kb_resolved = kb_dir.resolve()
    try:
        enabled = is_auto_pull_enabled(kb_resolved)
    except ValueError as exc:
        return AutoPullResult(False, f"auto-pull skipped: {exc}")
    if not enabled:
        return AutoPullResult(False, "")
    try:
        refuse_moved(kb_resolved)
    except MovedAway as exc:  # a read goes on with what the old folder holds
        return AutoPullResult(False, f"auto-pull skipped: {exc}")
    commit = _resolve_commit(repo, tracking)
    if commit is None:
        return AutoPullResult(False, "auto-pull skipped: could not resolve upstream commit")
    if reason := _preconditions(repo, commit):
        return AutoPullResult(False, reason)
    changed = _changed_files(repo, commit)
    if changed is None:
        return AutoPullResult(False, "auto-pull skipped: could not inspect incoming changes")
    if scope_error := _check_scope(repo, kb_resolved, changed) or _check_files(repo, kb_resolved, commit):
        return AutoPullResult(False, scope_error)
    kb_rel = kb_resolved.relative_to(repo.resolve()).as_posix()
    check = validate if validate is not None else lambda tmp_kb: _default_validate(tmp_kb, kb_resolved)
    if invalid := _validate_in_temp_worktree(repo, kb_resolved, kb_rel, commit, check):
        return AutoPullResult(False, f"auto-pull skipped: fetched SQL failed validation ({invalid})")
    notice = f"KB repository was updated to {commit[:8]} (auto-pull)"
    with state_lock(kb_resolved, shared=False) as locked:
        if not locked:
            return AutoPullResult(False, "auto-pull skipped: wiki is busy")
        behind = run_git(repo, ["rev-list", "--count", f"HEAD..{commit}"], text=True, encoding="utf-8", errors="replace")
        if behind.returncode == 0 and behind.stdout.strip() == "0":
            return AutoPullResult(True, notice)
        if reason := _preconditions(repo, commit):
            return AutoPullResult(False, reason)
        merged = run_git(repo, ["merge", commit], text=True, encoding="utf-8", errors="replace")
        if merged.returncode != 0:
            detail = merged.stderr.strip() or merged.stdout.strip() or f"exit {merged.returncode}"
            return AutoPullResult(False, f"auto-pull skipped: fast-forward failed ({detail})")
    return AutoPullResult(True, notice)


__all__ = ["AutoPullResult", "is_auto_pull_enabled", "list_auto_pull", "set_auto_pull", "try_auto_pull"]
