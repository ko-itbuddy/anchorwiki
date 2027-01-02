"""Clean removal of Gungye Wiki plugins, shared settings entries, cache, LSP servers, and local config.

User knowledge bases (KBs), work logs, and GitHub repositories are NEVER deleted under any option.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.lsp.catalog import share_dir
from gungye_wiki.adapters.lsp.installer import RECEIPT
from gungye_wiki.adapters.plugin_sync import (
    Runner,
    _format_cmd,
    plugin_uninstall_commands,
    run_plugin_steps,
)
from gungye_wiki.adapters.program import installed_plugins, is_legacy_shim, legacy_installed_plugins, legacy_shim
from gungye_wiki.adapters.system.home_place import user_home
from gungye_wiki.adapters.system.kind import windows_shells
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.vcs.push_hook import BESIDE, GitPushHook
from gungye_wiki.adapters.vcs.trust import only_mine, settings_dir
from gungye_wiki.domain.shell_words import quoted

_HOOK_FILES = frozenset({
    "plugin_guard.py", "plugin_hint.py", "plugin_session.py",
    "guard.py", "skill_hint.py", "session_start.py", "activity.py",
})
_PLUGIN_IDS = ("gungye-wiki", "anchorwiki")


def _plugin_ids(legacy_only: bool) -> tuple[str, ...]:
    return ("anchorwiki",) if legacy_only else _PLUGIN_IDS


def _is_own_codex_section(header: str, *, legacy_only: bool) -> bool:
    for plugin in _plugin_ids(legacy_only):
        for table in (f'[plugins."{plugin}@{plugin}-marketplace"', f"[marketplaces.{plugin}-marketplace"):
            if header == table + "]" or header.startswith(table + "."):
                return True
    return header.startswith("[hooks.state.") and any(plugin in header.lower() for plugin in _PLUGIN_IDS)


@dataclass(frozen=True)
class UninstallOutcome:
    """Result of previewing or removing one Gungye Wiki component."""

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


def _atomic_write_text(path: Path, content: str, *, newline: str | None = None) -> None:
    """Write `content` via a temp file in the same directory and replace `path` atomically."""
    mode = (path.stat().st_mode & 0o777) if not windows_shells() and path.exists() else None
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(content)
            handle.flush()
        if mode is not None:
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _toml_table_header(line: str) -> str | None:
    """Return the normalized `[table]` or `[[array]]` header ignoring trailing `# comment`, or None."""
    s = line.strip()
    if not s.startswith("["):
        return None
    double = s.startswith("[[")
    idx = 2 if double else 1
    quote: str | None = None
    end = -1
    length = len(s)
    while idx < length:
        ch = s[idx]
        if quote is not None:
            if quote == '"' and ch == "\\":
                idx += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == "]":
            if double:
                if idx + 1 >= length or s[idx + 1] != "]":
                    return None
                end = idx + 2
                break
            end = idx + 1
            break
        idx += 1
    if end < 0:
        return None
    rest = s[end:].lstrip()
    if rest and not rest.startswith("#"):
        return None
    return s[:end]


def _is_own_hook(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    name = str(entry.get("name") or "")
    if name.startswith(tuple(plugin + "-" for plugin in _PLUGIN_IDS)):
        return True
    for field in ("command", "commandWindows"):
        raw = str(entry.get(field) or "").lower()
        if not raw:
            continue
        roots = (*_PLUGIN_IDS, "kag-harness-universal")
        if any(root in raw for root in roots) and any(fname in raw for fname in _HOOK_FILES):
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
            kept_inner = [h for h in inner if not _is_own_hook(h)]
            diff = len(inner) - len(kept_inner)
            removed += diff
            if kept_inner:
                kept_matchers.append({**matcher, "hooks": kept_inner} if diff else matcher)
        if kept_matchers:
            cleaned[event] = kept_matchers
    return cleaned, removed


def clean_json_settings(path: Path, *, dry_run: bool, legacy_only: bool = False) -> UninstallOutcome | None:
    """Remove only Gungye Wiki hooks and enabledPlugins entries from a shared settings.json."""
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
            if k not in {f"{plugin}@{plugin}-marketplace" for plugin in _plugin_ids(legacy_only)}
        }
        diff = len(data["enabledPlugins"]) - len(kept_plugins)
        if diff:
            removed += diff
            if kept_plugins:
                updated["enabledPlugins"] = kept_plugins
            else:
                updated.pop("enabledPlugins", None)
    if isinstance(marketplaces := data.get("extraKnownMarketplaces"), dict):
        kept = {k: v for k, v in marketplaces.items() if k not in {p + "-marketplace" for p in _plugin_ids(legacy_only)}}
        removed += len(marketplaces) - len(kept)
        if kept:
            updated["extraKnownMarketplaces"] = kept
        else:
            updated.pop("extraKnownMarketplaces", None)
    if not removed:
        return None
    detail = f"{removed} Gungye Wiki entr{'y' if removed == 1 else 'ies'} (other settings preserved)"
    if dry_run:
        return UninstallOutcome("settings", str(path), "dry-run", detail)
    try:
        _atomic_write_text(path, json.dumps(updated, indent=2, ensure_ascii=False) + "\n", newline="\n")
    except OSError as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not write: {exc}")
    return UninstallOutcome("settings", str(path), "removed", detail)


def clean_codex_config(path: Path, *, dry_run: bool, legacy_only: bool = False) -> UninstallOutcome | None:
    """Remove only Gungye Wiki's plugin section from Codex config.toml."""
    if not path.is_file() or path.is_symlink():
        return None
    try:
        original_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not read TOML: {exc}")
    try:
        tomllib.loads(original_text)
        orig_valid = True
    except tomllib.TOMLDecodeError:
        orig_valid = False
    kept: list[str] = []
    skipping = False
    removed_sections: list[str] = []
    for line in original_text.splitlines(keepends=True):
        header = _toml_table_header(line)
        if header is not None:
            if _is_own_codex_section(header, legacy_only=legacy_only):
                skipping = True
                removed_sections.append(header)
                continue
            skipping = False
        if not skipping:
            kept.append(line)
    if not removed_sections:
        return None
    new_text = "".join(kept)
    if orig_valid:
        try:
            tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as exc:
            return UninstallOutcome("settings", str(path), "failed", f"refusing invalid TOML result: {exc}")
    detail = f"{len(removed_sections)} section{'s' if len(removed_sections) != 1 else ''} ({', '.join(removed_sections)}; other settings preserved)"
    if dry_run:
        return UninstallOutcome("settings", str(path), "dry-run", detail)
    try:
        _atomic_write_text(path, new_text)
    except OSError as exc:
        return UninstallOutcome("settings", str(path), "failed", f"could not write: {exc}")
    return UninstallOutcome("settings", str(path), "removed", detail)


