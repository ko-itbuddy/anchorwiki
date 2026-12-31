"""Opt-in local auto-commit for chosen document folders, with zero hook/signing bypass.

The switch lives solely on this computer (`settings_dir() / "auto-commit.toml"`), never in
any git-tracked file. Candidate files are read ONCE into memory (normalizing CRLF to LF
when git stores the file as LF), scanned for secrets and key patterns, and written via
`git hash-object -w --stdin` into a temporary `GIT_INDEX_FILE`, so checked bytes and
committed bytes are identical and staged changes outside the folder stay intact. Never pushes.
"""

from __future__ import annotations

import json
import os
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.trust import make_settings_dir, settings_dir
from gungye_wiki.domain import key_files, redaction
from gungye_wiki.domain.signs import is_commit

_CONFIG_NAME = "auto-commit.toml"
_IN_PROGRESS = ("MERGE_HEAD", "REBASE_HEAD", "rebase-merge", "rebase-apply", "CHERRY_PICK_HEAD", "BISECT_LOG")
_DOC_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".rst", ".adoc", ".org"})
_MAX_FILE_BYTES = 1_048_576
_NOT_IN_REF = frozenset("~^:?*[\\")
_HOOK_NAMES = ("pre-commit", "prepare-commit-msg", "commit-msg")


def _is_plain_ref(name: str) -> bool:
    return bool(
        name
        and not name.startswith("-")
        and not name.endswith((".", "/"))
        and not any(part in name for part in ("..", "@{", "//", "/."))
        and not any(c <= " " or c in _NOT_IN_REF for c in name)
        and not any(part.endswith(".lock") for part in name.split("/"))
    )


@dataclass(frozen=True)
class AutoCommitResult:
    """Outcome of one folder auto-commit attempt."""

    committed: bool
    commit: str = ""
    files: tuple[str, ...] = ()
    skipped: tuple[str, ...] = ()
    skipped_reasons: tuple[tuple[str, str], ...] = ()
    deleted: tuple[str, ...] = ()
    reason: str = ""
    index_warning: str = ""


def _config_path() -> Path:
    return settings_dir() / _CONFIG_NAME


def _read_entries() -> list[tuple[str, str]]:
    path = _config_path()
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if "folders" not in data:
        return []
    raw = data["folders"]
    if not isinstance(raw, list):
        raise ValueError(f"invalid {path}: 'folders' must be a list")
    out: list[tuple[str, str]] = []
    for item in raw:
        if (
            isinstance(item, dict)
            and item.get("enabled") is True
            and isinstance(item.get("repo"), str)
            and isinstance(item.get("folder"), str)
        ):
            out.append((str(Path(item["repo"]).resolve()), str(Path(item["folder"]).resolve())))
    return out


