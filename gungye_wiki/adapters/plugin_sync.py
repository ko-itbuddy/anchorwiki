"""Synchronize installed AI tool plugins with a local Gungye Wiki folder."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.installation import SHIPPED
from gungye_wiki.adapters.program import installed_plugins, legacy_installed_plugins
from gungye_wiki.adapters.system.home_place import user_home
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.domain.model import UntrustedRepositoryError
from gungye_wiki.domain.shell_words import quoted

_SKIP_DIRS = frozenset({".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".state", "node_modules"})
_SKIP_FILES = frozenset({"kb.db", "kb.db-wal", "kb.db-shm", "dumps.lock"})
_PLUGIN_ID = "gungye-wiki"
_MARKETPLACE = "gungye-wiki-marketplace"
_QUALIFIED = f"{_PLUGIN_ID}@{_MARKETPLACE}"
_LOCAL_BUNDLE_TOOLS = frozenset({"Antigravity", "Gemini CLI"})
_MARKETPLACE_BUNDLE_TOOLS = frozenset({"Claude Code", "Codex"})
_DETECTABLE_TOOLS: tuple[tuple[str, str], ...] = (
    ("Antigravity", "agy"),
    ("Claude Code", "claude"),
    ("Codex", "codex"),
    ("Gemini CLI", "gemini"),
)
_TAKEN_OUT_FIRST = frozenset({"Antigravity", "Codex", "Gemini CLI"})  # their update takes the installed plugin out before it adds the new one
_TIMEOUT_SECONDS = 60

Runner = Callable[[list[str]], tuple[int, str, str]]


@dataclass(frozen=True)
class PluginSyncResult:
    """Outcome for one detected AI tool plugin."""

    tool: str
    path: Path
    version: str
    status: str  # "installed" | "updated" | "manual" | "skipped" | "failed"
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
    """Copy `source_root` into `dest_dir` without `.venv`, `.git`, caches, or symlinks; of a clone only what git tracks.
    ValueError where git cannot say what that is."""
    root = source_root.resolve()
    bundle = dest_dir / "gungye-wiki-plugin"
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
    if (root / ".git").exists():  # a clone: what lies beside the tracked files, such as .env, is the user's alone
        listed = run_git(root, ["ls-files", "-z"])
        if listed.returncode != 0:
            raise ValueError(f"git cannot list the files of {root}")
        for name in filter(None, listed.stdout.decode("utf-8", "surrogateescape").split("\0")):
            _copy_if_inside(root, Path(name), bundle)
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
    """Return `(argv, optional)` steps to update `tool`'s installed Gungye Wiki plugin.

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
            ([exe, "plugin", "marketplace", "remove", _MARKETPLACE], True),
            ([exe, "plugin", "marketplace", "add", str(bundle_dir)], False),
            ([exe, "plugin", "remove", _QUALIFIED], True),
            ([exe, "plugin", "add", "--enable", "hooks", _QUALIFIED], False),
        ]
    if tool == "Gemini CLI":
        exe = resolve("gemini") or "gemini"
        return [
            ([exe, "extensions", "uninstall", _PLUGIN_ID], True),
            ([exe, "extensions", "install", str(bundle_dir), "--consent", "--skip-settings"], False),
        ]
    return []


def _has_plugin_manifests(source_root: Path) -> bool:
    return (source_root / "plugin.json").is_file() or (source_root / ".claude-plugin" / "marketplace.json").is_file()


def _tool_home_exists(tool: str, home: Path | None = None, env: Mapping[str, str] | None = None) -> bool:
    """True when the user has actually initialized this AI tool's config directory."""
    h = user_home() if home is None else home
    e = (os.environ if home is None else {}) if env is None else env
    if tool == "Antigravity":
        return (h / ".gemini" / "config").is_dir() or (h / ".gemini" / "antigravity-cli").is_dir()
    if tool == "Claude Code":
        base = Path(e["CLAUDE_CONFIG_DIR"]) if e.get("CLAUDE_CONFIG_DIR") else h / ".claude"
        return base.is_dir()
    if tool == "Codex":
        base = Path(e["CODEX_HOME"]) if e.get("CODEX_HOME") else h / ".codex"
        return base.is_dir()
    if tool == "Gemini CLI":
        gemini_dir = Path(e["GEMINI_CLI_HOME"]) / ".gemini" if e.get("GEMINI_CLI_HOME") else h / ".gemini"
        return (gemini_dir / "extensions").is_dir()
    return False