def shared_settings_candidates(home_dir: Path | None = None) -> tuple[list[Path], list[Path]]:
    """Return `(json_settings_files, codex_toml_files)` for this user."""
    home = user_home() if home_dir is None else home_dir
    json_files: list[Path] = [
        home / ".claude" / "settings.json",
        home / ".codex" / "hooks.json",
        home / ".gemini" / "settings.json",
    ]
    toml_files: list[Path] = [home / ".codex" / "config.toml"]
    env = os.environ if home_dir is None else {}
    if env_claude := env.get("CLAUDE_CONFIG_DIR"):
        json_files.append(Path(env_claude) / "settings.json")
    if env_gemini := env.get("GEMINI_CLI_HOME"):
        json_files.append(Path(env_gemini) / ".gemini" / "settings.json")
    if env_codex := env.get("CODEX_HOME"):
        json_files.append(Path(env_codex) / "hooks.json")
        toml_files.append(Path(env_codex) / "config.toml")
    unique_json = list(dict.fromkeys(p for p in json_files if p.exists()))
    unique_toml = list(dict.fromkeys(p for p in toml_files if p.exists()))
    return unique_json, unique_toml


def _plain_directory(path: Path) -> bool:
    return not path.is_symlink() and path.is_dir()


def find_lsp_dirs(share_root: Path | None = None) -> list[Path]:
    """Find Gungye Wiki-installed LSP server directories under `share_root` (excluding `program`)."""
    root = share_dir() if share_root is None else share_root
    if not _plain_directory(root):
        return []

    def dirs(parent: Path) -> list[Path]:
        return sorted(path for path in parent.iterdir() if _plain_directory(path))

    def installed(path: Path) -> bool:
        receipt = path / RECEIPT
        return not receipt.is_symlink() and receipt.is_file()

    children = dirs(root)
    found = [child for child in children if child.name not in ("program", "servers") and installed(child)]
    servers = root / "servers"
    if servers in children:
        found.extend(version for name in dirs(servers) for version in dirs(name) if installed(version))
    return found


