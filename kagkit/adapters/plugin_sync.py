"""Synchronize installed AI tool plugins with a local AnchorWiki folder."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kagkit.adapters.installation import SHIPPED
from kagkit.adapters.program import installed_plugins
from kagkit.adapters.system.on_path import on_path
from kagkit.domain.shell_words import quoted

_SKIP_DIRS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".state", "node_modules"})
_SKIP_FILES = frozenset({"kb.db", "kb.db-wal", "kb.db-shm", "dumps.lock"})
_PLUGIN_ID = "anchorwiki"
_MARKETPLACE = "anchorwiki-marketplace"
_QUALIFIED = f"{_PLUGIN_ID}@{_MARKETPLACE}"
_LOCAL_BUNDLE_TOOLS = frozenset({"Antigravity", "Gemini CLI"})
_TIMEOUT_SECONDS = 60

Runner = Callable[[list[str]], tuple[int, str, str]]


@dataclass(frozen=True)
class PluginSyncResult:
    """Outcome for one detected AI tool plugin."""

    tool: str
    path: Path
    version: str
    status: str  # "updated" | "manual" | "skipped" | "failed"
    commands: tuple[str, ...]
    detail: str = ""


def _default_runner(argv: list[str]) -> tuple[int, str, str]:
    done = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def _copy_if_inside(source_root: Path, rel: Path, dest_root: Path) -> bool:
    if any(part in _SKIP_DIRS for part in rel.parts) or rel.name in _SKIP_FILES:
        return False
    src = source_root / rel
    if src.is_symlink() or not src.is_file():
        return False
    if not src.resolve().is_relative_to(source_root):
        return False
    dst = dest_root / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def stage_plugin_bundle(source_root: Path, dest_dir: Path) -> Path:
    """Copy `source_root` into `dest_dir` without `.venv`, `.git`, caches, or symlinks."""
    root = source_root.resolve()
    bundle = dest_dir / "anchorwiki-plugin"
    bundle.mkdir(parents=True, exist_ok=True)
    shipped_file = root / SHIPPED
    if shipped_file.is_file() and not shipped_file.is_symlink():
        for raw in shipped_file.read_text(encoding="utf-8").splitlines():
            clean = raw.strip()
            if not clean or clean.startswith("/"):
                continue
            rel = Path(clean)
            if ".." in rel.parts:
                continue
            _copy_if_inside(root, rel, bundle)
        return bundle
    for folder, dirs, files in root.walk() if hasattr(root, "walk") else _walk_path(root):
        inside = folder.relative_to(root)
        dirs[:] = [name for name in sorted(dirs) if name not in _SKIP_DIRS and not (folder / name).is_symlink()]
        for name in sorted(files):
            _copy_if_inside(root, inside / name, bundle)
    return bundle


def _walk_path(root: Path) -> list[tuple[Path, list[str], list[str]]]:
    import os

    out: list[tuple[Path, list[str], list[str]]] = []
    for folder, dirs, files in os.walk(root):
        cur = Path(folder)
        dirs[:] = [name for name in sorted(dirs) if name not in _SKIP_DIRS and not (cur / name).is_symlink()]
        out.append((cur, dirs, sorted(files)))
    return out


def _format_cmd(argv: list[str]) -> str:
    return " ".join(quoted(part, False) for part in argv)


def plugin_commands(tool: str, bundle_dir: Path, *, resolve: Callable[[str], str | None] = on_path) -> list[tuple[list[str], bool]]:
    """Return `(argv, optional)` steps to update `tool`'s installed AnchorWiki plugin.

    `optional=True` means a non-zero exit (e.g. plugin not yet registered) does not abort the next step.
    """
    if tool == "Antigravity":
        exe = resolve("agy") or "agy"
        return [
            ([exe, "plugin", "uninstall", _PLUGIN_ID], True),
            ([exe, "plugin", "install", str(bundle_dir)], False),
        ]
    if tool == "Claude Code":
        exe = resolve("claude") or "claude"
        return [
            ([exe, "plugin", "marketplace", "update", _MARKETPLACE], False),
            ([exe, "plugin", "update", _QUALIFIED], False),
        ]
    if tool == "Codex":
        exe = resolve("codex") or "codex"
        return [
            ([exe, "plugin", "marketplace", "upgrade", _MARKETPLACE], False),
            ([exe, "plugin", "remove", _QUALIFIED], True),
            ([exe, "plugin", "add", _QUALIFIED], False),
        ]
    if tool == "Gemini CLI":
        exe = resolve("gemini") or "gemini"
        return [
            ([exe, "extensions", "update", _PLUGIN_ID], False),
        ]
    return []


def _targets(source_root: Path, target_version: str, include_matching: bool) -> list[tuple[str, Path, str]]:
    here = source_root.resolve()
    found = []
    for tool, path, ver in installed_plugins():
        if path.resolve() == here:
            continue
        if include_matching or ver != target_version:
            found.append((tool, path, ver))
    return found


def _sync_one(
    tool: str,
    path: Path,
    ver: str,
    steps: list[tuple[list[str], bool]],
    *,
    dry_run: bool,
    interactive: bool,
    resolve: Callable[[str], str | None],
    runner: Runner,
) -> PluginSyncResult:
    display = tuple(_format_cmd(argv) for argv, _ in steps)
    if not steps:
        return PluginSyncResult(tool, path, ver, "manual", (), f"update {tool} plugin manually")
    if dry_run or not interactive:
        return PluginSyncResult(tool, path, ver, "manual", display, "dry-run" if dry_run else "run in a terminal")
    cli_name = Path(steps[0][0][0]).name
    if resolve(cli_name) is None:
        return PluginSyncResult(tool, path, ver, "manual", display, f"`{cli_name}` not found on PATH")
    for argv, optional in steps:
        try:
            code, out, err = runner(argv)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return PluginSyncResult(tool, path, ver, "failed", display, str(exc))
        if code != 0 and not optional:
            reason = err or out or f"exit {code}"
            return PluginSyncResult(tool, path, ver, "failed", display, reason)
    return PluginSyncResult(tool, path, ver, "updated", display)


def sync_installed_plugins(
    source_root: Path,
    *,
    target_version: str,
    dry_run: bool = False,
    interactive: bool = True,
    include_matching: bool = False,
    resolve: Callable[[str], str | None] = on_path,
    runner: Runner | None = None,
) -> list[PluginSyncResult]:
    """Synchronize installed AI tool plugins against `source_root`."""
    targets = _targets(source_root, target_version, include_matching)
    if not targets:
        return []
    run = runner or _default_runner
    needs_bundle = not dry_run and interactive and any(tool in _LOCAL_BUNDLE_TOOLS for tool, _, _ in targets)
    with tempfile.TemporaryDirectory(prefix="anchorwiki-plugin-") as tmp:
        bundle_dir = stage_plugin_bundle(source_root, Path(tmp)) if needs_bundle else source_root.resolve()
        results: list[PluginSyncResult] = []
        for tool, path, ver in targets:
            steps = plugin_commands(tool, bundle_dir, resolve=resolve)
            results.append(
                _sync_one(tool, path, ver, steps, dry_run=dry_run, interactive=interactive, resolve=resolve, runner=run)
            )
        return results