def _write_entries(entries: list[tuple[str, str]]) -> None:
    make_settings_dir()
    target = _config_path()
    blocks = [
        f"[[folders]]\nrepo = {json.dumps(repo, ensure_ascii=False)}\nfolder = {json.dumps(folder, ensure_ascii=False)}\nenabled = true\n"
        for repo, folder in sorted(set(entries))
    ]
    fd, tmp_name = tempfile.mkstemp(prefix=".auto-commit-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(blocks))
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def is_auto_commit_enabled(repo: Path | str, folder: Path | str) -> bool:
    """True only when this computer explicitly enabled auto-commit for `(repo, folder)`."""
    key = (str(Path(repo).resolve()), str(Path(folder).resolve()))
    return key in _read_entries()


def set_auto_commit(repo: Path | str, folder: Path | str, enabled: bool) -> None:
    """Enable or disable local auto-commit for `(repo, folder)` on this computer."""
    key = (str(Path(repo).resolve()), str(Path(folder).resolve()))
    current = set(_read_entries())
    if enabled:
        current.add(key)
    else:
        current.discard(key)
    _write_entries(sorted(current))


def list_auto_commit() -> list[tuple[str, str]]:
    """Sorted `(repo, folder)` pairs enabled for local auto-commit."""
    return sorted(set(_read_entries()))


def _git(repo: Path, args: list[str], *, env: dict[str, str] | None = None, input_bytes: bytes | None = None) -> Any:
    return run_git(repo, args, env=env, input=input_bytes)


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


def _active_hook(repo: Path, git_dir: Path) -> str:
    """The hook that a commit of the user would start, "" for none. ValueError where core.hooksPath cannot be told or names a
    folder that cannot be read: what a commit would start is then unknown."""
    cp = _git(repo, ["config", "--type=path", "--get-all", "core.hooksPath"])  # `~` as git reads it
    if cp.returncode != 0:
        raise ValueError("git cannot say which folder core.hooksPath names")
    lines = [line.strip() for line in cp.stdout.decode("utf-8", "replace").splitlines() if line.strip()]
    # `run_git` appends `-c core.hooksPath=<os.devnull>` last so git itself runs no hooks.
    if lines and lines[-1] == os.devnull:
        lines.pop()
    custom = lines[-1] if lines else ""
    if custom == os.devnull:  # the user wants no hook
        return ""
    if custom:
        hooks_dir = Path(custom) if Path(custom).is_absolute() else repo / custom
        try:
            os.listdir(hooks_dir)
        except OSError as exc:
            raise ValueError(f"the folder of core.hooksPath, {hooks_dir}, cannot be read ({type(exc).__name__})") from exc
    else:
        common_cp = _git(repo, ["rev-parse", "--git-common-dir"])
        raw = common_cp.stdout.decode("utf-8", "replace").strip()
        if common_cp.returncode == 0 and raw:
            common_path = Path(raw)
            hooks_dir = (common_path if common_path.is_absolute() else (repo / common_path).resolve()) / "hooks"
        else:
            hooks_dir = git_dir / "hooks"
    for name in _HOOK_NAMES:
        hook = hooks_dir / name
        if hook.is_file() and os.access(hook, os.X_OK):
            return name
    return ""


def _requires_signing(repo: Path) -> bool:
    cp = _git(repo, ["config", "--get", "--bool", "commit.gpgsign"])
    return cp.returncode == 0 and cp.stdout.decode("utf-8", "replace").strip().lower() == "true"


def _safety_stop(repo: Path) -> tuple[str, str, str]:
    """Return `(branch, head_sha, stop_reason)`."""
    git_dir = _git_dir(repo)
    if git_dir is None:
        return "", "", "auto-commit skipped: cannot locate git metadata"
    for marker in _IN_PROGRESS:
        if (git_dir / marker).exists():
            return "", "", f"auto-commit skipped: repository has {marker} in progress"
    br = _git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"])
    branch = br.stdout.decode("utf-8", "replace").strip()
    if br.returncode != 0 or not branch:
        return "", "", "auto-commit skipped: repository is not on a branch (detached HEAD)"
    head_cp = _git(repo, ["rev-parse", "--quiet", "HEAD"])
    head_sha = head_cp.stdout.decode("utf-8", "replace").strip()
    if head_cp.returncode != 0 or not head_sha:
        return "", "", "auto-commit skipped: repository has no initial commit yet"
    try:
        hook = _active_hook(repo, git_dir)
    except ValueError as exc:
        return "", "", f"auto-commit skipped: {exc}; commit manually"
    if hook:
        return "", "", f"auto-commit skipped: active {hook} hook is configured; commit manually"
    if _requires_signing(repo):
        return "", "", "auto-commit skipped: repository requires commit signing (commit.gpgsign=true)"
    return branch, head_sha, ""


def _status_entries(repo: Path, rel_folder: str) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Return `(candidate_paths, deleted_paths, partial_skipped)` strictly inside `rel_folder`."""
    cp = _git(repo, ["status", "--porcelain", "-z", "--untracked-files=all", "--", rel_folder])
    if cp.returncode != 0:
        return [], [], []
    candidates: list[str] = []
    deleted: list[str] = []
    partial: list[tuple[str, str]] = []
    parts = cp.stdout.decode("utf-8", "surrogateescape").split("\0")
    idx = 0
    while idx < len(parts):
        entry = parts[idx]
        idx += 1
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            idx += 1
        if "D" in code:
            deleted.append(rel)
            continue
        if code[0] not in (" ", "?") and code[1] != " ":
            partial.append((rel, "partially staged (both staged and unstaged changes); commit or unstage manually"))
            continue
        candidates.append(rel)
    return candidates, deleted, partial


def _git_attrs(repo: Path, paths: list[str]) -> dict[str, dict[str, str]]:
    if not paths:
        return {}
    cp = _git(repo, ["check-attr", "-z", "filter", "text", "eol", "--", *paths])
    if cp.returncode != 0:
        return {}
    tokens = cp.stdout.decode("utf-8", "surrogateescape").split("\0")
    out: dict[str, dict[str, str]] = {}
    for idx in range(0, len(tokens) - 2, 3):
        rel, attr, value = tokens[idx], tokens[idx + 1], tokens[idx + 2]
        out.setdefault(rel, {})[attr] = value
    return out


def _autocrlf(repo: Path) -> str:
    cp = _git(repo, ["config", "--get", "core.autocrlf"])
    return cp.stdout.decode("utf-8", "replace").strip().lower() if cp.returncode == 0 else ""


def _stores_lf(attrs: dict[str, str], autocrlf: str) -> bool:
    text = attrs.get("text", "unspecified")
    eol = attrs.get("eol", "unspecified")
    if text == "unset":
        return False
    return text in ("set", "auto") or eol in ("lf", "crlf") or autocrlf in ("true", "input")


def _scan_candidates(
    repo: Path,
    folder: Path,
    candidates: list[str],
) -> tuple[list[tuple[str, bytes]], list[tuple[str, str]], str]:
    """Read and inspect candidate documents once. Returns `(approved, skipped_reasons, stop_reason)`."""
    repo_root = repo.resolve()
    folder_root = folder.resolve()
    ordered = sorted(set(candidates))
    all_attrs = _git_attrs(repo_root, ordered)
    autocrlf = _autocrlf(repo_root)
    approved: list[tuple[str, bytes]] = []
    skipped: list[tuple[str, str]] = []
    for rel in ordered:
        full = repo_root / rel
        if full.is_symlink():
            skipped.append((rel, "symlink"))
            continue
        try:
            resolved = full.resolve()
        except OSError:
            skipped.append((rel, "unreadable path"))
            continue
        if not resolved.is_file() or not resolved.is_relative_to(folder_root) or not resolved.is_relative_to(repo_root):
            skipped.append((rel, "outside folder or not a file"))
            continue
        if key_files.named(rel):
            return [], skipped, f"auto-commit stopped: refused key/secret file {rel}"
        if resolved.suffix.lower() not in _DOC_SUFFIXES:
            skipped.append((rel, f"unsupported file type ({resolved.suffix or 'no extension'})"))
            continue
        if _git(repo_root, ["check-ignore", "-q", "--", rel]).returncode == 0:
            skipped.append((rel, "ignored by git"))
            continue
        attrs = all_attrs.get(rel, {})
        flt = attrs.get("filter", "unspecified")
        if flt not in ("unspecified", "unset", ""):
            skipped.append((rel, f"git filter={flt} is configured; commit manually"))
            continue
        try:
            data = resolved.read_bytes()
        except OSError:
            skipped.append((rel, "cannot read file"))
            continue
        if len(data) > _MAX_FILE_BYTES:
            skipped.append((rel, "file exceeds size limit"))
            continue
        if b"\r\n" in data and _stores_lf(attrs, autocrlf):
            data = data.replace(b"\r\n", b"\n")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            skipped.append((rel, "not valid UTF-8 text"))
            continue
        if redaction.find_values(text, code=False):
            return [], skipped, f"auto-commit stopped: potential secret found in {rel}"
        approved.append((rel, data))
    return approved, skipped, ""


def _commit_blobs(repo: Path, branch: str, head_sha: str, approved: list[tuple[str, bytes]]) -> tuple[str, str, str]:
    """Write exact verified bytes via temp `GIT_INDEX_FILE` and advance `refs/heads/<branch>`."""
    if not is_commit(head_sha):
        return "", "invalid HEAD commit id", ""
    if not _is_plain_ref(branch):
        return "", "invalid branch name", ""
    with tempfile.TemporaryDirectory(prefix="gye-autocommit-") as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        if _git(repo, ["read-tree", head_sha], env=env).returncode != 0:
            return "", "could not initialize temporary git index", ""
        committed: list[tuple[str, str]] = []
        for rel, data in approved:
            hashed = _git(repo, ["hash-object", "-w", "--stdin"], env=env, input_bytes=data)
            oid = hashed.stdout.decode("utf-8", "replace").strip()
            if hashed.returncode != 0 or not is_commit(oid):
                return "", f"could not store verified object for {rel}", ""
            entry = f"100644 {oid}\t{rel}\0".encode("utf-8")
            upd = _git(repo, ["update-index", "-z", "--index-info"], env=env, input_bytes=entry)
            if upd.returncode != 0:
                return "", f"could not stage verified object for {rel}", ""
            committed.append((rel, oid))
        tree_cp = _git(repo, ["write-tree"], env=env)
        new_tree = tree_cp.stdout.decode("utf-8", "replace").strip()
        head_tree = _git(repo, ["rev-parse", "--quiet", f"{head_sha}^{{tree}}"]).stdout.decode("utf-8", "replace").strip()
        if tree_cp.returncode != 0 or not is_commit(new_tree):
            return "", "could not write git tree", ""
        if new_tree == head_tree:
            return "", "", ""
        body_lines = "\n".join(f"- {name}" for name, _ in committed)
        msg = f"docs: auto-commit by Gungye Wiki\n\nFiles:\n{body_lines}\n"
        made = _git(repo, ["commit-tree", "-p", head_sha, new_tree], env=env, input_bytes=msg.encode("utf-8"))
        new_sha = made.stdout.decode("utf-8", "replace").strip()
        if made.returncode != 0 or not is_commit(new_sha):
            return "", made.stderr.decode("utf-8", "replace").strip() or "could not create commit", ""
        moved = _git(repo, ["update-ref", f"refs/heads/{branch}", new_sha, head_sha])
        if moved.returncode != 0:
            return "", "branch moved during auto-commit; nothing was overwritten", ""
        real_entries = "".join(f"100644 {oid}\t{rel}\0" for rel, oid in committed).encode("utf-8")
        synced = _git(repo, ["update-index", "-z", "--index-info"], input_bytes=real_entries)
        warning = ""
        if synced.returncode != 0:
            names = " ".join(rel for rel, _ in committed)
            warning = f"committed {new_sha[:7]}, but updating the git index failed; run 'git reset -- {names}' so committed files do not appear reverted"
        return new_sha, "", warning


def auto_commit_folder(repo: Path | str, folder: Path | str) -> AutoCommitResult:
    """Commit approved document changes inside `folder` locally when enabled on this computer."""
    repo_path = Path(repo).resolve()
    folder_path = Path(folder).resolve()
    try:
        enabled = is_auto_commit_enabled(repo_path, folder_path)
    except ValueError as exc:
        return AutoCommitResult(False, reason=str(exc))
    if not enabled:
        return AutoCommitResult(False, reason="auto-commit is disabled for this folder on this computer")
    try:
        rel_folder = folder_path.relative_to(repo_path).as_posix()
    except ValueError:
        return AutoCommitResult(False, reason="folder is outside the repository root")
    branch, head_sha, stop = _safety_stop(repo_path)
    if stop:
        return AutoCommitResult(False, reason=stop)
    candidates, deleted, partial = _status_entries(repo_path, rel_folder)
    approved, scan_skipped, scan_stop = _scan_candidates(repo_path, folder_path, candidates)
    all_skipped = tuple([*partial, *scan_skipped])
    skipped_names = tuple(rel for rel, _ in all_skipped)
    if scan_stop:
        return AutoCommitResult(False, skipped=skipped_names, skipped_reasons=all_skipped, deleted=tuple(deleted), reason=scan_stop)
    if not approved:
        return AutoCommitResult(False, skipped=skipped_names, skipped_reasons=all_skipped, deleted=tuple(deleted))
    commit_sha, err, index_warning = _commit_blobs(repo_path, branch, head_sha, approved)
    if err:
        return AutoCommitResult(False, skipped=skipped_names, skipped_reasons=all_skipped, deleted=tuple(deleted), reason=err)
    if not commit_sha:
        return AutoCommitResult(False, skipped=skipped_names, skipped_reasons=all_skipped, deleted=tuple(deleted))
    return AutoCommitResult(
        True,
        commit=commit_sha,
        files=tuple(rel for rel, _ in approved),
        skipped=skipped_names,
        skipped_reasons=all_skipped,
        deleted=tuple(deleted),
        index_warning=index_warning,
    )


__all__ = [
    "AutoCommitResult",
    "auto_commit_folder",
    "is_auto_commit_enabled",
    "list_auto_commit",
    "set_auto_commit",
]