def remove_lsp(dry_run: bool, home_dir: Path | None) -> list[UninstallOutcome]:
    share_root = share_dir()
    root = share_root / "servers"
    try:
        if not _plain_directory(share_root):
            if share_root.is_symlink() or share_root.exists():
                return [UninstallOutcome("lsp", str(share_root), "skipped",
                                         "share root must be a directory without a symbolic link")]
            return []
        targets = find_lsp_dirs(share_root)
    except OSError as exc:
        return [UninstallOutcome("lsp", str(root), "failed", str(exc))]
    outcomes = [remove_dir_safely("lsp", path, dry_run=dry_run, home_dir=home_dir) for path in targets]
    if not dry_run and _plain_directory(share_root) and _plain_directory(root):
        for parent in [*dict.fromkeys(path.parent for path in targets if path.parent.parent == root), root]:
            if _plain_directory(parent):
                try:
                    if not any(parent.iterdir()):
                        parent.rmdir()
                except OSError as exc:
                    outcomes.append(UninstallOutcome("lsp", str(parent), "failed", str(exc)))
    return outcomes


def listed_kb_paths() -> list[Path]:
    """Return registered KB paths from `knowledge-bases.toml` using stdlib only."""
    file = settings_dir() / "knowledge-bases.toml"
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            raise ValueError(f"{file} can be written by others")
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{file} cannot be read: {exc}") from exc
    paths: list[Path] = []
    for entry in data.values():
        if isinstance(entry, dict) and isinstance(raw := entry.get("path"), str) and os.path.isabs(raw):
            paths.append(Path(raw))
    return paths


def remove_kb_hooks(root: Path, *, dry_run: bool) -> list[UninstallOutcome]:
    try:
        paths = listed_kb_paths()
    except (OSError, ValueError) as exc:
        return [UninstallOutcome("git hooks", "registered KBs", "failed", str(exc))]
    outcomes: list[UninstallOutcome] = []
    seen: set[Path] = set()
    for path in paths:
        if not path.is_dir():
            continue
        try:
            hook = GitPushHook(path, root)
            common = hook.common
            if common is None or common in seen:
                continue
            seen.add(common)
            if (common / "hooks").is_symlink():
                outcomes.append(UninstallOutcome("git hooks", str(common), "failed", "hooks directory is a symlink"))
                continue
            targets = [p for p in (common / "hooks" / "pre-push", common / BESIDE) if hook._own(p)]
            if targets and (dry_run or hook.take_out()):
                outcomes.extend(UninstallOutcome("git hook", str(p), "dry-run" if dry_run else "removed",
                                                "would remove owned hook" if dry_run else "") for p in targets)
        except (OSError, RuntimeError, ValueError) as exc:
            outcomes.append(UninstallOutcome("git hooks", str(path), "failed", str(exc)))
    return outcomes


