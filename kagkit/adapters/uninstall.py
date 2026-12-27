"""Clean removal of AnchorWiki plugins, shared settings entries, cache, LSP servers, and local config.

User knowledge bases (KBs), work logs, and GitHub repositories are NEVER deleted under any option.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.lsp.catalog import load_catalog, share_dir
from kagkit.adapters.lsp.installer import RECEIPT
from kagkit.adapters.plugin_sync import (
    Runner,
    _format_cmd,
    plugin_uninstall_commands,
    run_plugin_steps,
)
from kagkit.adapters.program import installed_plugins
from kagkit.adapters.system.kind import windows_shells
from kagkit.adapters.system.on_path import on_path
from kagkit.adapters.vcs.trust import settings_dir
from kagkit.domain.shell_words import quoted

_HOOK_FILES = frozenset({
    "plugin_guard.py", "plugin_hint.py", "plugin_session.py",
    "guard.py", "skill_hint.py", "session_start.py", "activity.py",
})
_CODEX_PLUGIN_HEADER = '[plugins."anchorwiki@anchorwiki-marketplace"]'


@dataclass(frozen=True)
class UninstallOutcome:
    """Result of previewing or removing one AnchorWiki component."""

    kind: str  # "plugin" | "settings" | "cache" | "lsp" | "config" | "program" | "shim"
    label: str
    status: str  # "dry-run" | "removed" | "skipped" | "failed"
    detail: str = ""
    manual: tuple[str, ...] = ()


def manual_rm(path: Path) -> str:
    """Platform-appropriate command a user can run to remove a leftover path."""
    if windows_shells():
        return f"Remove-Item -Recurse -Force {quoted(str(path), True)}"
    return f"rm -rf {quoted(str(path), False)}"


def _is_anchorwiki_hook(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    name = str(entry.get("name") or "")
    if name.startswith("anchorwiki-"):
        return True
    for field in ("command", "commandWindows"):
        raw = str(entry.get(field) or "").lower()
        if not raw:
            continue
        if "anchorwiki" in raw:
            return True
        if "kag-harness-universal" in raw and any(fname in raw for fname in _HOOK_FILES):
            return True
    return False


def _strip_json_hooks(hooks: dict[str, Any]) -> tuple[dict[str, Any], int]:
    removed = 0
    cleaned: dict[str, Any] = {}
    for event, matchers in hooks.items():
        if not isinstance(matchers, list):
            cleaned[event] = matchers
            continue
        kept_matchers: list[Any] = []
        for matcher in matchers:
            if not isinstance(matcher, dict) or not isinstance(matcher.get("hooks"), list):
                kept_matchers.append(matcher)
                continue
            inner = matcher["hooks"]
            kept_inner = [h for h in inner if not _is_anchorwiki_hook(h)]
            diff = len(inner) - len(kept_inner)
            removed += diff
            if kept_inner:
                kept_matchers.append({**matcher, "hooks": kept_inner} if diff else matcher)
        if kept_matchers:
            cleaned[event] = kept_matchers
    return cleaned, removed


def clean_json_settings(path: Path, *, dry_run: bool) -> UninstallOutcome | None:
    """Remove only AnchorWiki hooks and enabledPlugins entries from a shared settings.json."""
    if not path.is_file() or path.is_symlink():
        return None
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not read JSON: {exc}")
    if not isinstance(data, dict):
        return None
    removed = 0
    updated = dict(data)
    if isinstance(data.get("hooks"), dict):
        new_hooks, count = _strip_json_hooks(data["hooks"])
        if count:
            removed += count
            if new_hooks:
                updated["hooks"] = new_hooks
            else:
                updated.pop("hooks", None)
    if isinstance(data.get("enabledPlugins"), dict):
        kept_plugins = {
            k: v for k, v in data["enabledPlugins"].items()
            if not str(k).startswith("anchorwiki@")
        }
        diff = len(data["enabledPlugins"]) - len(kept_plugins)
        if diff:
            removed += diff
            if kept_plugins:
                updated["enabledPlugins"] = kept_plugins
            else:
                updated.pop("enabledPlugins", None)
    if not removed:
        return None
    detail = f"{removed} AnchorWiki entr{'y' if removed == 1 else 'ies'} (other settings preserved)"
    if dry_run:
        return UninstallOutcome("settings", str(path), "dry-run", detail)
    try:
        path.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not write: {exc}")
    return UninstallOutcome("settings", str(path), "removed", detail)


def clean_codex_config(path: Path, *, dry_run: bool) -> UninstallOutcome | None:
    """Remove only AnchorWiki's plugin section from Codex config.toml."""
    if not path.is_file() or path.is_symlink():
        return None
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except (OSError, UnicodeDecodeError) as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not read TOML: {exc}")
    kept: list[str] = []
    skipping = False
    removed = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped == _CODEX_PLUGIN_HEADER:
                skipping = True
                removed = True
                continue
            skipping = False
        if not skipping:
            kept.append(line)
    if not removed:
        return None
    detail = f"section {_CODEX_PLUGIN_HEADER} (other settings preserved)"
    if dry_run:
        return UninstallOutcome("settings", str(path), "dry-run", detail)
    try:
        path.write_text("".join(kept), encoding="utf-8")
    except OSError as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not write: {exc}")
    return UninstallOutcome("settings", str(path), "removed", detail)