def persistent_plugin_bundle(source_root: Path, cache_root: Path | None = None) -> Path:
    """Stage `source_root` into `<cache>/plugin-bundle/gungye-wiki-plugin` so marketplace installs stay valid."""
    base_cache = cache_root if cache_root is not None else default_cache_dir()
    bundle_root = base_cache / "plugin-bundle"
    dest = bundle_root / "gungye-wiki-plugin"
    if any(p.is_symlink() for p in (base_cache, bundle_root, dest)):
        raise ValueError("refusing symlink in plugin bundle cache")
    base_cache.parent.mkdir(parents=True, exist_ok=True)
    base_cache.mkdir(mode=0o700, exist_ok=True)
    bundle_root.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".stage-", dir=bundle_root) as tmp:
        staged = stage_plugin_bundle(source_root, Path(tmp))
        backup = bundle_root / f".old-{os.getpid()}"
        had_old = dest.exists()
        if had_old:
            if backup.exists():
                shutil.rmtree(backup)
            os.replace(dest, backup)
        try:
            os.replace(staged, dest)
        except OSError:
            if had_old and backup.exists():
                os.replace(backup, dest)
            raise
        if had_old and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    return dest


def plugin_install_commands(tool: str, bundle_dir: Path, *, resolve: Callable[[str], str | None] = on_path) -> list[tuple[list[str], bool]]:
    """Return `(argv, optional)` steps to install Gungye Wiki into `tool` from a local `bundle_dir`."""
    if tool == "Antigravity":
        exe = resolve("agy") or "agy"
        return [([exe, "plugin", "install", str(bundle_dir)], False)]
    if tool == "Claude Code":
        exe = resolve("claude") or "claude"
        return [
            ([exe, "plugin", "marketplace", "remove", _MARKETPLACE], True),
            ([exe, "plugin", "marketplace", "add", str(bundle_dir)], False),
            ([exe, "plugin", "install", "-y", _QUALIFIED], False),
        ]
    if tool == "Codex":
        exe = resolve("codex") or "codex"
        return [
            ([exe, "plugin", "marketplace", "remove", _MARKETPLACE], True),
            ([exe, "plugin", "marketplace", "add", str(bundle_dir)], False),
            ([exe, "plugin", "add", "--enable", "hooks", _QUALIFIED], False),
        ]
    if tool == "Gemini CLI":
        exe = resolve("gemini") or "gemini"
        return [([exe, "extensions", "install", str(bundle_dir), "--consent", "--skip-settings"], False)]
    return []


def plugin_uninstall_commands(
    tool: str, *, resolve: Callable[[str], str | None] = on_path, legacy: bool = False,
) -> list[tuple[list[str], bool]]:
    """Return the removal commands for the selected plugin identity."""
    plugin = "anchorwiki" if legacy else _PLUGIN_ID
    marketplace = "anchorwiki-marketplace" if legacy else _MARKETPLACE
    qualified = f"{plugin}@{marketplace}"
    if tool == "Antigravity":
        exe = resolve("agy") or "agy"
        return [([exe, "plugin", "uninstall", plugin], False)]
    if tool in ("Claude Code", "Codex"):
        claude = tool == "Claude Code"
        cli = "claude" if claude else "codex"
        exe = resolve(cli) or cli
        return [
            ([exe, "plugin", "uninstall" if claude else "remove", qualified], True),
            ([exe, "plugin", "marketplace", "remove", marketplace], True),
        ]
    if tool == "Gemini CLI":
        exe = resolve("gemini") or "gemini"
        return [([exe, "extensions", "uninstall", plugin], False)]
    return []