def remove_dir_safely(kind: str, path: Path, *, dry_run: bool, home_dir: Path | None = None) -> UninstallOutcome:
    """Remove a directory safely, refusing symlinks, home, or filesystem root."""
    home = (user_home() if home_dir is None else home_dir).resolve()
    resolved = path.resolve()
    if path.is_symlink():
        return UninstallOutcome(kind, str(path), "failed", "refusing to delete symlink", (manual_rm(path),))
    if not path.exists():
        return UninstallOutcome(kind, str(path), "skipped", "not present")
    if resolved == home or resolved == Path(resolved.anchor) or not path.is_dir():
        return UninstallOutcome(kind, str(path), "failed", "refusing unsafe path", (manual_rm(path),))
    if (resolved / "kb.toml").exists() or (resolved / "dumps").is_dir():
        return UninstallOutcome(kind, str(path), "failed", "refusing to delete knowledge base directory", (manual_rm(path),))
    try:
        for entry_path in listed_kb_paths():
            kb_path = entry_path.resolve()
            if kb_path == resolved or resolved in kb_path.parents:
                return UninstallOutcome(kind, str(path), "failed", "refusing to delete directory containing a registered knowledge base", (manual_rm(path),))
    except (OSError, ValueError):
        pass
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
    legacy: bool = False,
) -> list[UninstallOutcome]:
    """Uninstall detected AI tool plugins via their CLI, returning manual commands on failure."""
    targets = (legacy_installed_plugins() if legacy else installed_plugins()) if detected is None else detected
    if not targets:
        return []
    outcomes: list[UninstallOutcome] = []
    seen_tools: set[str] = set()
    for tool, path, ver in targets:
        if tool in seen_tools:
            continue
        seen_tools.add(tool)
        steps = plugin_uninstall_commands(tool, resolve=resolve, legacy=legacy)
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


def remove_legacy_shim(*, dry_run: bool, home_dir: Path | None = None) -> UninstallOutcome | None:
    path = legacy_shim(home_dir=home_dir)
    if not is_legacy_shim(path):
        return None
    if dry_run:
        return UninstallOutcome("shim", str(path), "dry-run")
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        return UninstallOutcome("shim", str(path), "failed", str(exc))
    return UninstallOutcome("shim", str(path), "removed", "anc is retired; use gye")


def clean_shared_settings(
    *, dry_run: bool, home_dir: Path | None, legacy_only: bool = False,
) -> list[UninstallOutcome]:
    json_files, toml_files = shared_settings_candidates(home_dir)
    outcomes = []
    for path in json_files:
        if result := clean_json_settings(path, dry_run=dry_run, legacy_only=legacy_only):
            outcomes.append(result)
    for path in toml_files:
        if result := clean_codex_config(path, dry_run=dry_run, legacy_only=legacy_only):
            outcomes.append(result)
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
        active = installed_plugins(home_dir)
        outcomes.extend(uninstall_plugins(dry_run=dry_run, resolve=resolve, runner=runner, detected=active))
        retired = legacy_installed_plugins(home_dir)
        outcomes.extend(uninstall_plugins(dry_run=dry_run, resolve=resolve, runner=runner, detected=retired, legacy=True))
        outcomes.extend(clean_shared_settings(dry_run=dry_run, home_dir=home_dir))
    if cache:
        cache_path = default_cache_dir()
        if cache_path.exists():
            outcomes.append(remove_dir_safely("cache", cache_path, dry_run=dry_run, home_dir=home_dir))
    elif plugins:
        bundle_path = default_cache_dir() / "plugin-bundle"
        if bundle_path.exists():
            outcomes.append(remove_dir_safely("cache", bundle_path, dry_run=dry_run, home_dir=home_dir))
    if lsp:
        outcomes.extend(remove_lsp(dry_run, home_dir))
    if config:
        cfg_path = settings_dir()
        if cfg_path.exists():
            outcomes.append(remove_dir_safely("config", cfg_path, dry_run=dry_run, home_dir=home_dir))
    return outcomes