def shared_settings_candidates(home_dir: Path | None = None) -> tuple[list[Path], list[Path]]:
    """Return `(json_settings_files, codex_toml_files)` for this user."""
    home = Path.home() if home_dir is None else home_dir
    json_files: list[Path] = [home / ".claude" / "settings.json", home / ".gemini" / "settings.json"]
    toml_files: list[Path] = [home / ".codex" / "config.toml"]
    if env_claude := os.environ.get("CLAUDE_CONFIG_DIR"):
        json_files.append(Path(env_claude) / "settings.json")
    if env_gemini := os.environ.get("GEMINI_CLI_HOME"):
        json_files.append(Path(env_gemini) / ".gemini" / "settings.json")
    if env_codex := os.environ.get("CODEX_HOME"):
        toml_files.append(Path(env_codex) / "config.toml")
    unique_json = list(dict.fromkeys(p for p in json_files if p.exists()))
    unique_toml = list(dict.fromkeys(p for p in toml_files if p.exists()))
    return unique_json, unique_toml


def find_lsp_dirs(share_root: Path | None = None) -> list[Path]:
    """Find AnchorWiki-installed LSP server directories under `share_root` (excluding `program`)."""
    root = share_dir() if share_root is None else share_root
    if not root.is_dir() or root.is_symlink():
        return []
    try:
        known = set(load_catalog())
    except (OSError, ValueError):
        known = set()
    found: list[Path] = []
    for child in sorted(root.iterdir()):
        if child.name == "program" or child.is_symlink() or not child.is_dir():
            continue
        if (child / RECEIPT).is_file() or child.name in known:
            found.append(child)
    return found


def remove_dir_safely(kind: str, path: Path, *, dry_run: bool, home_dir: Path | None = None) -> UninstallOutcome:
    """Remove a directory safely, refusing symlinks, home, or filesystem root."""
    home = (Path.home() if home_dir is None else home_dir).resolve()
    resolved = path.resolve()
    if path.is_symlink():
        return UninstallOutcome(kind, str(path), "failed", "refusing to delete symlink", (manual_rm(path),))
    if not path.exists():
        return UninstallOutcome(kind, str(path), "skipped", "not present")
    if resolved == home or resolved == Path(resolved.anchor) or not path.is_dir():
        return UninstallOutcome(kind, str(path), "failed", "refusing unsafe path", (manual_rm(path),))
    if dry_run:
        return UninstallOutcome(kind, str(path), "dry-run", "would delete directory")
    try:
        shutil.rmtree(path)
    except OSError as exc:
        return UninstallOutcome(kind, str(path), "failed", str(exc), (manual_rm(path),))
    return UninstallOutcome(kind, str(path), "removed")


def uninstall_plugins(
    *,
    dry_run: bool,
    resolve: Callable[[str], str | None] = on_path,
    runner: Runner | None = None,
    detected: list[tuple[str, Path, str]] | None = None,
) -> list[UninstallOutcome]:
    """Uninstall detected AI tool plugins via their CLI, returning manual commands on failure."""
    targets = installed_plugins() if detected is None else detected
    if not targets:
        return []
    outcomes: list[UninstallOutcome] = []
    seen_tools: set[str] = set()
    for tool, path, ver in targets:
        if tool in seen_tools:
            continue
        seen_tools.add(tool)
        steps = plugin_uninstall_commands(tool, resolve=resolve)
        display = tuple(_format_cmd(argv) for argv, _ in steps)
        label = f"{tool} ({ver} at {path})"
        if dry_run:
            outcomes.append(UninstallOutcome("plugin", label, "dry-run", "would run uninstall", display))
            continue
        if not steps:
            outcomes.append(UninstallOutcome("plugin", label, "failed", f"remove {tool} plugin manually", (manual_rm(path),)))
            continue
        cli_name = Path(steps[0][0][0]).name
        if resolve(cli_name) is None:
            outcomes.append(UninstallOutcome("plugin", label, "failed", f"`{cli_name}` not found on PATH", (*display, manual_rm(path))))
            continue
        if why := run_plugin_steps(steps, runner=runner):
            outcomes.append(UninstallOutcome("plugin", label, "failed", why, (*display, manual_rm(path))))
        else:
            outcomes.append(UninstallOutcome("plugin", label, "removed"))
    return outcomes


def collect_extras(
    *,
    dry_run: bool,
    plugins: bool,
    cache: bool,
    lsp: bool,
    config: bool,
    resolve: Callable[[str], str | None] = on_path,
    runner: Runner | None = None,
    home_dir: Path | None = None,
) -> list[UninstallOutcome]:
    """Remove (or preview) plugins, shared settings entries, cache, LSP servers, and local config."""
    outcomes: list[UninstallOutcome] = []
    if plugins:
        outcomes.extend(uninstall_plugins(dry_run=dry_run, resolve=resolve, runner=runner))
        json_files, toml_files = shared_settings_candidates(home_dir)
        for path in json_files:
            if res := clean_json_settings(path, dry_run=dry_run):
                outcomes.append(res)
        for path in toml_files:
            if res := clean_codex_config(path, dry_run=dry_run):
                outcomes.append(res)
    if cache:
        cache_path = default_cache_dir()
        if cache_path.exists():
            outcomes.append(remove_dir_safely("cache", cache_path, dry_run=dry_run, home_dir=home_dir))
    if lsp:
        for server_dir in find_lsp_dirs():
            outcomes.append(remove_dir_safely("lsp", server_dir, dry_run=dry_run, home_dir=home_dir))
    if config:
        cfg_path = settings_dir()
        if cfg_path.exists():
            outcomes.append(remove_dir_safely("config", cfg_path, dry_run=dry_run, home_dir=home_dir))
    return outcomes