def run_plugin_steps(steps: list[tuple[list[str], bool]], runner: Runner | None = None) -> str:
    """Run `(argv, optional)` steps; return empty string on success or an error message."""
    run = runner or _default_runner
    for argv, optional in steps:
        try:
            code, out, err = run(argv)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if optional:
                continue
            return str(exc)
        if code != 0 and not optional:
            return err or out or f"exit {code}"
    return ""


def _codex_settings(path: Path) -> Path | None:
    """config.toml of the Codex home that `path` lies in: it says which plugins are on."""
    home = next((above.parent for above in path.parents if above.name == "plugins"), None)
    return None if home is None else home / "config.toml"


def _put_back(tool: str, path: Path, kept: Path, settings: bytes | None, exe: str, runner: Runner) -> str:
    """The old plugin again, after the new one could not be added; what to tell."""
    try:
        if tool == "Antigravity":
            if not path.exists() and runner([exe, "plugin", "install", str(kept)])[0] != 0:
                return "the old one could not be added again either, so it has no Gungye Wiki plugin now"
            return "the old one is in place"
        if not path.exists():
            shutil.copytree(kept, path, symlinks=True)
        if settings is not None and (file := _codex_settings(path)) is not None:
            file.write_bytes(settings)
    except (OSError, shutil.Error, subprocess.TimeoutExpired) as exc:
        return f"the old one could not be put back ({exc}), so it may have no Gungye Wiki plugin now"
    return "the old one was put back"


def _replace(tool: str, path: Path, steps: list[tuple[list[str], bool]], runner: Runner) -> str:
    """Runs the steps; "" when all went well, else why not. A plugin that a step took out is put back."""
    with tempfile.TemporaryDirectory(prefix="gungye-wiki-old-") as tmp:
        kept, settings = Path(tmp) / "gungye-wiki-plugin", None
        takes_out = tool in _TAKEN_OUT_FIRST and path.is_dir()
        if takes_out:
            try:
                shutil.copytree(path, kept, symlinks=True)
                if tool == "Codex" and (file := _codex_settings(path)) is not None and file.is_file():
                    settings = file.read_bytes()
            except (OSError, shutil.Error) as exc:
                return f"the old plugin could not be copied aside, so nothing was changed: {exc}"
        why = ""
        for argv, optional in steps:
            try:
                code, out, err = runner(argv)
            except (OSError, subprocess.TimeoutExpired) as exc:
                why = str(exc)
                break
            if code != 0 and not optional:
                why = err or out or f"exit {code}"
                break
        if why and takes_out:
            why = f"{why}; {_put_back(tool, path, kept, settings, steps[0][0][0], runner)}"
        return why


def _is_local_gemini_install(target_dir: Path) -> bool:
    """True only when `target_dir` is a real directory with a non-symlink `type: "local"` install manifest."""
    if not target_dir.is_dir() or target_dir.is_symlink():
        return False
    install_meta = target_dir / ".gemini-extension-install.json"
    if not install_meta.is_file() or install_meta.is_symlink():
        return False
    try:
        meta = json.loads(install_meta.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return False
    return isinstance(meta, dict) and meta.get("type") == "local"


def _update_gemini_local_dir(target_dir: Path, bundle_dir: Path) -> str:
    """Atomically replace a local-path Gemini CLI extension dir (avoids Gemini CLI non-TTY hang)."""
    if target_dir.is_symlink() or target_dir.parent.is_symlink():
        return "refusing symlink in Gemini CLI extension directory"
    if not _is_local_gemini_install(target_dir):
        return "Gemini CLI extension is not a local-path install"
    stage_root = Path(tempfile.mkdtemp(prefix=f".stage-{_PLUGIN_ID}-", dir=target_dir.parent))
    backup_root = Path(tempfile.mkdtemp(prefix=f".old-{_PLUGIN_ID}-", dir=target_dir.parent))
    stage_dir = stage_root / "new"
    backup_dir = backup_root / "prev"
    keep_backup = False
    try:
        shutil.copytree(bundle_dir, stage_dir, symlinks=False)
        (stage_dir / ".gemini-extension-install.json").write_text(
            json.dumps({"source": str(bundle_dir), "type": "local"}, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(target_dir, backup_dir)
        keep_backup = True
        try:
            os.replace(stage_dir, target_dir)
            keep_backup = False
        except OSError as exc:
            if backup_dir.exists() and not target_dir.exists():
                try:
                    os.replace(backup_dir, target_dir)
                    keep_backup = False
                except OSError as restore_exc:
                    return f"{exc}; the old extension could not be restored and was kept at {backup_dir} ({restore_exc})"
            elif backup_dir.exists():
                return f"{exc}; the old extension was kept at {backup_dir}"
            return str(exc)
    except (OSError, shutil.Error) as exc:
        if keep_backup and backup_dir.exists():
            return f"{exc}; the old extension was kept at {backup_dir}"
        return str(exc)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
        if not keep_backup:
            shutil.rmtree(backup_root, ignore_errors=True)
    return ""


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
    done_status: str = "updated",
    bundle_dir: Path | None = None,
    has_tty: bool | None = None,
) -> PluginSyncResult:
    display = tuple(_format_cmd(argv) for argv, _ in steps)
    if not steps:
        return PluginSyncResult(tool, path, ver, "manual", (), f"update {tool} plugin manually")
    if dry_run or not interactive:
        return PluginSyncResult(tool, path, ver, "manual", display, "dry-run" if dry_run else "run in a terminal")
    is_tty = sys.stdin.isatty() if has_tty is None else has_tty
    if tool == "Gemini CLI" and done_status == "updated" and _is_local_gemini_install(path) and bundle_dir is not None and runner is _default_runner:
        why = _update_gemini_local_dir(path, bundle_dir)
        if why:
            return PluginSyncResult(tool, path, ver, "failed", display, why)
        return PluginSyncResult(tool, path, ver, done_status, display)
    if tool == "Gemini CLI" and (done_status == "installed" or not _is_local_gemini_install(path)) and not is_tty and runner is _default_runner:
        return PluginSyncResult(
            tool,
            path,
            ver,
            "manual",
            display,
            "Gemini CLI requires an interactive terminal window to confirm first-time install",
        )
    cli_name = Path(steps[0][0][0]).name
    if resolve(cli_name) is None:
        return PluginSyncResult(tool, path, ver, "manual", display, f"`{cli_name}` not found on PATH")
    if done_status == "installed":
        why = run_plugin_steps(steps, runner=runner)
    else:
        why = _replace(tool, path, steps, runner)
    if why:
        return PluginSyncResult(tool, path, ver, "failed", display, why)
    return PluginSyncResult(tool, path, ver, done_status, display)


def _missing_tools(
    present_tools: set[str],
    resolve: Callable[[str], str | None],
    *,
    source_root: Path,
    require_tool_home: bool = True,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[str]:
    if not _has_plugin_manifests(source_root):
        return []
    return [
        tool
        for tool, cli in _DETECTABLE_TOOLS
        if tool not in present_tools
        and resolve(cli) is not None
        and (not require_tool_home or _tool_home_exists(tool, home, env))
    ]


def sync_installed_plugins(
    source_root: Path,
    *,
    target_version: str,
    dry_run: bool = False,
    interactive: bool = True,
    include_matching: bool = False,
    install_missing: bool = False,
    require_tool_home: bool = True,
    home_dir: Path | None = None,
    cache_root: Path | None = None,
    resolve: Callable[[str], str | None] = on_path,
    runner: Runner | None = None,
) -> list[PluginSyncResult]:
    """Synchronize installed AI tool plugins (and optionally install into detected missing CLIs) against `source_root`."""
    here = source_root.resolve()
    all_detected = [(tool, path, ver) for tool, path, ver in installed_plugins(home_dir) if path.resolve() != here]
    legacy = [item for item in legacy_installed_plugins(home_dir) if item[1].resolve() != here]
    present = {tool for tool, _, _ in all_detected}
    migrate = set(_missing_tools(present, resolve, source_root=here, require_tool_home=False))
    old_tools = {tool for tool, _, _ in legacy}
    targets = [(tool, path, ver) for tool, path, ver in all_detected if include_matching or ver != target_version]
    missing = (
        _missing_tools(
            {tool for tool, _, _ in all_detected},
            resolve,
            source_root=here,
            require_tool_home=require_tool_home and not include_matching,
            home=home_dir,
        )
        if install_missing
        else []
    )
    missing.extend(sorted((migrate & old_tools) - set(missing)))
    cleanup = dry_run or not interactive
    if not targets and not missing:
        return _legacy_sync_results(legacy, dry_run=cleanup, home_dir=home_dir, resolve=resolve, runner=runner)
    run = runner or _default_runner
    needs_persistent = not dry_run and interactive and (
        any(tool in _MARKETPLACE_BUNDLE_TOOLS for tool in missing)
        or any(tool in _MARKETPLACE_BUNDLE_TOOLS for tool, _, _ in targets)
    )
    needs_temp = not dry_run and interactive and not needs_persistent and (
        any(tool in _LOCAL_BUNDLE_TOOLS for tool, _, _ in targets)
        or any(tool in _LOCAL_BUNDLE_TOOLS for tool in missing)
    )
    with tempfile.TemporaryDirectory(prefix="gungye-wiki-plugin-") as tmp:
        bundle_dir, unstaged = here, ""
        if needs_persistent or needs_temp:
            try:
                bundle_dir = (
                    persistent_plugin_bundle(source_root, cache_root=cache_root)
                    if needs_persistent
                    else stage_plugin_bundle(source_root, Path(tmp))
                )
            except (OSError, ValueError, UntrustedRepositoryError) as exc:
                unstaged = f"the plugin could not be copied, so nothing was changed: {exc}"
        results: list[PluginSyncResult] = []
        for tool, path, ver in targets:
            if unstaged:
                results.append(PluginSyncResult(tool, path, ver, "failed", (), unstaged))
                continue
            steps = plugin_commands(tool, bundle_dir, resolve=resolve)
            results.append(
                _sync_one(tool, path, ver, steps, dry_run=dry_run, interactive=interactive, resolve=resolve, runner=run, bundle_dir=bundle_dir)
            )
        for tool in missing:
            if unstaged:
                results.append(PluginSyncResult(tool, Path("(not installed)"), "", "failed", (), unstaged))
                continue
            steps = plugin_install_commands(tool, bundle_dir, resolve=resolve)
            results.append(
                _sync_one(
                    tool,
                    Path("(not installed)"),
                    "",
                    steps,
                    dry_run=dry_run,
                    interactive=interactive,
                    resolve=resolve,
                    runner=run,
                    done_status="installed",
                    bundle_dir=bundle_dir,
                )
            )
        if not any(item.status in {"failed", "manual"} for item in results) or cleanup:
            results.extend(_legacy_sync_results(legacy, dry_run=cleanup, home_dir=home_dir, resolve=resolve, runner=run))
        return results


def _legacy_sync_results(
    detected: list[tuple[str, Path, str]],
    *,
    dry_run: bool,
    home_dir: Path | None,
    resolve: Callable[[str], str | None],
    runner: Runner | None,
) -> list[PluginSyncResult]:
    from gungye_wiki.adapters.uninstall import clean_shared_settings, remove_legacy_shim, uninstall_plugins

    outcomes = uninstall_plugins(dry_run=dry_run, resolve=resolve, runner=runner, detected=detected, legacy=True)
    outcomes.extend(clean_shared_settings(dry_run=dry_run, home_dir=home_dir, legacy_only=True))
    if shim := remove_legacy_shim(dry_run=dry_run, home_dir=home_dir):
        outcomes.append(shim)
    return [
        PluginSyncResult(
            item.label, Path(item.label), "",
            {"removed": "removed", "dry-run": "manual", "failed": "failed"}[item.status],
            item.manual, item.detail,
        )
        for item in outcomes
    ]
